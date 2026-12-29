# Jarbas guide

Português: [guia.pt-BR.md](guia.pt-BR.md)

This guide shows how to install and use Jarbas. Every limit and every message quoted here comes from the repository code. Where the guide says "default", the value is the factory one; the app and the code change only what the section explains.

In this guide:

1. [What it is and requirements](#1-what-it-is-and-requirements)
2. [Install](#2-install)
3. [Daily use](#3-daily-use)
4. [What Jarbas never does on its own](#4-what-jarbas-never-does-on-its-own)
5. [Browser for the sessions](#5-browser-for-the-sessions)
6. [Artifacts](#6-artifacts)
7. [Security](#7-security)
8. [Where data lives and useful commands](#8-where-data-lives-and-useful-commands)
9. [Common problems](#9-common-problems)

## 1. What it is and requirements

- Jarbas is a local server for the Mac. It reads your open Claude Code sessions and shows, in an app (Mac and iPhone), which ones are stuck waiting for you.
- For each session you choose the level: **Off** (does not read), **Notify** (shows it and notes what it would do) or **Act** (answers on its own whatever is safe).
- Commit, push, deploy, delete, and anything that touches production or messages always stay with you (section 4).
- Its own browser, built on a Chrome extension, serves auto login and the Claude Code sessions.
- The mockups the sessions make open in Jarbas, as boards on a canvas, with comments that go back to the session.

Requirements:

| Item | What it is for |
| --- | --- |
| macOS or Linux (on Windows, WSL 2: see 1.1) | Jarbas reads the sessions and opens Chrome on the same machine. |
| `claude` (Claude Code) on the PATH | Lists the sessions (`claude agents --json --all`) and reads each pending item with `claude -p --model haiku`. |
| Claude Code sessions in Rex or tmux | Jarbas reads the screen and types the answer through them. |
| Python 3 with `cryptography` | The server imports `cryptography` on startup (phone notifications). Install it with `pip3 install cryptography`. Tested with Python 3.13. |
| Node (tested with 22) | Builds the app on the first start of each version (`npm ci` and `npm run build`). |
| Google Chrome (optional) | Extension, auto login, the sessions' browser and PNG export (`/Applications/Google Chrome.app`, or `google-chrome`/`chromium` on the PATH). |
| Tailscale (optional) | Open it on the iPhone and share artifacts. |

### 1.1 Windows (WSL 2)

Jarbas reads and types into the sessions through tmux, which on Windows only exists inside WSL. This is the same path Claude Code itself uses for agent teams on Windows.

1. Install WSL 2 with Ubuntu (`wsl --install` in PowerShell) and, inside it, Claude Code, Python 3, Node and tmux (`sudo apt install tmux python3-cryptography`).
2. Keep your projects inside WSL (`~/projects/...`), not under `/mnt/c`: it is much faster.
3. Open every Claude Code session inside tmux (`tmux new -s my-project`, then `claude`). A session outside tmux shows up in the app, but Jarbas cannot read its screen or answer it.
4. Install the plugin and start Jarbas inside WSL, as in section 2. `jarbas open` opens the app in the Windows browser.
5. Chrome and the extension stay on Windows. WSL 2 forwards `localhost`, so the address `jarbas up` prints works there.

PNG export only works if Chrome or Chromium is also installed inside WSL; without it, the rest works. Native Windows (PowerShell, Windows Terminal) is not supported.

## 2. Install

### 2.1 Claude Code plugin

```bash
claude plugin marketplace add fabianohx/jarbas
claude plugin install jarbas@jarbas
```

The first command fetches `fabianohx/jarbas` from GitHub. To install from a local clone, add the folder:

```bash
claude plugin marketplace add /path/to/clone/jarbas
claude plugin install jarbas@jarbas
```

Once installed, the plugin:

- starts the server in the background when you open or resume a session (`SessionStart` hook, which runs `jarbas up --quiet`), if nothing is running;
- on the first start of each version, builds the app (`npm ci` and `npm run build`, in `app/`; the log goes to `~/.jarbas/server.log`);
- gives the sessions the browser (`mcp__plugin_jarbas_browser__*`) and artifact publishing (`mcp__plugin_jarbas_artifacts__artifact_publish`), with no `claude mcp add`;
- copies the Chrome extension to `~/.jarbas/extension`.

The server answers at `http://127.0.0.1:4790` (the `PORT` environment variable sets the port). There is one server per machine (`~/.jarbas/server.lock`): if `srv` already serves Jarbas at `http://jarbas.localhost`, the plugin uses that one.

The plugin puts the `jarbas` command on the PATH of Claude Code sessions. In a regular terminal the command does not exist: use the plugin path (`~/.claude/plugins/cache/jarbas/jarbas/<version>/bin/jarbas`) or `bin/jarbas` from the clone.

| Command | What it does |
| --- | --- |
| `jarbas up [--quiet]` | Starts the server if nothing answers (it does not start a second one) and prints the address. |
| `jarbas down` | Stops what `jarbas up` started. If `srv` started it, use `srv down jarbas`. |
| `jarbas status` | Says whether it is running and where. Exits with code 1 if it is down. |
| `jarbas logs [-n N]` | Shows the end of `~/.jarbas/server.log` (50 lines by default). The file only exists if `jarbas up` started the server; with `srv`, use `srv logs jarbas`. |
| `jarbas open` | Opens the app in the browser. |
| `jarbas extensao` | Copies the extension to `~/.jarbas/extension` and says how to load it. |

With no argument, `-h`, `--help` or `help`, the command prints usage; a subcommand that does not exist prints usage and exits with code 2. Installing without the plugin (from the repository folder) is in the [README](../README.md#run-without-the-plugin).

### 2.2 Chrome extension

```bash
jarbas extensao
```

1. Open `chrome://extensions`.
2. Turn on **Developer mode**.
3. Click **Load unpacked** and choose `~/.jarbas/extension`.

The extension follows the plugin: when the version changes, `jarbas up` copies the new one and asks the connected extension to reload. Shortcuts:

| Shortcut | What it opens |
| --- | --- |
| `⌥⇧J` | The Jarbas side panel (servers and fix requests). |
| `⌥⇧E` | The same panel, already selecting an element on the page to request a fix. |

### 2.3 iPhone, through Tailscale

The server listens only on `127.0.0.1`. The iPhone reaches the app through an `https://<your-mac>.<tailnet>.ts.net` address, which Tailscale Serve publishes inside your tailnet:

```bash
tailscale serve --bg --https=443 http://127.0.0.1:4790
```

If you use `srv` (a local servers tool, not part of this repository), `srv up -e PORTLESS_TAILSCALE=1` does the same.

Then:

1. In Safari, open the address, tap Share and choose **Add to Home Screen**.
2. Open the app from the Home Screen.
3. In **Settings → Watch and notifications → Phone notifications**, tap **Turn on** and then **Test**.

Anyone on the tailnet who is not the owner can only see and comment on artifacts; only the owner answers. The owner is the Tailscale login of this machine. To pin another one, set `JARBAS_OWNER` (the login) in the server environment. The notification keys live in `~/.jarbas/vapid.json`.

### 2.4 Check that it works

| Step | Expected result |
| --- | --- |
| `jarbas status` | `no ar: http://...`. If it says `fora do ar (jarbas up)`, run `jarbas up` and, if that fails, `jarbas logs`. |
| `jarbas open` | The app opens. In the corner, it shows `<machine> · live`. |
| **Sessions** tab | Lists the open Claude Code sessions. |
| In a session with the plugin, ask for `browser_list_browsers` | Lists the connected Chrome. Without the extension, the tools answer `The Jarbas extension is not connected in Chrome.` |
| **Settings → Artifacts** | The **Session mockups in Jarbas** switch must be on for publishing to work (section 6.1). |

## 3. Daily use

The app has four tabs and two buttons at the top:

| Tab (wide / narrow screen) | What it shows |
| --- | --- |
| **Needs you** / **For you** | The pending items waiting for a decision from you. |
| **Jarbas decided** / **Decided** | Everything it did or would have done today. |
| **Sessions** | Each open session, with state, goal and history. |
| **Servers** | The dev servers and the screen fixes. |

At the top: **Acts on** (a button with the summary of the levels; it opens **How much Jarbas does**) and **Settings**. The line under the title shows how many sessions are on Act, Notify and Off, and the **Change** button.

### 3.1 For you: the card

Each card is a stuck session. It shows the session name, how long it has been waiting, the question and, when there is one, the context, the options and the preview of the prototype it published.

| Element | Meaning |
| --- | --- |
| Options with **Jarbas recommends** | The option Jarbas would pick. **Send: option** sends the chosen one (the recommended one comes selected). |
| **Send the instruction**, **Send the next step**, **Ask for another approach**, **Compact now**, **Check and close** | The button changes with the type of the pending item. |
| **Jarbas proposes** | A text answer Jarbas wrote. With **Your rule**, the answer comes from a rule of yours (section 3.5). |
| Bar with seconds and **Cancel** | Jarbas is going to answer on its own, on Act. It warns you first (default: 60 s) and you cancel. |
| `+N pending` | The session has other pending items that depend on you. |
| **Understand** | Opens the detail (below). |

**Understand** opens a sheet with the question, the context, what each answer does, Jarbas's recommendation with the reason, the session goal, what has been done and what else depends on you. From there you:

- send the chosen option or **Other answer…** (up to 2000 characters);
- use **Send this answer** or **Edit first** on Jarbas's proposal;
- open the session (**View session**);
- use **Re-evaluate**, which rereads the session from scratch, looks at the screen and resumes it if it dropped from a connection error.

With two or more pending items, **Answer in sequence** opens one at a time, full screen.

When the session is waiting for something in the terminal (a permission, for example), the card shows `Answer in the terminal.` and Jarbas does not type.

### 3.2 Levels per session

In **Acts on** (or **Change**), the **How much Jarbas does** window lists the open sessions, each with three buttons:

| Level | What happens |
| --- | --- |
| **Off** | Jarbas does not read or notify. |
| **Notify** | Shows the cards and the notifications and notes what it would answer (Shadow). You decide. |
| **Act** | Answers and moves on by itself when it is simple. Commit, push, deploy and delete stay with you. |

- **New sessions start at**: the level of sessions that open later. The default is **Off**. Sessions that are already open keep the level they have.
- **Jarbas on**: the master switch. When off, it only shows the pending items: it does not read in depth, notify, record Shadow or type in any session. The levels are kept.
- **Ignored folders** (in **Settings → General**): Jarbas never reads these folders, at any level.
- The level belongs to the session and survives `/clear` (Jarbas follows the process in the same folder).

**Shadow.** On Notify, Jarbas notes what it would answer. When you answer, it compares and marks `same as you` or `different from you`. With 5 or more cases and 90% or more the same, the **Let it act** button appears and moves the session to Act. On **Act**, Jarbas answers only when it picks the option Claude itself recommended and no lock from section 4 fires.

### 3.3 Jarbas decided

One line per decision of the day. The symbols:

| Symbol | Meaning |
| --- | --- |
| `✓` | Did it (answered, sent the next step or got into a page). |
| `↻` | Resumed (sent `continua` after a connection error), followed a rule of yours or acted in a Watch closely session. |
| `◌` | Shadow: would have answered, and did not. |
| `✕` | Failed or gave up. |

Click a line to see the request and the rule that applied. The reason for each pending item that stayed with you goes to `~/.jarbas/recusas.jsonl`. The same content, per session, appears in the **Sessions** tab.

### 3.4 Watch closely

For a session you want to see finished, open the session and click **Watch closely**. The window is one sentence:

> Watch closely for **[30 min | 1 hour | 2 hours | 4 hours | until done]** and keep pushing until **[the mapped goal | another goal…]**. At each stop, **[continue without asking | send an instruction of mine…]**. At the end, ask for: …

- **Continue without asking** sends: `Go to the next step of the goal without asking me. Only stop for commit, push, delete or production.` With **send an instruction of mine…**, Jarbas sends your text (up to 400 characters) plus the next step.
- The default is 2 hours. **Until done** has a cap of 8 hours.
- The end requests are checkboxes: **Tests**, **Validation loop** (clean cycles and maximum are adjustable; default 2 and 5, maximum 20), **Design · frontend-design** and **Clarity · product-designer**. Tests, Loop and Clarity come checked; Design comes off. The window shows the exact text that goes at the end.
- Only your part is left? Jarbas sends the end requests and stops pushing.
- The **WATCH CLOSELY** banner in the session shows what is left, until when and how many answers it gave. **Adjust** changes the window and **Stop** returns the session to its previous level.
- Time is up: Jarbas goes back to the previous level and notifies your phone.
- Under Watch closely, the session keeps going even with the weekly quota above the limit, up to 95%.
- The lock on commit, push, deploy and delete still applies.

### 3.5 Rules and Learn from you

**Settings → Rules** stores orders from you, the way you would say them. Each rule has:

- **When**: the situation, from the point of view of the stuck session (up to 200 characters);
- **Do**: the text Jarbas sends (up to 400 characters);
- **Where**: all sessions, one project (worktrees count together) or one session. The session rule wins first, then the project rule, then the all-sessions rule.

To create one: write the rule (up to 600 characters) and click **Understand**. Haiku splits When and Do for you to check. Then:

- **Save · starts in Shadow**: Jarbas only notes what it would do until it gets it right 3 times, matching what you did. Then it starts applying on its own.
- **Turn on directly**: applies right away. There is also **Turn on without Shadow** on a rule that is still in Shadow.

Editing a rule's text puts it back in Shadow. Jarbas does not repeat the same rule at two stops in a row, does not exceed the hourly message limit (**Nudges**) and does not send a rule that touches anything from section 4.

**Learn from you** (a button in the same panel) reads what you answered to the sessions in the last 7, 14 or 30 days and suggests rules:

1. The `scripts/minerar.py` script gathers the stops into `~/.jarbas/aprendizado/paradas.jsonl`.
2. Sonnet points out patterns by stop number. The code does the checking: a suggestion only passes with 3 or more occurrences, from the right project, with no lock word and not already existing.
3. The suggestions (up to 8, most repeated first) are kept in `~/.jarbas/sugestoes.json`. **Add · in Shadow** creates the rule; **Dismiss** removes the suggestion and it does not come back in later reads.

### 3.6 Servers

The **Servers** tab shows the dev servers and the Claude session that owns each one. The owner is the session that ran `srv up`; you can pick another (**Link**). Without `srv` on the machine, Jarbas lists the processes in folders with a git repository that answer HTTP on open ports (`JARBAS_SERVERS=portas`).

On a server's screen:

- You see a real Chrome tab on the Mac, in the "Jarbas" group (on the iPhone, it gets the size of the screen). The **‹**, **↻** and **Aa** buttons (type in the focused field, never a password) act on it. **Sign in with the saved password** uses the login from section 3.9.
- **Select** lets you point at elements (up to 12 points), write what to change and send it to the session. You can attach **+ It should look like this** (a Jarbas artifact or a screenshot). **See what will be sent** shows what the session will receive.
- When the session answers, the request stays in **Check**: **Looks good** closes it; or write what is missing and **Send again**.

The extension's side panel (`⌥⇧J`, `⌥⇧E`) does the same from Chrome, without opening the app.

### 3.7 Settings

Each change saves right away, in `~/.jarbas/ajustes.json` (the `continua` switch and **Jarbas on** live in `escopo.json`). It applies to all sessions. Ranges and defaults:

| Setting (section) | Default | Range |
| --- | --- | --- |
| Hold everything with the weekly quota above (When it acts on its own) | 80% | 50 to 100 |
| Notice before typing (When it acts on its own) | 60 s | 0 to 600 |
| Wait after your last keystroke (When it acts on its own) | 90 s | 0 to 600 |
| Nudge a session that stopped before the goal (Nudges) | on | on or off |
| Maximum per session, per hour (Nudges) | 5 | 0 to 30 |
| Calls you after (Nudges) | 2 | 1 to 10 |
| Send `continua` on its own (Connection error) | off | separate switch, on Notify and Act |
| Wait before each attempt (Connection error) | 30, 120, 300 s | 5 to 3600 |
| An error older than this stays with you (Connection error) | 60 min | 5 to 1440 |
| Sign in on its own to local pages (Auto login) | on | on or off |
| Attempts when it fails (Auto login) | 3 | 1 to 10 |
| Interval between attempts (Auto login) | 10 min | 1 to 240 |
| Session mockups in Jarbas (Artifacts) | off | on or off |
| Suggest `/compact` with context at (Watch and notifications) | 50% | 10 to 95 |
| "Going in circles" with the same error (Watch and notifications) | 3 times | 2 to 20 |
| Daily summary at (Watch and notifications) | 6 pm | 0 to 23 |

A value outside the range goes back to the default. **Reset everything to default** (at the end of the page) does not touch the session levels, the ignored folders, the `continua` switch or **Jarbas on**. The **Always yours** section lists what no setting unlocks (section 4).

**Language** (**Settings → Language**): **Automatic**, **English** or **Português (Brasil)**. **Automatic** follows the browser language. The choice applies to the app, the phone notifications and the messages Jarbas sends to the sessions.

Quota: above the limit, Jarbas holds what it would do on its own and notifies your phone. Sessions under Watch closely keep going up to 95%.

### 3.8 iPhone notifications

With notifications on (section 2.3), the phone receives:

- a new pending item that depends on you (next step, context and closing do not notify; stuck and circles do);
- the daily summary, at 6 pm by default, once a day;
- the weekly quota above the limit;
- a connection error it could not resume, or a login that did not work;
- the end of the time of a session under Watch closely;
- a fix request ready to check;
- a pending item it could not answer on its own;
- under Watch closely, when only your part is left (it sends the end requests);
- Jarbas going down, when it comes back: `I went down at HH:MM and came back at HH:MM (N min out)`. The notification only goes out if it was down for more than 90 s without being turned off on purpose.

On the iPhone, the notification only arrives with the app opened from the Home Screen. If the browser blocked it, allow it in the site settings.

### 3.9 Auto login

When a session stops asking for a login on a local page (`localhost`, `127.0.0.1` or `*.localhost`), Jarbas signs in for you through the extension, in its own background tab. The login comes from one of these places:

- `~/.jarbas/.env`, which applies to every local page and every worktree:

  ```bash
  JARBAS_LOGIN_EMAIL=your-email
  JARBAS_LOGIN_SENHA=your-password
  ```

  A project with its own account uses the same keys with its name at the end, in uppercase and with `_` in place of `-`. These apply to `bsoft.localhost` and its worktrees; the other projects keep the general login:

  ```bash
  JARBAS_LOGIN_EMAIL_BSOFT=project-email
  JARBAS_LOGIN_SENHA_BSOFT=project-password
  ```

  Keep the file readable only by you: `chmod 600 ~/.jarbas/.env`. Jarbas does not check the file permissions.
- The password saved in Chrome, when there is no `.env`. It only works on the exact host where the password was saved.

Conditions: extension connected, **Sign in on its own to local pages** on, session on Notify or Act (or under Watch closely). It tries once per stop; if it fails, it repeats up to the attempts limit, with the interval from the setting. When it signs in, it tells the session: `Logged in to <host> in Chrome.` The **Settings → Auto login** screen shows `~/.jarbas/.env · configured` or `no .env · password saved in Chrome`; it never shows the password.

The password never goes through Haiku, the app or the log.

### 3.10 Always on (optional)

`scripts/manter-no-ar.sh` starts Jarbas again when it goes down (`srv up` does not start a second one if it is already running). Schedule it with launchd: create `~/Library/LaunchAgents/com.jarbas.manter-no-ar.plist` with `RunAtLoad` and a `StartInterval` of 300 seconds. First, adjust in the script the `PATH`, the `PY` (the Python that has `cryptography`) and the `cd` to the repository folder. The script uses `srv up -e PORTLESS_TAILSCALE=1`; without `srv`, replace that line with `bin/jarbas up --quiet`.

## 4. What Jarbas never does on its own

These locks apply on Act, in Shadow, in your rules and under Watch closely. They depend on the code, not on Haiku.

1. **Lock words.** If the question, the option or the effect of the option contains one of these (case-insensitive), the pending item stays with you. They come from `NEVER` in `jarbasd/decide.py`. The list is matched against the text of the session, so it includes Portuguese terms:

   `commit`, `push`, `deploy`, `merge`, `rebase`, `apag…`, `delet…`, `remov…`, `drop`, `produç…` / `produc…`, `prod`, `force`, `publica…`, `envia ` / `envio `, `e-mail`, `whatsapp`, `mensage…`, `pagar`, `pagamento`, `cobr…`, `senha`, `login`, `logar`, `token`, `migra…`.

   Negated mentions (`sem commit`, `não vai fazer push`, `nada de deploy`, `nenhum merge`, `antes de qualquer commit`) are removed from the count before the lock.
2. **Only the option Claude recommended.** If Jarbas would pick another one, it does not answer.
3. **Answers that depend on you.** Options such as `não sei`, `depois eu vejo`, `vou ver`, `preciso ver` or `outro…` never go to Act.
4. **Raising a limit you set** (cap, limit, maximum, cycles, attempts, rounds, budget): it raises it at most once per session; the next one is yours.
5. **A session waiting for something in the terminal** (a permission, for example): it does not type.
6. **You typing.** It waits 90 s (default) after your last keystroke in the session.
7. **Weekly quota above the limit** (default 80%): it holds everything. Sessions under Watch closely keep going up to 95%.
8. **Off and ignored folders.** It does not read, notify or type.
9. **Jarbas off.** It only shows the pending items: it does not notify, record Shadow or type.
10. **Your rules.** The same word lock applies to the question and to the rule text; the same rule does not apply at two stops in a row; the hourly cap from **Nudges** applies.
11. **A question that mixes decisions with something that is yours** (Watch closely): it answers only the decisions and says the rest stays with you.

The list the app shows in **Settings → Always yours** is shorter (`commit`, `push`, `deploy`, `merge`, `rebase`, `delete`, `production`, `publish`). The lock in the code is the one in the list above.

## 5. Browser for the sessions

Sessions with the plugin use the Mac's Chrome through Jarbas's browser. The extension opens pages in tabs of the **Jarbas** group (orange), in the background, without touching your mouse or focus. You see the Jarbas cursor moving to the target.

Flow:

```text
browser_open → browser_snapshot → browser_click / browser_type → browser_snapshot
```

1. `browser_open` opens a URL. It reuses the tab of the same project on the same site; `new: true` forces a new tab.
2. `browser_snapshot` lists the elements on the page, each with a `ref`.
3. `browser_click`, `browser_type` and `browser_form_input` act by `ref`.
4. A new `browser_snapshot` shows the result.

Tools, by type:

| Type | Tools |
| --- | --- |
| Tabs | `browser_tabs`, `browser_open`, `browser_navigate`, `browser_history`, `browser_close` |
| Read | `browser_snapshot`, `browser_read_page`, `browser_page_text`, `browser_find`, `browser_screenshot`, `browser_console`, `browser_network`, `browser_performance` |
| Act | `browser_click`, `browser_hover`, `browser_drag`, `browser_type`, `browser_key`, `browser_keys`, `browser_form_input`, `browser_scroll`, `browser_scroll_to`, `browser_resize` |
| Wait | `browser_wait`, `browser_wait_for` |
| Files | `browser_file_upload`, `browser_upload_image`, `browser_gif` |
| Advanced | `browser_eval` (read and check), `browser_batch` |
| Several Chromes | `browser_list_browsers`, `browser_select_browser` |

What the browser does not do:

- It only opens `http` and `https` on regular sites. Never `chrome://`, `file://`, the Chrome Web Store or `user:password@host`.
- It only acts on tabs of the "Jarbas" group, never yours. They close on their own when the session ends, when a validation cycle ends clean or after 30 min unused, with at most 5 per session. The one in front never closes. Auto login and the servers panel only open local pages (`localhost`, `127.0.0.1`, `*.localhost`).
- It does not type in password fields. Login with a saved password only works on local pages.
- It blocks downloads (they come back in `downloads`); it only downloads with `browser_click` and `download: true`, after asking you.
- It does not upload a file that looks like a secret (`.env`, key, credential) in `browser_file_upload`.
- It closes browser `alert` and `confirm` on its own (`confirm` is cancelled) and reports them in `dialogs`. A popup in front of the target is closed by `browser_click` (it comes back in `closedPopup`).
- With more than one Chrome connected, choose with `browser_list_browsers` and `browser_select_browser`.

When Jarbas is down, the tools answer `Jarbas is not running. Start it with: jarbas up (or srv up in the Jarbas folder).` Without the extension: `The Jarbas extension is not connected in Chrome.`

## 6. Artifacts

The HTML mockups the sessions make open in Jarbas, at `/a/<id>`, on the Mac and the iPhone. The list lives at `/a`.

### 6.1 Turn it on

1. Open **Settings → Artifacts** and turn on **Session mockups in Jarbas**. The default is off.
2. Done: with the plugin, the `mcp__plugin_jarbas_artifacts__artifact_publish` tool is already in the sessions.

When off, the tool answers `OFF: Artifacts in Jarbas is turned off in Settings. Publish to Claude Artifacts.` and the session publishes to Claude Artifacts. Artifacts already published keep opening.

### 6.2 Publish a .html

The session calls `artifact_publish` with `path` (the `.html`, inside your home folder or the sessions' scratch folder, `/private/tmp/claude-<uid>`; up to 5 MB) and, optionally, `title` (up to 120 characters).

- The answer brings `Published as v1. Link: http://jarbas.localhost/a/<id>` and, with Tailscale, the iPhone link.
- Publishing the same file again creates the next version (v2, v3…) at the same link. With no change, it answers `No change since v<N>.`
- If the session only edits the `.html` without republishing, Jarbas notices and creates the version on its own, after the file stays still for 2 s. The open page updates within seconds.
- A single `.html` opens in two boards: **Desktop · 1280** (1280 x 800) and **Mobile · 390** (390 x 844), side by side. Each version is kept as `v<N>.html` and all of them are stored.

### 6.3 Publish a folder

For several screens, A/B/C proposals or mobile, the session publishes a folder (as in Claude Design):

- one regular `.html` per board (never `.dc.html`, which Jarbas refuses);
- a `canvas.json` at the root, saying where each board goes;
- optionally, images, fonts, CSS and JS that the boards use.

Publishing the same folder again becomes the next version of the same link. Each board is a single screen; the explanation goes in the session's reply, not in the board. Mobile is its own 390 x 844 board.

Without `canvas.json` (or with no board in it), each `.html` at the root becomes a 1280 x 800 board, in a row, in alphabetical order, with 80 px between them.

### 6.4 `canvas.json` reference

The format is the Claude Design one, with only what Jarbas shows. Unknown fields are dropped; a number outside the limit becomes the limit; text loses control characters and line breaks and is cut at the maximum length.

Root:

| Field | Type | Default | Limit |
| --- | --- | --- | --- |
| `title` | text | the publication title, the `<title>` of the main board or the folder name | 120 characters |
| `boards` | object: file → board | none | 64 boards |
| `order` | list of files | the boards in alphabetical order | only entries in `boards` count; the rest go at the end, in alphabetical order |
| `notes` | object: id → note | none | 100 notes |
| `pages` | list of `{id, name}` | no pages | 40 pages; `id` from 1 to 40 characters in `[A-Za-z0-9_-]`; `name` up to 60 |
| `launch` | `{view, file, page}` | opens the whole canvas | `view`: `canvas` or `focused`; `focused` requires a `file` that is a board |

Each board in `boards` (the key is the path of the `.html` in the folder):

| Field | Type | Default | Limit |
| --- | --- | --- | --- |
| `x`, `y` | number | 0 | from -1,000,000 to 1,000,000 (one decimal place) |
| `w`, `h` | number | 800 and 600 | from 40 to 8000 |
| `title` | text | the HTML `<title>` or the file name | 120 characters |
| `is_interactive` | `true` | `false` | only `true` counts. Marks the board as having clicks or animation: it gets **Play** and **Restart** |
| `expand` | `"fill"` | none | only `"fill"` counts. In focused mode it opens on **Fill** (on the phone it opens on **Fit**) |
| `page` | id of a page in `pages` | first page | an id that does not exist becomes none |

Each note in `notes` (the key is the id, 1 to 40 characters in `[A-Za-z0-9_-]`):

| Field | Type | Default | Limit |
| --- | --- | --- | --- |
| `kind` | `"title1"` | required | only `title1` is accepted; stickies and shapes from the Claude editor are dropped |
| `text` | text | required | 200 characters; a note with no text is dropped |
| `x`, `y` | number | 0 | from -1,000,000 to 1,000,000 |
| `maxW` | number | no maximum width | from 40 to 40,000. The title has one 72 px line and shrinks to fit `maxW`, down to 12 px |
| `maxH` | number | none | from 20 to 4000. Jarbas keeps it, but the app does not use it |
| `page` | page id | first page | as in the boards |

Rules that apply together:

- The board comes from the `.html` that exists in the folder. An entry in `boards` without a file is dropped, with no warning.
- An `.html` that is not in `boards` does not appear on the canvas when `boards` has any board.
- Claude's default is 80 px between boards in the same row and 120 px between rows.
- A `canvas.json` above 1 MB is ignored with no warning; with broken JSON, publishing fails with `canvas.json invalid: …`.

### 6.5 Full example

A folder with two desktop boards (1280 x 800) and one mobile (390 x 844), a group title, a link between boards, a CSS file and an image. The guide was verified by publishing exactly this folder.

Structure:

```text
orders/
  canvas.json
  list.html
  detail.html
  list-mobile.html
  style.css
  brand.svg
```

The first board starts at `x: 0`; the second at `1360` (1280 + 80); the third at `2720` (1360 + 1280 + 80). The title sits above, at `y: -160`.

```json canvas.json
{
  "title": "Orders",
  "boards": {
    "list.html": {"x": 0, "y": 0, "w": 1280, "h": 800, "title": "List · Desktop", "is_interactive": true},
    "detail.html": {"x": 1360, "y": 0, "w": 1280, "h": 800, "title": "Detail · Desktop", "is_interactive": true},
    "list-mobile.html": {"x": 2720, "y": 0, "w": 390, "h": 844, "title": "List · Mobile", "expand": "fill"}
  },
  "order": ["list.html", "detail.html", "list-mobile.html"],
  "notes": {
    "t1": {"x": 0, "y": -160, "text": "Orders: list and detail", "kind": "title1", "maxW": 3110}
  }
}
```

```html list.html
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Orders · List</title>
  <link rel="stylesheet" href="style.css">
</head>
<body>
  <header><img src="brand.svg" alt="" width="28" height="28"><h1>Orders</h1></header>
  <main>
    <p>3 orders waiting for review.</p>
    <ul>
      <li><a href="detail.html">Order 1042 · Maria Souza</a></li>
      <li>Order 1041 · Caio Lima</li>
      <li>Order 1039 · Ana Prado</li>
    </ul>
  </main>
</body>
</html>
```

```html detail.html
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Orders · Detail</title>
  <link rel="stylesheet" href="style.css">
</head>
<body>
  <header><img src="brand.svg" alt="" width="28" height="28"><h1>Order 1042</h1></header>
  <main>
    <p>Maria Souza · 2 items · waiting for review.</p>
    <p><a href="list.html">Back to the list</a></p>
  </main>
</body>
</html>
```

```html list-mobile.html
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Orders · Mobile list</title>
  <link rel="stylesheet" href="style.css">
</head>
<body class="mobile">
  <header><img src="brand.svg" alt="" width="28" height="28"><h1>Orders</h1></header>
  <main>
    <p>3 orders waiting for review.</p>
    <ul>
      <li>Order 1042 · Maria Souza</li>
      <li>Order 1041 · Caio Lima</li>
      <li>Order 1039 · Ana Prado</li>
    </ul>
  </main>
</body>
</html>
```

```css style.css
body { font: 16px/1.4 system-ui, sans-serif; margin: 0; background: #fffaf5; color: #1a1a1a; }
header { display: flex; align-items: center; gap: 12px; padding: 24px 48px; background: #ff5900; color: #fff; }
h1 { margin: 0; font-size: 24px; }
main { padding: 32px 48px; }
a { color: #c24300; }
.mobile header, .mobile main { padding: 16px; }
```

```svg brand.svg
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><circle cx="16" cy="16" r="16" fill="#fff"/><path d="M16 7c3 4.5 5 7.6 5 10.2a5 5 0 0 1-10 0C11 14.6 13 11.5 16 7z" fill="#ff5900"/></svg>
```

The session publishes with `artifact_publish` and `path` set to the folder (absolute path). The answer lists the boards:

```text
Published as v1. Link: http://jarbas.localhost/a/<id>
Title: Orders
Boards: List · Desktop (list.html, 1280x800); Detail · Desktop (detail.html, 1280x800); List · Mobile (list-mobile.html, 390x844)
```

`Ignored: <file> (<reason>)` and `Warning: …` lines only appear when there is something to say (sections 6.6 and 6.7).

### 6.6 What goes into the board and what stays out

The board runs with no network. So Jarbas inlines the folder's files into the HTML when it serves it:

| In the board HTML | What Jarbas does |
| --- | --- |
| `<link rel="stylesheet" href="x.css">` | Becomes `<style>` with the CSS, including `@import` of another `.css` in the folder (up to 3 levels). |
| `<script src="x.js">` | Becomes an inline script with the content. |
| `<img src>`, `poster`, `srcset`, `url(...)` in CSS | Become `data:` when the file is `.png`, `.jpg`, `.jpeg`, `.gif`, `.webp`, `.svg`, `.woff2`, `.woff`, `.ttf` or `.otf`. |
| `<a href="other.html">` | Stays as is: in Play, the click opens the other board (section 6.9). |

What stays out:

- Each inlined file must be up to 1.5 MB. Larger than that, the reference stays as is and the resource does not load.
- If the final HTML goes over 8 MB, Jarbas serves the HTML without inlining anything.
- A reference to a file that is not in the folder (or is outside it) stays as is.
- An image from another site does not load: the board only accepts `data:` and `blob:` in images.
- Scripts only from the CDNs `cdnjs.cloudflare.com`, `cdn.jsdelivr.net/npm/`, `unpkg.com`, `cdn.tailwindcss.com` and `code.jquery.com`; styles from `fonts.googleapis.com` and fonts from `fonts.gstatic.com`. No other network (`fetch` and `XMLHttpRequest` are blocked).

Only these types go into the folder: `.html`, `.htm`, `.css`, `.js`, `.json` and the media above. What is left goes into the publication report as `Ignored: <path> (<reason>)`:

| Reason | When |
| --- | --- |
| `symbolic link` | The file or the folder is a symbolic link. |
| `not a regular file` | It is not a regular file, or it has more than one hard link. |
| `file type the board does not use` | The extension is not in the list above. |
| `name with a character outside [A-Za-z0-9._-] or duplicate` | The name has a space, an accent or another character, or repeats another file (case-insensitive). Valid names are up to 100 characters and start with a letter, number or `_`. |
| `over 5 MB` | The file is over 5 MB. |

With no report, Jarbas skips silently: files and folders that start with `.`, `node_modules`, `__pycache__`, subfolders with an invalid name and subfolders deeper than 3 levels.

### 6.7 Limits and versions

| Limit | Value |
| --- | --- |
| Files per folder | 64 (above that, publishing fails) |
| Total folder size | 20 MB (above that, publishing fails) |
| Each file | 5 MB |
| Boards per canvas | 64; above 12, a `Warning:` about a heavy page on the phone comes back |
| Subfolders | up to 3 levels |
| Folder versions kept | the last 30. Version numbers do not change (v31 exists, v1 is gone); the menu shows the last 12 |
| Single `.html` versions | all are kept |
| Artifacts space | above 500 MB, a `Warning:` comes back with the size and the `~/.jarbas/artifacts` folder |

Where the folder can be: inside your home folder or the sessions' scratch folder (`/private/tmp/claude-<uid>`), never in a hidden folder (a name that starts with `.`) or in `~/Library`. Outside that, publishing fails with `I only publish a folder inside your home folder or the sessions' scratch folder (not hidden, not ~/Library).`

Other publishing warnings:

- `<file>: <meta viewport> with a fixed width; the board already has its own width (N px).`
- A folder with no `.html`: `The folder has no .html to become a board.`
- A `.dc.html` file: publishing fails with `<file> is in the Claude editor format (.dc.html), which Jarbas does not run. Publish each board as a regular .html.`

After publishing, do not touch the folder unless you want a new version: Jarbas creates the next version on its own when the content changes.

### 6.8 View, comment and send to the session

The artifact screen is always dark. The canvas shows the boards side by side, with each one's title on top. On the Mac, it opens with everything framed; on a narrow screen (up to 820 px, like the iPhone), it opens on the first board, fit to width.

- You see at most 6 live boards at the same time (3 on the phone, screen up to 820 px); the others become a label with the title.
- The view (position and zoom) is remembered per artifact and per screen width.
- The **More options** menu (three dots) shows the last update, **Copy link**, **Export**, the **Versions** and, for the owner, **Also publish to Claude** (asks the session to republish to Claude Artifacts).
- A board with a script error shows a `Script error: …` banner and, for the owner, **Ask Claude to fix**.

**Comment.** Open the **Comments** menu and choose **Comment** (or press `C`, or use the tool in the bottom bar, which only appears on the owner's Mac). Click an item or any point of a board: a bubble opens there.

- The comment starts with `@Claude` tagged and can have up to 1000 characters. `⌘↵` (or `Ctrl+Enter`) sends.
- With `@Claude` tagged, the comment goes to the session that made the mockup. Without `@Claude`, it stays as a comment only, for whoever opens the link. The `+ @Claude` button and the `@Claude ×` in the bubble toggle it.
- Each comment keeps the version it was made on. If the item disappears in a new version, the number becomes `?` and the comment is "loose".
- The owner resolves, reopens and deletes any comment; the author only deletes their own.

**Send to the session.** The first two are in the **Chat** menu (top); the third is in the board's error banner. There are also **Send N to the session**, in the comments panel, and **Also publish to Claude**, in **More options**. All of them show the exact text before typing in the session:

| Button | What it sends |
| --- | --- |
| **Send N comment(s) with @Claude** | The comments with `@Claude` that have not been sent yet, with the version, the board and the item, plus the request to fix and publish the same folder again (it becomes the next version). |
| **Continue** (field "What should the session change?") | Your text about the artifact. |
| **Ask Claude to fix** | The board's script error. |

After checking, **Send** types in the session (up to 2000 characters per send; whatever does not fit goes in the next one). If the session that made the artifact is not open, the panel offers **Copy comments**. Comments marked `via link` (from whoever opened the public link) never go to the session.

Anyone on your tailnet who opens the link sees and comments, but does not see the sessions or the rest of Jarbas.

### 6.9 Play, full screen and export

- **Play** (menu in the second bar, `⌘↵`) opens the first animated board, or the first board, in play. The menu separates **Static boards** and **Animated**. On boards with `is_interactive`, the label gets **Play/Pause** and **Restart** (which remounts the board from scratch).
- In play, and in a board opened full screen, the board receives clicks. Outside that, the canvas only drags and zooms. A click on `<a href="other.html">` opens the other board, already in play (only for `.html` files in the same folder). With **Comment** mode on, the link does not navigate.
- **Open full screen** (or double-click the board title) opens the board alone, inside the page itself, without the browser's full screen. **Fill** takes up the area and scrolls inside; **Fit** shrinks to fit. **Back to canvas** (or `Esc`) closes; `←` and `→` go to the previous or next board. In the open board, the **Full screen** button in the second bar uses the browser's full screen.
- The URL keeps the open board: `#artboard-<file>` or `#play-<file>`; `#page-<id>` opens a page. For a single `.html`, the board is `#artboard-index.html-desktop` or `...-mobile`.
- **Export** (the **More options** menu or the download icon on the board label) downloads the board as **PNG** (**1x** or **2x**) or **HTML**. The file is named `<artifact title>-<board title>.png`, without accents, with `-` in place of anything that is not a letter, number, `.`, `_` or `-` (up to 80 characters).
- The PNG comes from a headless Chrome. Jarbas makes one at a time, and a board with an area above 16,777,216 px (width x height x scale x scale, the same as 4096 x 4096) does not become a PNG (section 9).

### 6.10 Share

Every artifact starts private: it opens for you and for whoever is on your tailnet. The **Share** button (only the owner sees it) has two options:

- **Private**: you and whoever is on your Tailscale.
- **Anyone with the link**: the artifact starts to exist on a separate server, at `127.0.0.1:4791` (the `JARBAS_PUBLIC_PORT` variable), which only knows the shared artifacts. Going back to private takes the link down immediately.

Whoever opens the link sees the versions and comments with a name (the names `dono`, `você`, `voce`, `claude` and `jarbas` are reserved). They cannot resolve or delete comments, and the comment never goes to the session. Limits per artifact: 20 comments or replies every 10 minutes and 300 in total; each request accepts up to 8 KB. The page shows `The content is user-generated and unverified.`

For the link to leave your machine, publish port 4791, and only that one, through a proxy that preserves the `Host` header (without it, every comment is refused). Through Tailscale:

```bash
tailscale funnel --bg --https=8443 http://127.0.0.1:4791
```

Jarbas builds the link as `https://<your-mac>.<tailnet>.ts.net:8443/a/<id>` (port 8443 is the default of `JARBAS_FUNNEL_PORT`). With another server, set `JARBAS_PUBLIC_URL=https://your-address` so the button shows the right link. With neither, the link field stays empty.

### 6.11 Keyboard shortcuts

The shortcuts work on the artifact screen, outside text fields.

| Shortcut | What it does |
| --- | --- |
| `Esc` | Closes, in this order: menu, bubble being edited, open bubble, board in full screen, Comment mode; finally, clears the selection. |
| `C` | Turns **Comment** mode on and off. |
| `V` | **Select** tool. |
| `H` | **Hand** tool. |
| `Space` (held) | Temporary hand: drags the canvas. |
| `⌘` or `Ctrl` + `+` / `=` | Zooms in (x1.25). |
| `⌘` or `Ctrl` + `-` | Zooms out (x0.8). |
| `⌘` or `Ctrl` + `0` | Zoom to 100%. |
| `⇧1` | Frames all boards. |
| `⇧2` | Frames the selected board. |
| `⌘` or `Ctrl` + `Enter` | Plays the first animated board (or the first board). |
| `←` / `→` | In a board open full screen, goes to the previous or next one. |
| `⌘` or `Ctrl` + `Enter` in a comment field | Sends the comment or reply. |

The zoom shortcuts and `⇧1` and `⇧2` do not act with a board open full screen; `←` and `→` only act there.

Mouse and trackpad: the wheel scrolls the canvas (with `⇧`, horizontally); `⌘` or `Ctrl` with the wheel, or the pinch, zooms at the cursor. Zoom goes from 1% to 800%. On the phone, drag with one finger and use the pinch.

## 7. Security

The HTML of a board comes from a session, so Jarbas does not trust it.

- **Isolated origin.** The board runs in an `iframe` with `sandbox="allow-scripts allow-forms"`, without `allow-same-origin`, and the server also sends `Content-Security-Policy: sandbox …`. The board sits in a separate origin: it cannot reach Jarbas or the browser's data.
- **No network.** The board policy is `default-src 'none'`, `connect-src 'none'`, `form-action 'none'` and `frame-src 'none'`. It only loads scripts from the CDNs, styles and fonts from Google (list in section 6.6) and `data:` or `blob:` images, media and fonts.
- **Minimal bridge.** What the board exchanges with the page is `postMessage` messages, accepted only from Jarbas's own `iframe`s and only with numbers and short texts (comments, script error, link between boards).
- **Separate public server.** It only knows artifacts marked **Anyone with the link**, reread from disk on every request. It does not serve sessions, `/api/state`, or the folder or session the mockup came from. The rest is 404.
- **Who can do what.** The main server only answers the Mac itself and whoever arrives through Tailscale with an identity. Anyone on the tailnet who is not the owner can only see and comment on artifacts; the artifact list and everything else is owner-only. Every write requires the app's origin and headers.
- **PNG with no local file or network.** The exported PNG follows the same policy as the board: the headless Chrome receives the HTML with the policy embedded and resolves only the allowed hosts; `file://` and the local network stay out. One Chrome at a time: with it busy, the request gets a 503 instead of joining a queue (the public link also generates PNG).
- **Refused folder.** A hidden folder and `~/Library` (also written `~/library`, because APFS ignores case) are refused; a symbolic link and a file with more than one hard link do not get in.
- **The card thumbnail is another path.** The preview that shows on the session card comes from the file on disk, through the headless Chrome, and does not go through the board policy.

## 8. Where data lives and useful commands

Everything is in `~/.jarbas/` (change it with `JARBAS_HOME`). The main ones:

| File or folder | What it stores |
| --- | --- |
| `escopo.json` | The level of each session, the new-session level, the ignored folders, the `continua` switch and the **Jarbas on** switch. |
| `ajustes.json` | The settings that differ from the default. |
| `regras.json` | The rules (When, Do, where it applies, Shadow). |
| `sugestoes.json` and `aprendizado/` | The **Learn from you** suggestions and the stops read. |
| `decisions.jsonl` | What Jarbas decided or would have decided. |
| `recusas.jsonl` | Why it left a pending item with you. |
| `deperto.json` | The sessions under Watch closely. |
| `cache.json` | The Haiku reads. |
| `push.json`, `vapid.json` | The devices that receive notifications and the notification keys. |
| `browser-token` | The token between the server, the browser MCP and the extension. |
| `.env` | Auto login (section 3.9). |
| `artifacts/<id>/` | One artifact: `meta.json`, `comments.json` and the content. Folder: `blobs/<sha><ext>`, with no repeats of what did not change. Single `.html`: `v<N>.html`. |
| `extension/` | The extension copied by `jarbas extensao`. |
| `server.log`, `server.pid`, `server.lock` | The log, the process `jarbas up` started and the one-server lock. |
| `servidores.json`, `pedidos/`, `abas-donas.json` | The server → session link, the fix requests with their screenshots and the owner of each tab in the "Jarbas" group. |

Environment variables the guide mentioned:

| Variable | Effect |
| --- | --- |
| `PORT` | Server port (default 4790). |
| `JARBAS_PORT` | Port that `jarbas` and the MCP look for (default 4790). |
| `JARBAS_URL` | Fixed Jarbas address for the MCP, instead of `jarbas.localhost` and `127.0.0.1:<port>`. |
| `JARBAS_HOME` | Data folder (default `~/.jarbas`). |
| `JARBAS_OWNER` | Tailscale login that can answer through the tailnet. |
| `JARBAS_PUBLIC_PORT` | Port of the public link server (default 4791). |
| `JARBAS_PUBLIC_URL` | Public link address, when you publish the port yourself. |
| `JARBAS_FUNNEL_PORT` | HTTPS port of the Funnel used to build the link (default 8443). |
| `JARBAS_SERVERS` | `portas` discovers servers by open ports, even with `srv`. |

Useful commands:

```bash
jarbas status                    # running? where?
jarbas logs -n 100               # the last 100 lines of the log
python3 -m jarbasd state         # the state the app shows, as JSON
python3 -m jarbasd sombra        # what it would have done in sessions on Notify
python3 -m pytest -q tests       # the tests
```

Both `python3 -m jarbasd` commands run in the repository folder.

## 9. Common problems

| What you see | Cause and fix |
| --- | --- |
| `Jarbas is not running. Start it with: jarbas up (or srv up in the Jarbas folder).` (in an MCP) | The server is not answering. Run `jarbas up`. If it fails, `jarbas logs`. |
| `jarbas: o servidor não subiu; veja ~/.jarbas/server.log` or `o servidor não respondeu em 20 s` | The server went down on startup. Read the log. A missing `cryptography` is one cause: `pip3 install cryptography`. |
| `jarbas: falta o Node (npm) para compilar o app na primeira subida.` | Install Node. The app is built once per version. |
| `jarbasd: outro servidor do Jarbas já está no ar nesta máquina` | There is one server per machine. Use the one already running (`jarbas status`). |
| `OFF: Artifacts in Jarbas is turned off in Settings. Publish to Claude Artifacts.` | Turn it on in **Settings → Artifacts**. The session publishes to Claude Artifacts until then. |
| `The Jarbas extension is not connected in Chrome.` | Load the extension (section 2.2) and keep Chrome open. |
| Export PNG answers `I could not generate the image right now (Chrome is busy or did not respond). Try again.` (HTTP 503) | Three causes: Chrome is busy with another PNG (Jarbas makes one at a time); Chrome is not at `/Applications/Google Chrome.app`; the board area is over 16,777,216 px (width x height x scale x scale; 1280 x 800 at 2x fits). |
| Publishing fails with `I only publish a folder inside your home folder or the sessions' scratch folder…` | Move the folder to your home folder (outside hidden folders and `~/Library`) or to the session scratch folder. |
| `canvas.json invalid: …` | The JSON is broken. Validate it and publish again. |
| `The folder has more than 64 files.` or `The folder is over 20 MB.` | Shrink the folder. Large media can stay out of the board. |
| An image or font does not show in the board | The file is over 1.5 MB, is not in the folder, or is a URL from another site (`img-src data: blob:`). Put the file in the folder. |
| A board listed in `canvas.json` does not show | The file does not exist in the folder, or the name has a character outside `[A-Za-z0-9._-]` (see `Ignored:`). |
| `canvas.json` seems to be ignored | It is over 1 MB, or it is not at the root of the folder. |
| Card with `Answer in the terminal.` | The session is waiting for something in the terminal (a permission, for example). Answer there. |
| `Refused: only the machine owner sees this.` or `only the machine owner answers` | You opened through the tailnet with another login. Use the owner login or pin `JARBAS_OWNER`. |
| `This link does not exist or is no longer public` | The artifact went back to **Private** or was deleted. |
| Every comment through the public link is refused | The proxy does not preserve the `Host` header. See section 6.10. |
| Notifications: `Blocked in this browser` or `On the iPhone, open from the Home Screen to receive notifications.` | Allow it in the site settings or open the app from the Home Screen. |
| `Weekly quota at N%: Jarbas held what it does on its own.` | The quota went over the limit (default 80%). Raise the limit in **Settings** or wait. The banner on screen always shows from 80%, even with another limit. |
| The notification `I went down at HH:MM and came back at HH:MM` | Jarbas was down for more than 90 s without being turned off. See `jarbas logs`; to bring it up on its own, section 3.10. |
