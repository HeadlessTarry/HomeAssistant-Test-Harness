# Architecture

## Overview

Integration tests use a Docker Compose environment to run an isolated instance of Home Assistant.

## Container Architecture

```mermaid
flowchart TB
    subgraph suite["Test Suite (pytest)"]
        harness["Harness package<br/>DockerComposeManager, HomeAssistant, TimeMachine"]
    end

    subgraph compose["Docker Compose Environment"]
        subgraph ha["Home Assistant<br/>Port: 8123 (internal only)"]
            subgraph config["Configuration (from repo)"]
                automations["Automations"]
                scripts["Scripts"]
                templates["Templates"]
            end
            component["ha_test_harness<br/>(custom component)"]
        end
        proxy["ha-proxy<br/>Port: 8123 (ephemeral)"]
        volume[("Shared Volume<br/>- Auth token<br/>- Ready flag")]
    end

    harness -- "HTTP/WebSocket APIs" --> proxy
    proxy -- "isolated network" --> ha
    ha --> volume
```

The `ha_test_harness` custom component is deployed into the Home Assistant instance to enable
the test fixtures to interact with HA over WebSocket commands for entity registration and management.

## Network Isolation

Home Assistant cannot reach the internet. Its container joins only the Compose project's `isolated` network, which is declared `internal: true`, so it has no DNS resolution of public names and no route to public IPs. There is no opt-out.

Docker publishes no host port for a container attached only to internal networks, so a second service, `ha-proxy`, carries the connection from the host:

- `ha-proxy` runs `socat` from the Home Assistant image, so no extra image is pulled.
- It joins both the `isolated` network and the project's default network, and publishes the ephemeral host port.
- It forwards every connection on port 8123 to the `homeassistant` service, for both HTTP and WebSocket.
- `DockerComposeManager.get_home_assistant_url()` returns `http://localhost:<port>` for that published port.

An outbound call from the configuration under test fails quickly and locally. For a `rest_command`, Home Assistant logs `Cannot connect to host <host>:443 ... DNS server returned general failure`. See the `examples/test_network_isolation.py` example and [Troubleshooting](troubleshooting.md#outbound-calls-fail-with-a-dns-error).

To give a `rest_command` a response instead, declare a [REST command stub](home-assistant-fixture.md#rest-commands).

Traffic between the containers of one Compose project is not blocked. Each project has its own networks, so parallel runs stay isolated from each other.

## Startup Sequence

The `docker-compose.yaml` orchestrates container startup with a health check:

1. **Home Assistant starts** (`containers/homeassistant/entrypoint.sh`):
   - Copies repository configuration into `/config`
   - Starts Home Assistant server
   - Completes onboarding (creates test user)
   - Generates long-lived access token
   - Writes token to shared volume (`/shared_data/.ha_token`)
   - Waits for startup to complete (`/api/config` reports `RUNNING`)
   - Creates ready flag (`/shared_data/.homeassistant_ready`)

2. **Docker Compose health check**:
   - Home Assistant: checks for `.homeassistant_ready` flag
   - `ha-proxy`: starts once Home Assistant is healthy, and checks that a request through it reaches Home Assistant
   - `docker compose up --wait` blocks until both are healthy

## Parallel Test Execution

The environment supports **parallel test runs** via Docker Compose project names:

- Each test session gets a unique project ID (`uuid.uuid4().hex`)
- Containers are named `<project_id>-<service>-1` (e.g., `a1b2c3d4-homeassistant-1`)
- Ports are dynamically assigned (ephemeral mapping), published by `ha-proxy`
- Networks are project-scoped (`<project_id>_default` and `<project_id>_isolated`)
- Volumes are project-scoped (isolated state per run)

This design allows multiple developers or CI jobs to run tests simultaneously without conflicts.

## Home Assistant Image Override

By default, the test harness uses the `homeassistant/home-assistant:stable` Docker image.
You can override this to test against a specific Home Assistant version (e.g. a beta or
release candidate) before `stable` catches up.

### Override Methods

Three methods are supported, in priority order:

#### 1. Environment Variable

Set `HA_IMAGE` before running tests:

```bash
export HA_IMAGE="homeassistant/home-assistant:2026.7"
pytest
```

#### 2. pytest Configuration

Add `ha_image` to your `pyproject.toml`:

```toml
[tool.pytest.ini_options]
ha_image = "homeassistant/home-assistant:2026.7"
```

#### 3. Fixture Override

Override the `ha_image` fixture in your `conftest.py`:

```python
import pytest


@pytest.fixture(scope="session")
def ha_image():
    return "homeassistant/home-assistant:2026.7"
```

### Priority

When multiple methods are used, the priority order is:

1. Environment variable (`HA_IMAGE`) — highest
2. pytest configuration (`ha_image`)
3. Fixture override (the fixture checks env var and config, so overriding the fixture itself gives full control)
4. Default from `docker-compose.yaml` (`homeassistant/home-assistant:stable`) — lowest

### Example Use Case

Testing against a beta version before it reaches `stable`:

```bash
# Test against the 2026.7 beta
HA_IMAGE="homeassistant/home-assistant:2026.7b0" pytest
```
