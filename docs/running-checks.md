# ✅ Running Checks

What `./run_checks.sh` runs and what each check validates. CI runs the same script, so a clean local run predicts a green CI run.

## ▶️ Run all checks

```bash
./run_checks.sh
```

The script runs these steps in order:

1. **Pre-commit hooks**, on every file, with `no-commit-to-branch` skipped so the checks also pass on `main`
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

The shared fakes for the I/O boundaries live in `tests/fakes/`, and `tests/conftest.py` installs them as the `fake_docker_cli`, `fake_http` and `fake_websocket` fixtures. `tests/test_time_machine.py` shows the pattern.

## 🎯 Run a single hook

Run one pre-commit hook exactly as CI does, using any hook `id` from [`.pre-commit-config.yaml`](../.pre-commit-config.yaml):

```bash
uv run --locked pre-commit run <hook-id> --all-files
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

## 🎨 Code style

- **Python:** ruff lints and formats at a 200-character line length, with `mypy --strict` types. Public APIs need type hints, and docstrings use Google style.
- **YAML:** 2-space indentation, 200-character lines, no trailing whitespace.
- **Markdown:** 2-space list indentation and sequential ordered lists.
