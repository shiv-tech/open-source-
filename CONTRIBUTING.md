# Contributing to SensorFlow

Start with a short, reproducible monitoring problem. The [beginner backlog](docs/development/backlog.md) offers scoped ideas that can be completed without devices or a cloud account. Read the [code of conduct](CODE_OF_CONDUCT.md) and [security policy](SECURITY.md) first. Keep all examples synthetic and identify every simulated source.

## First contribution

1. Check the [open first issues](https://github.com/shiv-tech/open-source-/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22) or choose a [small task](docs/development/backlog.md#small-first-changes). Search [issues](https://github.com/shiv-tech/open-source-/issues) and [pull requests](https://github.com/shiv-tech/open-source-/pulls) for work in progress. A small fix can start with a PR. Discuss a new public interface or storage change first.
2. [Fork SensorFlow](https://github.com/shiv-tech/open-source-/fork), clone your fork and create a topic branch. In the example below, replace `YOUR-LOGIN` with your GitHub login.
3. Run the focused tests before editing. Pick the suite closest to your change. This example exercises the archive validator with synthetic data on Python 3.12.

```sh
git clone https://github.com/YOUR-LOGIN/open-source-.git SensorFlow
cd SensorFlow
git switch -c check-archive-fixtures
uv run --locked pytest -q tests/unit/test_archive_validation.py
```

For a walkthrough, open [the sample](examples/motor.jsonl) and [the corresponding test](tests/unit/test_archive_validation.py). Try a change to a **temporary copy** of the sample. The parser in [replay.py](src/sensorflow/protocols/replay.py) distinguishes an explicit missing observation from an invalid value. Add a focused case that protects a real behavior, then run the relevant suite again.

Commit your change to the topic branch, push to your fork and open a pull request against `shiv-tech/open-source-:main`. Include the failing case, the fix and which checks you could run. No hardware or project credentials are needed for the archive example.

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
