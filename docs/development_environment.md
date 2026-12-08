# 🛠️ Development Environment

How to set up a checkout of the harness for development. For what the checks validate, see [running-checks.md](running-checks.md). For cutting a release, see [release_management.md](release_management.md).

## 📋 Prerequisites

- Python 3.14.2+ (`uv` installs the Python that `.python-version` names)
- [uv](https://docs.astral.sh/uv/) 0.11.8 or later
- Docker Engine and Docker Compose V2
- Git. On Windows, run the scripts in Git Bash.

## 📥 Clone and install

```bash
git clone https://github.com/HeadlessTarry/HomeAssistant-Test-Harness.git
cd HomeAssistant-Test-Harness
./setup_dev_env.sh --skip-checks
```

The script:

1. Installs the development dependencies from the lockfile with `uv sync --locked`
2. Installs the `pre-commit` and `commit-msg` git hooks
3. Creates a `.env` file that points `HOME_ASSISTANT_CONFIG_ROOT` at `examples/home_assistant`

To also run the full checks, omit the flag:

```bash
./setup_dev_env.sh
```

To run the unit tests or the examples on their own, see [running-checks.md](running-checks.md#-run-the-tests).

The development dependencies live in the `dev` group under `[dependency-groups]` in `pyproject.toml`. The lockfile `uv.lock` is committed, and a dependency change goes through `uv add --dev <package>`.

## 🔌 Using an editable install in another project

Develop the harness against a real Home Assistant configuration repository by installing your checkout there as an editable dependency:

```bash
# In your Home Assistant configuration repository
uv add --dev --editable /path/to/HomeAssistant-Test-Harness

# Run your integration tests
uv run pytest integration_tests/
```

Changes to the harness take effect on the next test run, without reinstalling.

## 🗂️ Project structure

```tree
HomeAssistant-Test-Harness/
├── src/ha_integration_test_harness/  # Package source
│   ├── __init__.py                    # Public API exports
│   ├── conftest.py                    # Pytest plugin fixtures
│   ├── docker_manager.py              # Docker orchestration
│   ├── homeassistant_client.py        # HA API client
│   ├── time_machine.py                # Time manipulation
│   ├── exceptions.py                  # Exception hierarchy
│   └── containers/                    # Docker configurations
├── tests/                             # Unit tests, run by a bare `pytest`
│   └── fakes/                         # Shared fakes for the Docker CLI, HTTP and WebSocket boundaries
├── examples/                          # Example tests against real containers, run with `pytest examples/`
├── docs/                              # User and developer documentation
├── .github/workflows/                 # CI/CD pipelines
├── pyproject.toml                     # Package metadata
└── README.md                          # Project overview
```

## 🔧 Troubleshooting

- **`uv sync --locked` fails with "lockfile needs to be updated".** Run `uv lock`, review the `uv.lock` diff, and commit it with the change that needed it.
- **A dependency fails to build.** `homeassistant` pulls in `pyric`, which publishes no wheel, so `uv` builds it from source. The scripts therefore run `uv` without `--no-build`.
- **Example tests cannot find the configuration.** Run `./setup_dev_env.sh --skip-checks` to regenerate `.env`.
