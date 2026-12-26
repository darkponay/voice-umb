# Work on Cisco UMB

Two programs share this repository: **the application** (the pages, `src/ciscoumb/`), and **the bridge**, which
synchronizes the voice messages (`src/ciscoumb/bridge/`, in Docker). The bridge uses nothing of the application but its
version number, and only Python's standard library.

To create an application of your own: [Create an application](https://github.com/darkponay/cisco-apps/blob/main/docs/developers/README.md).

## Run the tests

From the repository's folder, with a clone of Cisco Apps next to it:

```bash
python3 -m venv .venv
.venv/bin/pip install -e ../cisco-apps/client   # Cisco Apps' library, from its clone
.venv/bin/pip install -e '.[test]'
.venv/bin/pytest
```

On Windows, the same with `.venv\Scripts\` in place of `.venv/bin/`.

- Python 3.11 or later. No test needs a network or a real server.
- The tests of the installer run its steps in bash, without changing the computer. Without bash (Git Bash on Windows),
  they are skipped.
- The tests of the application are in `tests/`, those of the bridge in `tests/bridge/`.
- `tests/bridge/test_live_stalwart.py` runs only when `LIVE_STALWART_URL` is set. **It deletes emails**: run it against
  a Stalwart made for the test, never against a real server. The first lines of the file name the variables it needs.
- On a server where Cisco UMB is installed: copy the repository to a temporary folder, and run one suite at a time
  there, as `nobody`. Never in `/opt`.
- `tests/test_docs_layout.py` checks the sections and the links of these documents. It is the same file in every
  application.
- `tests/test_docs.py` checks that what these documents say of the settings, the commands and the messages is what the
  code does.

## The code

The pages follow
[Cisco Apps' rules for pages](https://github.com/darkponay/cisco-apps/blob/main/docs/developers/pages.md), and the
installation [its contract](https://github.com/darkponay/cisco-apps/blob/main/docs/developers/contract.md). The login,
the header, the logout and the end of a session are Cisco Apps' library, `ciscoapps_client`.

The settings pages and the installer are nearly the same code in Cisco PDM, Cisco UMB, Cisco PRC, Cisco CLM and Cisco
STM: a correction made in one belongs in the others too.

The application:

| File in `src/ciscoumb/` | What it does |
|---|---|
| `cli.py` | the commands `cisco-umb settings`, `check` and `serve` |
| `config.py`, `net.py` | reads and checks `config.toml`, and the IP addresses in it |
| `server.py` | the service: `/health`, and Cisco Apps' settings when they change |
| `store.py` | the database. It has tables for settings and passwords, which no page fills yet |
| `web/views.py`, `web/templates/` | the pages |
| `web/onlinehelp.py`, `web/templates/help/` | the About page and the online help, one template per topic |
| `web/theme.py` | the list of CUCM's images that the pages use |

`deploy/` has the installer, the systemd service, the two Apache files and the product file.

The bridge:

| File in `src/ciscoumb/bridge/` | What it does |
|---|---|
| `sync.py` | compares both sides with their last common state, and does what changed. Begin here |
| `cuc.py`, `cuni.py` | Unity Connection: users (CUPI), messages (CUMI), notifications (CUNI) |
| `jmap.py` | Stalwart: mailboxes and accounts |
| `httpc.py` | the HTTP requests of both |
| `mime.py`, `audio.py` | the email of a voice message, the conversion of its recording |
| `hook.py`, `web.py` | email to voicemail; the HTTP addresses `/health`, `/hook` and `/cuni/` |
| `store.py` | its database: which email stands for which message |
| `config.py`, `cli.py`, `check.py` | the settings, the start, the check of one user |

`tools/stalwart_setup.py` prepares Stalwart for it: the API key and the MTA hook. `Dockerfile`, `compose.yml` and
`.env.example` are the bridge's too.

Why the bridge is made like this, and what was not chosen: [research and choices](bridge/research.md).

## Install by hand

To try a version that is not published, on a server with Cisco Apps, as root, from a copy of the repository:

- `cisco-apps-install --folder /root/cisco-umb`: the same as from a link, with the copy of the previous version and the
  way back.
- `bash deploy/install.sh`: the installer alone, without them.

| Option of `deploy/install.sh` | What it does |
|---|---|
| `--dry-run` | says what each step would do, and changes nothing. Any user may run it |
| `--host NAME` | another name for the server than Cisco Apps', at the first installation only |
| `--repo URL` | where to take the code when the script runs alone, outside a copy of the repository |

In a terminal, it asks before it replaces an Apache file or a product file that differs. Cisco Apps runs it without one:
it then takes the default answers.

## Not tested

The application:

- **The installation on a real server.** `deploy/install.sh` ran on one with `--dry-run` only, and in version 0.1. The
  tests run its steps one by one, with stand-ins for the commands that change the system.
- **Apache and Cisco Apps together.** The tests play both: no test goes through a real Apache or a real login.

The bridge ran on real servers, for one user. What was not tested, ordered by risk, with the way to check each point:
[what was and was not tested](bridge/not-tested.md).
