# RAB Android bridge and action viewer

WW delegates device-side execution to RAB on the Android Termux host. MacroDroid supplies the localhost-only device-action bridge and the persistent action-status overlay; it is not the owner of the remote desktop session.

## Install

Import `integrations/rab/rab-local-android-bridge.macro` into MacroDroid, enable the macro, and ensure MacroDroid's HTTP server is enabled on the configured port (default `8080`). Requests are allowlisted to `127.0.0.1`. Screen capture and UI interaction also require MacroDroid's accessibility service.

A refreshed import link is available at https://macrodroidlink.com/m/hbmE3jBS-I8m (expires 2026-11-29). Importing the updated macro replaces the older bridge configuration; do not run both versions simultaneously.

## Endpoints

All endpoints use `http://127.0.0.1:8080/rab/` and accept only localhost requests.

| Endpoint | Query parameters | Expected response |
|---|---|---|
| `notify` | `title`, `message` | `RAB_NOTIFY_OK` |
| `screenshot` | none | `RAB_SCREENSHOT_OK` |
| `tap` | `x`, `y` | `RAB_TAP_OK` |
| `drag` | `start_x`, `start_y`, `end_x`, `end_y`, `duration_ms` | `RAB_DRAG_OK` |
| `type` | `text` | `RAB_TYPE_OK` |
| `launch_app` | `package` | `RAB_LAUNCH_APP_OK` |
| `ping` | none | `RAB_PING_OK` |
| `stream` | `message` | `RAB_STREAM_OK` |
| `clear` | none | `RAB_CLEAR_OK` |

`stream` publishes transient action-status notifications through MacroDroid. These notifications are separate from the persistent RAB console, which is owned by the native RAB APK and rendered in its embedded WebView. The APK owns the console overlay lifecycle. Dismissing a notification must not stop RAB, close WW, or terminate the VNC/remote-desktop session.

## Action summaries

The viewer should display concise, user-safe activity summaries such as `INSPECT`, `TAP`, `TYPE`, `SCROLL`, `VERIFY`, and `PASS` / `FAIL`. It must not display private reasoning traces, credentials, or raw sensitive content. During interaction tests, update the displayed status as actions happen and dismiss it during test cleanup.

## Verification boundary

The macro JSON is schema-validated and the RAB bridge client has unit tests. Device-level verification requires importing/enabling this version in MacroDroid, confirming the HTTP server and accessibility service, then testing transient notifications, notification dismissal, and continued RAB and remote-session connectivity. Verify the persistent console separately through the native RAB APK. A passing unit test is not evidence that the Android overlay was visually verified.
