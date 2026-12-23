# WW

**A Gemini Web Chat client with a local workspace runtime and browser interface.**

WW uses one shared conversation runtime for its terminal and browser clients. It handles Gemini sessions, explicit tool calls, local command execution, approval prompts, output feedback, and bounded execution loops. The browser frontend is static and can be hosted on GitHub Pages; the authenticated API and all workspace operations remain on the user's device.

The older agent hierarchy, specialist-agent memory, plugin scanner, and experimental orchestration modules remain legacy source awaiting migration. The old src/gemini_bridge.py entry point is retired; use the root gemini_bridge.py terminal or src.dashboard.app browser backend.

## Requirements

- Python 3.11+
- An authenticated Google Gemini Web session
- A Netscape-format browser export named `cookies.txt`, containing `__Secure-1PSID`; `__Secure-1PSIDTS` is optional

## Install

```bash
git clone https://github.com/gemquota/ww.git
cd ww
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

## Authentication

Export your Google cookies from your browser in **Netscape cookies.txt format** and place the file in the WW project root:

```text
ww/
├── cookies.txt
├── gemini_bridge.py
└── ...
```

WW extracts `__Secure-1PSID` and `__Secure-1PSIDTS` from Google-domain entries. It ignores cookies for other domains and never prints cookie values.

Start with the default file:

```bash
python gemini_bridge.py
```

Or specify another file:

```bash
python gemini_bridge.py --cookies /path/to/cookies.txt
```

Set `WW_COOKIE_FILE` to choose a different default path. Explicit `SECURE_1PSID` / `SECURE_1PSIDTS` environment variables, or values in a local `.env`, take precedence over values extracted from the cookie file.

**Security:** `cookies.txt` and `.env` are gitignored. Do not commit or share browser session cookies. They can grant access to your signed-in Google account. Rotate the session if the file is exposed.

## Interactive chat

On startup, WW loads up to 20 recent Gemini conversations and displays them in pages. The default page size is 15.

- Dates appear in a fixed-width column on the **left**, formatted as `DD/MM HH:MM` with leading zeroes and no year.
- Press **Enter** to resume the most recent conversation.
- Enter a visible number to resume that conversation.
- Enter `>` or `<` to move between pages.
- Enter `n` to start a new conversation, or `q` to cancel the picker.

Prompts are entered at `you>`. **Press Enter to add another line; press Escape, then Enter, to send the complete multi-line message.** This keeps pasted scripts and diagnostic batches together as one Gemini turn. Prompt history persists under $XDG_STATE_HOME/ww/history (or ~/.local/state/ww/history), with prompt-toolkit history search and command completion. Gemini responses are rendered as Markdown. Interactive `<ElicitationsGroup>` / `<Elicitation>` suggestions appear as numbered choices; enter a number to send that option's exact `query` as the next prompt.

### Commands

| Command | Action |
|---|---|
| `/new` | Start a fresh Gemini conversation |
| `/context [path]` | Inventory a project, embed text files, sample large files, and attach the JSON snapshot to the active chat |
| `/context refresh` | Rebuild and attach the previously selected project snapshot |
| `/context status` | Show the last export summary |
| `/context exclude DIR` / `/context include DIR` | Add or remove a directory-name exclusion for future exports |
| `/status` | Show the active chat, model, and context settings |
| `/doctor` | Check local WW runtime capabilities without making network requests |
| `/chats` | Browse and switch conversations |
| `/chats FOLDER` | Browse only conversations assigned to a local folder |
| `/folders` | List folders currently in use |
| `/folder NAME` | Assign the active conversation to a folder (creates it if needed) |
| `/folder clear` | Remove the active conversation's folder assignment |
| `/gems` | List, create, edit, delete, or select Gemini Gems |
| `/customize` | Set conversations per page and the default model for new chats |
| `/research [topic]` | Review a Deep Research plan, approve it, and retrieve the finished report |
| `/research --latest` | Recover the latest completed research report from this conversation |
| `/image [prompt]` | Generate an image and save the returned image artifact |
| `/video [prompt]` | Generate a video and save the returned video artifact |
| `/music [prompt]` | Generate original music/audio and save the returned audio |
| `/canvas [Google URL]` | Open Gemini in the optional Android WebView through Termux:GUI |
| `/artifacts` | List locally saved reports, images, videos, and audio |
| `/open N` | Open a saved artifact with the Android or desktop handler |
| `/help` | Show help |
| `/exit` or `/quit` | Exit WW |

Folders are local labels associated with Gemini conversation IDs. They do not create, move, or delete anything in Google's cloud history. A selected Gem and model are defaults for **new** conversations; resuming an existing chat preserves that conversation's own settings.

### One-shot prompt

```bash
python gemini_bridge.py --prompt "Explain TCP versus UDP"
```

## Browser workspace and local backend

The browser frontend is a static page deployed from src/dashboard/chat.html to [https://gemquota.github.io/ww/](https://gemquota.github.io/ww/) by the Pages workflow. The gh-pages root index is also kept in sync for branch-based Pages setups. It contains no Gemini credentials or backend secrets. It connects to the local WW API, which runs on the device and uses the same ConversationRuntime as the terminal. The browser currently provides text chat, streaming, tool execution and Markdown rendering; terminal-only media/Canvas slash commands and multimodal attachment upload/rendering are not yet exposed there.

### Install the backend dependencies

From the WW repository, inside the Debian PRoot environment:

```bash
python -m pip install -r requirements-dashboard.txt
```

### Configure the backend

Put your Gemini cookies.txt in the WW repository root, or set SECURE_1PSID (and optionally SECURE_1PSIDTS) in your local .env. Then configure the API key and workspace:

```bash
export WW_DASHBOARD_API_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
export WW_WORKSPACE="$HOME/path/to/your/project"
```

Keep the API key in your local environment or gitignored .env; never commit it. The default CORS allowlist already includes https://gemquota.github.io. Set WW_CORS_ORIGINS only if you use another frontend origin.

### Start the local API

Run this in the Debian PRoot environment, from the WW repository:

```bash
uvicorn src.dashboard.app:app --host 127.0.0.1 --port 8081

On Termux, use the service wrapper to manage the local API:

```bash
scripts/ww-api start
scripts/ww-api status
scripts/ww-api stop
```
```

The server binds to loopback by default. Chrome may ask for Local Network Access permission when the Pages site connects to localhost; allow it for the trusted Pages origin. PRoot is an execution environment, not a security sandbox. Keep the server running in the foreground when using model-generated tools: write, patch, Git mutation, and shell operations display their approval request in this Termux terminal. Read-only inspection tools do not require approval. Tool commands execute in the same environment as the backend process. Start the API from inside Debian PRoot when you want workspace commands to run there; WW does not launch or switch into PRoot itself.

### Connect the Pages frontend

1. In repository Settings → Pages, select **GitHub Actions** as the deployment source when using the workflow. For branch-based deployment, select gh-pages and the root folder.
2. Open [WW on GitHub Pages](https://gemquota.github.io/ww/).
3. Expand **Backend connection** in the left sidebar.
4. Set the API URL to http://127.0.0.1:8081 when the browser and backend are on the same Android device.
5. Enter WW_DASHBOARD_API_KEY and connect.

For a browser on another device or network, use an HTTPS tunnel or private VPN endpoint that forwards to the local loopback API. Do not expose either local service directly to the public internet. MacroDroid retains port 8080; WW uses port 8081. The Pages frontend requires HTTPS for non-loopback API addresses.

The frontend streams responses and tool lifecycle events, renders Markdown and code blocks locally, and keeps bounded, debounced browser-side conversation history. The API key is held in the current tab's sessionStorage; conversation text is stored in that browser's localStorage until you clear its local history. Gemini conversations themselves remain in the Google account and can be resumed using their conversation IDs.

### Shared API

- GET /api/v1/health — authenticated API health
- GET /api/v1/runtime — workspace, runtime and credential readiness
- POST /api/v1/chat/stream — streaming chat and tool lifecycle events (SSE)
- POST /api/v1/providers/gemini/review — authenticated, model-only Gemini Web review without local tool execution
- POST /chat — non-streaming compatibility endpoint
- POST /tools/execute — opt-in read-only direct tool API; disabled unless WW_REMOTE_TOOLS_ENABLED=1

Model-generated privileged tool calls are handled by the shared runtime and require local approval in the backend terminal. The direct browser tool endpoint remains read-only and disabled by default.
### Gemini Web review bridge

The authenticated `POST /api/v1/providers/gemini/review` route exposes the
existing cookie-authenticated Gemini Web session for model-only review
requests. It uses the shared `WWClient` transport but bypasses the local
tool-execution loop, so a caller cannot invoke workspace writes, shell tools
or RAB through this endpoint.

The API remains loopback-only by default. Remote use from Muse requires an
explicit private HTTPS tunnel/VPN and the local API key; do not expose the
backend directly to the public internet. Google session cookies never leave
the WW device. See [the endpoint contract](docs/api/dashboard.md#gemini-web-review-adapter).

### Project context export and attachment

Run `/context` from inside a project to detect its Git/project root, recursively inventory its directories and files, and attach a structured JSON snapshot to the active Gemini conversation. You can also pass an explicit path:

```text
/context ~/projects/mocean
/context refresh
/context status
/context exclude assets
/context include assets
```

Small text files are embedded in full. Large text files are sampled from their beginning and end, while binary files are inventoried without embedding their bytes. Common generated directories are skipped. Sensitive files such as `.env`, browser cookies, and private keys remain in the inventory but their contents are omitted. The export is written to `.ww/project-context.json`, which is gitignored, and the default embedded-content budget is 12 MiB. WW refuses to attach an export larger than 20 MiB. Additional directory-name exclusions and explicit inclusions are saved in local WW settings. Explicit inclusions can restore normally skipped generated directories; version-control metadata directories remain excluded.

You can also run the exporter without starting WW: `python -m src.project_context --root /path/to/project --output /tmp/project-context.json`. Its defaults are a 256 KiB full-text threshold, 32 KiB samples from each end of larger files, an 8 MiB per-file hashing ceiling, and a 12 MiB total embedded-content budget.

This sends the JSON file through `gemini-webapi`'s file attachment support in the existing conversation. It does not upload the project to a WW server. Review the export before sharing it: filenames, source code, and other non-sensitive text are still sent to Gemini.

## Deep Research and generated media

WW keeps Gemini's structured response instead of flattening everything into a text string. This is important because Deep Research reports, generated images, videos, and music/audio are attached as separate objects by `gemini-webapi`.

### Deep Research

Start a research task in the current conversation:

```text
/research Compare current open-source local browser engines for Android
```

WW displays the proposed plan and its steps before asking for confirmation. Once approved, it waits for the finished report and renders the Markdown document, including its source list. Gemini does not currently expose a reliable percentage or detailed progress state through the underlying web client, so WW shows an activity spinner rather than inventing a progress bar.

Research reports can take several minutes. The wait timeout is 30 minutes. If the terminal session is interrupted or the report is still running, resume the same Gemini conversation and use:

```text
/research --latest
```

This searches the active conversation history for a completed report.

### Image, video, and music generation

Use explicit commands so WW can phrase the request for the appropriate Gemini generation capability:

```text
/image A detailed cutaway illustration of a deep-sea hydrothermal vent
/video A short cinematic underwater shot of a manta ray
/music Original ambient electronic music with warm analogue textures
```

You can omit the prompt after a command and paste a multi-line prompt, ending with a line containing only `.`. Gemini account eligibility, regional availability, usage limits, and subscription requirements still apply. WW cannot grant features that Google has not enabled for the account.

Generated images, videos, and audio are downloaded using the media objects' own save methods. Images are previewed inline when `chafa` or `viu` is installed; otherwise WW prints their saved paths. On Android, `/open N` hands a file to `termux-open` when available. Desktop environments can use `xdg-open`.


### Embedded Gemini Canvas workspace on Android

On Android, `/canvas` opens a **WW-owned native Activity with Gemini rendered inside an embedded Android WebView**. This is no longer just a bare browser launch: the workspace includes native Back, Forward, Reload, Gemini-home, and Done controls, a status line, and a full-height WebView. Your WW terminal session remains available in the background, so you can switch back to the conversation without closing the Canvas workspace.

The WebView is the actual Android browser engine. Gemini Canvas remains Google's own interactive web application; WW does not attempt to parse or imitate its editor.

Setup is optional:

1. Install the **Termux:GUI** Android add-on from [F-Droid](https://f-droid.org/packages/com.termux.gui/) or its [official releases](https://github.com/termux/termux-gui/releases).
2. In regular Termux (outside the Debian proot), install the Python bindings:

   ```bash
   pkg install python
   python -m pip install termuxgui
   ```

3. Start WW in Debian and run `/canvas`.

The first launch asks for permission to enable JavaScript. Navigation inside the WebView is restricted to HTTPS Google-owned hosts used by Gemini and sign-in. Other ordinary HTTP(S) links are handed to Android's external browser, keeping unrelated sites out of the JavaScript-enabled Google session. Sign in inside this WebView if prompted: its cookie store is separate from Chrome's.

If WW cannot find the Termux host interpreter, set `WW_TERMUX_PYTHON` to its path, normally `/data/data/com.termux/files/usr/bin/python`. If your Termux home is mounted somewhere other than the default shared-home path, set `WW_TERMUX_HOME` as well.

This depends on Termux:GUI, the installed Android System WebView, Google's current Gemini web UI, and Canvas being enabled for the account. It has not been device-tested as part of the repository CI. If Google blocks embedded sign-in on a particular device/account, use the regular Android browser instead.

### Artifact storage

Artifacts are stored locally, grouped by Gemini conversation ID:

```text
~/.local/share/ww/artifacts/
└── CONVERSATION_ID/
    ├── research/
    ├── images/
    ├── videos/
    └── audio/
```

Set `XDG_DATA_HOME` to move the storage root. Use `/artifacts` to list saved files and `/open N` to open one. WW does not upload these local files anywhere.


## Local settings

WW stores preferences and folder assignments in:

- `~/.config/ww/settings.json`, or
- `$XDG_CONFIG_HOME/ww/settings.json` when `XDG_CONFIG_HOME` is set.

The settings file contains the chat page size, default model, default Gem ID, and local chat-folder assignments. It contains no authentication cookies.

## Core architecture

```text
Terminal CLI ───────┐
                    ├── ConversationRuntime ── WWClient ── Gemini Web Chat
GitHub Pages UI ────┘          │
                               ├── Tool protocol and schema validation
                               ├── Local approval and audit
                               └── Termux / PRoot process and workspace tools
```

The terminal and browser use the same stateful Gemini transport, tool registry, execution policy, and feedback loop. The browser page is only a client: it does not execute commands itself and does not contain Gemini credentials. The backend runs on the user's device, where workspace access, subprocess execution, and local approval take place.

## Notes

WW uses the unofficial `gemini-webapi` integration. Google can change its web interface or invalidate session cookies, so the integration may need maintenance. This is a web-session client, not an official Google API.


The Termux acceptance harness runs the unit suite, exercises workspace reads/writes, tests process-group timeout cleanup, starts the local API against a temporary workspace, and verifies authentication, runtime readiness, Pages CORS and browser-page serving. It uses placeholder credentials and does not make a live Gemini request.

## Development

```bash
python -m pip install -r requirements-dashboard.txt
python -m compileall -q src scripts tests gemini_bridge.py ww_dev.py
python -m scripts.check_frontend_js  # requires Node.js
python -m scripts.termux_acceptance
```
