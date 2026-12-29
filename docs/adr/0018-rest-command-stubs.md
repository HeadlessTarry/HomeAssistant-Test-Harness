# 🌐 REST command stubs run the real handler

> **Status:** Active
> **Issue:** [#360 — Support stubbing rest_command responses in tests](https://github.com/HeadlessTarry/HomeAssistant-Test-Harness/issues/360)
> **Date:** 2026-12

## 🧭 Context

The Home Assistant container has no route to the internet, so every `rest_command` call fails with a connection error.
A test could not choose a status or content, and could not see what request was made.

## ✅ Decision

- **Run the real handler against a fake HTTP exchange.** The command's URL, header and payload templates render for real, response parsing is Home Assistant's own, and the `timeout` and `connection` errors go through Home Assistant's own error handling. A test can therefore match and read the request as the command rendered it.
- **Mark the running action with a `ContextVar`.** Each `rest_command` action is registered again with a thin wrapper that sets the variable and calls the original handler. It is applied on every registration of a `rest_command` action, so it survives `rest_command.reload`, and it does not depend on `rest_command`'s module layout, which changed between Home Assistant 2026.9 and 2026.12.
- **Replace `_request` on the shared sessions.** The sessions `async_get_clientsession()` returns for each `verify_ssl` and cipher list combination that `rest_command` can ask for get a replacement, which answers only while the variable is set. Other integrations on those sessions are left alone.
- **Replacing the handler is only the fallback, and is not used.** A replacement handler would be simpler, but templates would no longer render, which changes what can be matched and recorded. It is the agreed alternative should the fake exchange prove too brittle.
- **Stub an existing action.** A notify stub refuses an action that exists ([ADR 0015](0015-recording-notifications.md)), because it would replace a real handler. A REST command stub requires an existing action, because the real handler still runs and only the network is replaced, and there is no network to hide.

## 🧱 Platforms and limitations

- **Platform:** the harness's Home Assistant containers only, through the `ha_test_harness` custom component. Checked against Home Assistant 2026.12.
- **Private API:** the decision relies on aiohttp's private `ClientSession._request`, on the parts of `ClientResponse` that the `rest_command` handler reads, and on the registered handler being `Service.job.target`. A release of aiohttp or Home Assistant can change any of these; the component tests and examples then fail.
- **Scope:** `rest_command` only. Requests from anything else are neither recorded nor stubbed.
- **URLs:** a call records the URL as it is sent, which can differ from the rendered text in encoding, host case and default port. A URL condition matches either form.
- **No delay:** a response arrives at once.
- **Digest authentication:** a stubbed request skips aiohttp's middlewares, so no digest exchange takes place and no digest header is recorded.
- **Secrets:** harness messages and logs show header names only. A secret in a URL or body is shown as it is, and `get_rest_command_calls()` returns header values.

## 📌 Consequences

- Tests choose the responses a `rest_command` receives and assert the requests it made, without editing the configuration under test.
- An action with no stubs behaves as before, and its requests are recorded.
- An action whose stubs match no request fails the call, so a wrong URL, header or body does not fall through to the network.
