# ✅ Running Checks

What `./run_checks.sh` runs and what each check validates. CI runs the same script, so a clean local run predicts a green CI run.

## ▶️ Run all checks

```bash
./run_checks.sh
```

The script runs these steps in order:

1. **Git hooks**, run by [`prek`](https://prek.j178.dev/) on every file, with `no-commit-to-branch` skipped so the checks also pass on `main`
2. **Online link check**, which also fetches external Markdown URLs
3. **Unit tests under coverage**, printing their coverage without a gate
4. **Example tests under coverage**, gated at the coverage floor set in `run_checks.sh`
5. **Package build** with `python -m build`
6. **Wheel check**, which installs the built wheel and imports it

Docker must be running, because the example tests start real Home Assistant containers.

## 🧪 Run the tests

The harness has two test suites ([ADR 0013](adr/0013-unit-test-pyramid.md)):

- **Unit tests** in `tests/` need no Docker and finish in seconds. A bare `pytest` runs them:

  ```bash
  uv run pytest
  ```

- **Examples** in `examples/` start real Home Assistant containers, so Docker must be running. They run only when named:

  ```bash
  uv run --env-file .env pytest examples/
  ```

The custom component that runs inside Home Assistant is unit-tested in `tests/component/`. Its tests load the component from `src/` into a real in-process Home Assistant from the `homeassistant` dev dependency, and send it the same WebSocket commands the harness sends. They need no container.

The shared fakes for the I/O boundaries live in `tests/fakes/`, and `tests/conftest.py` installs them as the `fake_docker_cli`, `fake_http` and `fake_websocket` fixtures. The `fake_clock` fixture lets the client's polling and retry loops sleep without waiting, and `ha_client` gives a real client for a Home Assistant that exists only as the fakes. `tests/test_time_machine.py` shows the pattern.

## 🎯 Run a single hook

Run one hook exactly as CI does, using any hook `id` from [`.pre-commit-config.yaml`](../.pre-commit-config.yaml):

```bash
uv run --locked prek run <hook-id> --all-files
```

## 🔍 What each check validates

| Check | Validates |
| --- | --- |
| `no-commit-to-branch`, `end-of-file-fixer`, `trailing-whitespace`, `mixed-line-ending`, `check-merge-conflict`, `check-added-large-files`, `check-case-conflict`, `check-json` | Git and file hygiene |
| `commit-msg-format` | The commit summary line is `type: Summary`, with `type` one of `feat`, `fix`, `docs` or `chore` |
| `check-markdown-links` | Relative Markdown links resolve on disk. The online twin also fetches external URLs |
| `shellcheck`, `shfmt` | Shell scripts lint clean and are formatted |
| `zizmor`, `actionlint` | GitHub workflows are secure and valid |
| `markdownlint-cli2` | Markdown style, configured in `.markdownlint-cli2.yaml` |
| `yamllint` | YAML style, configured in `.yamllint` and run with `--strict` |
| `ruff-check`, `ruff-format` | Python lint and format, configured under `[tool.ruff]` in `pyproject.toml` |
| `mypy` | Strict type-checking of `src/`, `tests/` and `examples/` |
| Unit tests with coverage | The harness's logic works against the I/O fakes. Coverage of `src/` is printed, not gated |
| Example tests with coverage | The harness works against real Home Assistant containers, and coverage of `src/` stays at or above the floor |
| Package build and wheel check | The package builds and its wheel imports |

## ⏱️ Commit time

A `git commit` of 1–3 files of one type, with a warm cache, takes about 3 seconds or less. This is a guideline for maintainers, not an enforced limit. Scope each hook's file filter to the files it reads; most hooks here inherit that filter from their upstream manifest.

To measure, time a real `git commit` of one changed file, discard the first run, and take the median of the next five. To time one hook, run the installed `prek` binary from `.venv` as `prek run <hook-id> --files <path>`, sampled the same way.

Measured on 2026-12-08 on the maintainer's Windows machine with `prek` 0.6.1:

| Commit of one file | Seconds |
| --- | --- |
| Python | 1.05 |
| Markdown | 1.24 |
| YAML (a GitHub workflow) | 0.90 |

Each hook timed alone includes the runner's startup, so these figures add up to more than a commit takes:

| Hook | Timed on | Seconds |
| --- | --- | --- |
| `markdownlint-cli2` | Markdown | 0.63 |
| `mypy` | Python | 0.60 |
| `yamllint` | YAML | 0.39 |
| `check-markdown-links` | Markdown | 0.37 |
| `zizmor` | Workflow | 0.22 |
| `actionlint` | Workflow | 0.21 |
| `ruff-check` | Python | 0.18 |
| `ruff-format` | Python, Markdown | 0.17–0.18 |
| `shfmt` | Shell | 0.18 |
| `commit-msg-format` | Commit message | 0.16 |
| `shellcheck` | Shell | 0.14 |
| `no-commit-to-branch` | Shell | 0.12 |
| `check-added-large-files` | Python, Markdown, YAML | 0.12 |
| `check-case-conflict` | Python, Markdown, YAML | 0.11–0.12 |
| `end-of-file-fixer`, `trailing-whitespace`, `mixed-line-ending`, `check-merge-conflict` | Python, Markdown, YAML | 0.09–0.10 |
| `check-json` | JSON | 0.09 |

## 🎨 Code style

- **Python:** ruff lints and formats at a 200-character line length, with `mypy --strict` types. Public APIs need type hints, and docstrings use Google style.
- **YAML:** 2-space indentation, 200-character lines, no trailing whitespace.
- **Markdown:** 2-space list indentation and sequential ordered lists.
