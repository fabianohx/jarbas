Português: [README.pt-BR.md](README.pt-BR.md)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/jarbas-escuro.png">
    <img src="docs/assets/jarbas-claro.png" alt="Jarbas" width="420">
  </picture>
</p>

<p align="center"><b>Your Claude Code sessions don't stop waiting for you.</b></p>

<p align="center">
  <img src="docs/assets/demo.gif" alt="Jarbas demo: sessions are stuck, it answers what is safe and notifies your iPhone about what needs you" width="800">
  <br><sub><a href="docs/assets/jarbas-showreel.mp4">Watch the video, with sound (30 s)</a></sub>
</p>

# Jarbas

A personal orchestrator for your Claude Code sessions on the Mac. It reads your open sessions and shows, in an app (Mac and iPhone), which ones are stuck waiting for you. In the sessions you allow, it answers on its own whatever is safe.

Interface in English and Brazilian Portuguese (Settings → Language).

- **`jarbasd/`**: Python server, using the standard library and `cryptography` (the server imports it on startup).
- **`app/`**: the Vue 3 app. It is a PWA: on the iPhone, install it from the Home Screen.
- **`extension/`**: Chrome extension. It is Jarbas's browser, used for auto login and by the sessions, through MCP.

**To use Jarbas, read the [guide](docs/guia.md).** It covers per-session levels, Watch closely, Rules, servers, settings, iPhone notifications, auto login, the sessions' browser and artifacts (publishing a folder, `canvas.json`, comments, public link).

## Requirements

- macOS or Linux, with Claude Code sessions running in Rex or tmux. Jarbas reads and answers through them. On Windows, use WSL 2 with tmux ([guide](docs/guia.md#11-windows-wsl-2)).
- `claude` (Claude Code) on the PATH. Jarbas uses `claude -p --model haiku` to read each pending item.
- Python 3 with `cryptography`, and Node (tested with Python 3.13 and Node 22).
- Optional:
  - Tailscale, to open it on the iPhone;
  - Google Chrome, for the extension.

## Install as a Claude Code plugin

```bash
claude plugin marketplace add fabianohx/jarbas
claude plugin install jarbas@jarbas
```

When you open a session, the plugin starts the server in the background at http://127.0.0.1:4790. The first time for each version it builds the app (needs Node). The Chrome extension, the iPhone and the rest: [docs/guia.md](docs/guia.md#2-install).

## Run without the plugin

```bash
pip3 install cryptography   # the server imports it on startup
bin/jarbas up               # builds the app the first time and starts at http://127.0.0.1:4790
```

Without `srv`, run `PORT=4790 python3 -m jarbasd serve` and open http://127.0.0.1:4790. The MCP and the extension look for `http://jarbas.localhost` and then `http://127.0.0.1:4790`. With another port, set `JARBAS_PORT` for the MCP and adjust `ADDRS` in `extension/background.js`; with another address, set `JARBAS_URL` for the MCP.

To develop the app, run `cd app && npm run watch`. It rebuilds on every change; then just reload the page.

Without the plugin, register the MCPs by hand, once, in the repository folder. With the plugin installed, don't: the manual entries hide the plugin's MCPs.

```bash
claude mcp add jarbas-browser -s user -e PYTHONPATH="$PWD" -- python3 -m jarbasd.browser_mcp
claude mcp add jarbas-artifacts -s user -e PYTHONPATH="$PWD" -- python3 -m jarbasd.artifacts_mcp
```

Load the extension from the `extension/` folder (`chrome://extensions` → Developer mode → Load unpacked).

## Tests

```bash
python3 -m pytest -q tests
```

## Useful commands

```bash
python3 -m jarbasd state    # the state the app shows, as JSON
python3 -m jarbasd sombra   # what it would have done in sessions set to Notify (Shadow)
```

Data lives in `~/.jarbas/`. The list of files is in the [guide](docs/guia.md#8-where-data-lives-and-useful-commands).
