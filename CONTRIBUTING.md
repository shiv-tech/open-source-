# Contributing to SensorFlow

Start with a short, reproducible monitoring problem. The [beginner backlog](docs/development/backlog.md) offers scoped ideas that can be completed without devices or a cloud account. Read the [code of conduct](CODE_OF_CONDUCT.md) and [security policy](SECURITY.md) first. Keep all examples synthetic and identify every simulated source.

## Set up a checkout

Use CPython 3.12, uv, Git and Make on Linux. The [compatibility guide](docs/development/compatibility.md) lists other tested interpreters. In an extracted source tree or a local clone, run these commands.

```sh
make install
make check
uv run --no-sync sensorflow demo
```

The minimal source installation includes a compact live monitor. For dashboard or platform changes use Node 24, npm, Chromium and an isolated environment for optional packages. Stop the previous server before running the complete UI.

```sh
make install-all
make typecheck-tools
make dashboard
make frontend-test
make e2e
make docs
```

Use `make repository hooks` in a Git checkout to check the committed structure and staged paths. To opt into the pre-commit hook in your own checkout, use `uv run --no-sync pre-commit install`. Keep credentials and local devices outside the development environment.

## Make a focused change

1. Check `git status`, update your local development branch as appropriate and preserve unrelated work. For an API, storage or deployment change, read the [architecture](docs/architecture/high-level-design.md) and relevant [decisions](docs/decisions/0001-local-first.md). Explain compatibility and recovery before changing a contract.
2. Write a test that reproduces the issue or describes the new behavior. Use deterministic timestamps or seeds and temporary state. Protect raw measurements, UTC semantics, event IDs, units, lineage and organization boundaries.
3. Keep implementation behind the existing ports. Put optional imports at use sites and give an actionable installation error when an extra is missing. No hardware, broker, cloud or ML dependency belongs on the default demo path.
4. Add tests for missing, malformed, late and repeated data when applicable. For a user-visible change, check loading, empty and denied states, keyboard operation and both themes. Use `make format` for Python and `npm --prefix apps/dashboard run format` for the UI.
5. Update the affected reference, tutorial, configuration example, contract and `CHANGELOG.md`. Record a decision when a change affects durability, safety, security or public interfaces. Keep measured results and estimates separate.

## Verification before review

Run `make check`, the relevant [additional suites](docs/development/testing.md) and `git diff --check`. Use `make full-test` with a disposable local Docker daemon for data, transport and performance changes. The overall Python coverage gate is 85% with branches. Never suppress a failing test or exclude implementation code to meet it. Record skipped environments. Test a wheel with `make package verify-package` for packaging, CLI and plugin work.

Prepare a small diff with the problem, evidence, commands and results, the effect on existing users and any rollback step. The [review template](.github/pull_request_template.md) provides a checklist. Screenshots must be from the running application and use disposable simulated data. Keep session traces, database files and private endpoints out of reviews. A new dependency needs a use case, a lockfile change and license review.

## Project boundaries

Adapters may only read specified, authorized endpoints. Use local fixtures for development. Do not add discovery, command paths, PLC writes, actuator control, protective actions or remote plugin installation. Alerts and models are advisory. Demonstrations and tests use mock notification providers exclusively.

Contribute only material you have the right to offer under the [project license](LICENSE). Identify third-party code and retain its terms. Review, publication and governance are separate decisions described in [GOVERNANCE.md](GOVERNANCE.md).
