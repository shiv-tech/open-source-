SHELL := /bin/sh
RUN := uv run --no-sync
UI := npm --prefix apps/dashboard
PRODUCER := npm --prefix examples/producer-js
DIAGRAMS := npm --prefix tools/diagrams
# These drivers are byte-for-byte controls for published benchmark evidence.
# review-evidence verifies their hashes. Standard Ruff checks still cover them.
FROZEN := $(addprefix benchmarks/,architecture.py commit_groups.py mixed.py postgres.py reader_probe.py registry.py sampling.py)
TOOL_SOURCES := scripts examples $(filter-out $(FROZEN),$(wildcard benchmarks/*.py))
MAINTAINER_RULES := ANN,C901,PERF,PLR0912,PLR0915,PLW2901
COV := --cov=sensorflow --cov-report=term-missing --cov-report=xml --cov-fail-under=85

.PHONY: install install-all format lint typecheck typecheck-tools test coverage check hooks repository
install:
	uv sync --locked

install-all:
	uv sync --locked --all-groups --all-extras

format:
	$(RUN) ruff check --fix .
	$(RUN) ruff format .

lint:
	uv lock --check
	$(RUN) ruff check .
	$(RUN) ruff check --select $(MAINTAINER_RULES) src/sensorflow $(TOOL_SOURCES)
	$(RUN) ruff format --check .

typecheck:
	$(RUN) mypy

typecheck-tools:
	$(RUN) mypy $(TOOL_SOURCES)

test:
	$(RUN) pytest

coverage:
	$(RUN) pytest $(COV)

check: lint typecheck test

repository:
	$(RUN) python scripts/check_repository.py
	$(RUN) python scripts/export_openapi.py --check

hooks:
	$(RUN) pre-commit validate-manifest .pre-commit-hooks.yaml
	$(RUN) pre-commit run --all-files

.PHONY: hardware-lab notification-lab migration-lab
migration-lab:
	$(RUN) pytest -q --infrastructure tests/integration/test_managed_migration.py tests/integration/test_backup.py tests/integration/test_databases.py

notification-lab:
	$(RUN) pytest -q tests/integration/test_notification_transports.py tests/integration/test_dispatch.py

hardware-lab:
	$(RUN) python examples/industrial_bench.py
	$(RUN) pytest -q --infrastructure tests/integration/test_industrial_bench.py tests/integration/test_adapters.py

.PHONY: integration performance full-test benchmark
integration:
	$(RUN) pytest --infrastructure -m infrastructure

performance:
	$(RUN) pytest --performance -m performance

full-test:
	$(RUN) pytest --infrastructure --performance $(COV)

benchmark:
	$(RUN) python benchmarks/run.py

.PHONY: dashboard frontend-test e2e browser demo
dashboard:
	$(UI) ci --ignore-scripts
	$(UI) run build

frontend-test:
	$(UI) run format:check
	$(UI) run lint
	$(UI) run typecheck
	$(UI) test

browser:
	cd apps/dashboard && npx --no-install playwright install --with-deps chromium

e2e:
	$(UI) run e2e

demo:
	$(RUN) sensorflow demo

.PHONY: producer-test
producer-test:
	$(PRODUCER) ci --ignore-scripts
	$(PRODUCER) test
	@archive=$$(mktemp --suffix=.jsonl) && trap 'rm -f "$$archive"' EXIT && \
	  node examples/producer-js/example.mjs > "$$archive" && \
	  $(RUN) sensorflow validate --require-ids "$$archive" && \
	  $(RUN) python examples/producer-js/consume.py "$$archive"

.PHONY: diagrams docs manual-test maintenance-evidence review-evidence review-upgrade architecture-report review-test review-pdf contract audit docker-images compose-test chart terraform
diagrams:
	$(DIAGRAMS) ci --ignore-scripts
	$(DIAGRAMS) run render -- --check

contract:
	$(RUN) python scripts/export_openapi.py --check
	uvx --from openapi-spec-validator==0.9.0 openapi-spec-validator docs/reference/openapi.json

docs:
	$(RUN) python scripts/export_openapi.py --check
	$(RUN) mkdocs build --strict

manual-test: docs
	node apps/dashboard/scripts/manual.mjs

maintenance-evidence:
	$(RUN) python benchmarks/compare_maintenance.py --check
	$(RUN) python benchmarks/compare_maintenance.py benchmarks/results/maintenance-repeat --check
	$(RUN) python benchmarks/compare_maintenance.py benchmarks/results/extended-writes --extended-writes --check

review-evidence: maintenance-evidence
	$(RUN) python benchmarks/compare_architecture.py --check
	$(RUN) python benchmarks/compare_architecture.py benchmarks/results/checkpoints --sqlite-only --check
	$(RUN) python benchmarks/compare_readers.py --check
	$(RUN) python benchmarks/compare_mixed.py --check
	$(RUN) python benchmarks/compare_groups.py --check
	$(RUN) python benchmarks/compare_sampling.py --check

review-upgrade:
	$(RUN) python benchmarks/upgrade.py --quick

architecture-report: review-evidence
	$(RUN) python scripts/export_architecture.py

review-pdf: architecture-report
	node apps/dashboard/scripts/print-architecture.mjs

review-test: review-evidence
	$(RUN) python scripts/export_architecture.py --check
	node apps/dashboard/scripts/architecture.mjs

audit:
	@requirements=$$(mktemp) && trap 'rm -f "$$requirements"' EXIT && \
	  uv export --locked --all-extras --all-groups --no-emit-project --no-annotate --no-header --output-file "$$requirements" >/dev/null && \
	  $(RUN) pip-audit --disable-pip --require-hashes --progress-spinner off --strict -r "$$requirements"
	$(UI) audit
	$(PRODUCER) audit
	$(DIAGRAMS) audit

docker-images:
	docker build -t sensorflow-api:local -f infrastructure/docker/api.Dockerfile .
	docker build -t sensorflow-dashboard:local -f infrastructure/docker/dashboard.Dockerfile .

compose-test:
	$(RUN) python scripts/compose_smoke.py

chart:
	$(RUN) python scripts/check_chart.py --schema

terraform:
	terraform -chdir=infrastructure/terraform fmt -check
	terraform -chdir=infrastructure/terraform init -backend=false -input=false -lockfile=readonly
	terraform -chdir=infrastructure/terraform validate

.PHONY: maintenance-image compose-upgrade-test
maintenance-image:
	docker build -t sensorflow-maintenance:local -f infrastructure/docker/maintenance.Dockerfile .

compose-upgrade-test:
	$(RUN) python scripts/compose_upgrade.py

.PHONY: package verify-package inventory offline-kit offline-test index-lab
package: dashboard
	uv build --no-sources

verify-package:
	uvx --from twine==7.0.0 twine check --strict dist/sensorflow_industrial-*.whl dist/sensorflow_industrial-*.tar.gz
	$(RUN) python scripts/verify_package.py --browser

inventory:
	$(RUN) python scripts/inventory.py

offline-kit:
	$(RUN) python scripts/prepare_offline.py

offline-test:
	bash scripts/verify_disconnected.sh

index-lab:
	uv run --isolated --no-project --python "$$($(RUN) python -c 'import sys; print(sys.executable)')" --with pypiserver==2.4.3 --with twine==7.0.0 python scripts/verify_local_index.py
