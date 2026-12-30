---
name: verify
description: >-
  Drive the ha_integration_test_harness pytest plugin the way a downstream user does: a throwaway project under .verify/ runs pytest against
  real Home Assistant containers, with evidence kept. Use to prove a harness change, reproduce a bug, or see what a downstream user sees before
  writing a test in examples/.
---

# 🔬 Verify the harness by driving it

The harness is a pytest plugin. Its user runs `pytest` in a project that has `home_assistant/configuration.yaml`. To verify, scaffold a throwaway
project like that under `.verify/projects/<name>/`, write a test against the public fixtures, and run it. `.verify/` is gitignored. Lasting
checks belong in `examples/`.

This is the top of the test pyramid: a happy-path check, against real HA, that a feature works as its docs describe. Edge cases and error paths
belong to the unit tests and examples ([ADR 0013](../../../docs/adr/0013-unit-test-pyramid.md)).

Pick the recipe from the feature map: [features/README.md](features/README.md).

## 🩺 Doctor

Run this first, and again whenever anything looks off:

```bash
.agents/skills/verify/scripts/doctor.sh <name>
```

It is read-only and checks three things: the plugin imports from this checkout's `src/`, the Docker daemon answers, and no containers from an
interrupted run of project `<name>` are still up. A failed import means `./setup_dev_env.sh --skip-checks` has not run in this checkout; it
installs `src/` in editable mode, so later edits take effect on the next run. Run the doctor between your runs: a live run's containers count
as stranded. Without `<name>` it checks every project under `.verify/`, which includes other agents' live runs in this checkout.

## 🚀 Launch

The plugin starts HA itself; launching means scaffolding a project and running pytest in it.

```bash
.agents/skills/verify/scripts/new.sh <name>    # writes .verify/projects/<name>/ with pytest.ini, home_assistant/configuration.yaml, test_experiment.py
.agents/skills/verify/scripts/run.sh <name>    # extra args pass to pytest, e.g. -k test_smoke
```

- The scaffold's `test_smoke` prints the HA version and time zone and asserts `sun.sun` is above or below the horizon. Keep it as the first test: it proves the
  instance is usable, beyond merely started.
- Ready is the log line `Docker containers started successfully`. A run takes about 25 s when images are cached; a first pull takes minutes.
- `pytest.ini` must stay. Without it, pytest walks up to the repo's `pyproject.toml` and uses its settings.
- `run.sh` unsets `HOME_ASSISTANT_CONFIG_ROOT` (the repo's `.env` points it at `examples/home_assistant`) and sets `TMPDIR` to the project's
  `tmp/`, where the plugin stages the HA config.
- Each run gets its own compose project and ports, so several runs, and other sessions' runs, go side by side.
- The container runs the version of the installed `homeassistant` package. `ha_version` in `pytest.ini` must match it; see
  [One Home Assistant version](../../../docs/unit-test-environment.md#-one-home-assistant-version).

## 🕹️ Drive

Edit `.verify/projects/<name>/test_experiment.py` and the project's `home_assistant/` config, then rerun `run.sh`. Each feature file in
[features/](features/README.md) gives the calls and the observable end state. The full API is in `docs/home-assistant-fixture.md`,
`docs/time-machine-fixture.md` and `docs/persistent-entities.md`; copy patterns from `examples/`.

## 🧾 Evidence

`run.sh` writes `.verify/evidence/<name>/<stamp>.log` (the full pytest output with live logs and `print` output), `<stamp>.xml` (JUnit) and
`<stamp>.exit` (the pytest exit code), and prints those paths last. A proof meets all of these:

- The test uses only the public API from `ha_integration_test_harness` and the fixtures, the path a downstream user takes.
- The log shows the action ran against live containers and the expected end state was read back from HA.
- Every passing proof is paired with one run whose expectation is deliberately broken: it exits `1` and its log names the mismatch.
- Report the evidence paths with the feature ID and entry point from the map.

## 🧹 Cleanup

Each run's plugin removes its own containers at session end, even when tests fail. Then delete the project and keep the evidence:

```bash
rm -rf .verify/projects/<name>
```

`.verify/evidence/<name>/` survives cleanup. Other sessions on this machine run harness containers and pytest processes too, so stop only what
your run started.

An interrupted run (Ctrl-C, killed shell) leaves two things behind. On Windows, killing the shell leaves `pytest` running, and its working
directory keeps `rm -rf` from deleting the project. Stop the run's own processes, found by the evidence path in their command lines:

```bash
.agents/skills/verify/scripts/stop.sh <name>
```

`stop.sh` kills `pytest` before the plugin's teardown runs, so the containers stay up. Run `doctor.sh <name>` and take down the stranded compose
project by the ID it prints:

```bash
docker compose -p <project-id> down -v
```

## ✅ When the experiment works

If the behavior is worth keeping, add a test to `examples/`. Use `examples/test_downstream_sessions.py` (pytester) for session-level behavior
such as config discovery, ini options, startup failures and teardown. Use a fixture-based test for everything else. Then run `./run_checks.sh`.
