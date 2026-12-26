# Reference of UMB

Where everything is, and how UMB behaves exactly. To do something: [Use](use.md). When something is wrong:
[Troubleshoot](troubleshoot.md).

It is about **the application**, except the sections marked "the bridge".

## Settings

No page of UMB sets anything yet.

| What | Where |
|---|---|
| Where the service listens, the address of the pages, the database's path | `/etc/voice-umb/config.toml`: [below](#configuration-file) |
| The administrators, the connection to CUCM, the time zone | Voice Apps Administration, for every application of the server. UMB uses only the time zone, for the times on its pages |
| Unity Connection, Stalwart, the users to synchronize | The bridge's file, `.env`: [below](#the-bridges-settings) |

`sudo -u voice-umb voice-umb settings` lists the settings of the file, and says where the others are.

## Configuration file

`/etc/voice-umb/config.toml` holds only what UMB needs before its database and its pages exist. The installer writes it
once, from `config.example.toml`, and never changes it afterwards. No password is in it. After a change by hand:
`systemctl restart voice-umb`.

| Setting | As installed | What it is |
|---|---|---|
| `database.path` | `/var/lib/voice-umb/voice-umb.db` | the database, an absolute path. The service may write in `/var/lib/voice-umb` only |
| `web.listen_socket` | `/run/voice-umb/http.sock` | the Unix socket where Apache reaches the service |
| `web.listen_host` | `127.0.0.1` | the TCP address, used only when `web.listen_socket` is empty |
| `web.listen_port` | `8086` | the TCP port, in the same case |
| `web.trusted_proxies` | `127.0.0.1`, `::1` | over TCP only: the addresses Apache connects from. The pages refuse any other address |
| `web.admin_base_url` | `https://svc.example.net/umb` | the address of the pages, with the name of your server. The origin of every form is checked against it. Empty: no pages |

- An unknown or misspelled setting is an error, never ignored: the service does not start, and `voice-umb check` says
  why.
- The settings that are Voice Apps' now (a `[cucm]` section, `web.timezone`, `web.admin_groups`, `web.admin_users`,
  `web.admin_refresh_seconds`, `web.login_domain`) are ignored: `voice-umb check` and `voice-umb settings` name them.
- **Another name for the server**: only when Voice Apps was installed again under this name (`voice-apps-update --host`
  prints it). Change it in `web.admin_base_url`, then install UMB again, with the same link: its Apache files are
  written for this name. Only the name may change: Apache serves the pages at `/umb/`.
- **Another folder for the database**: it must belong to the user `voice-umb`. The service may only write in
  `/var/lib/voice-umb`: allow the other folder with `systemctl edit voice-umb`, and the lines `[Service]` and
  `ReadWritePaths=/the/folder`.
- **Leave `web.listen_socket` as it is**: UMB's two Apache files name this socket, and each upgrade writes these files
  again.
- `VOICE_UMB_CONFIG` in the environment, or `-c FILE`, names another file for a command.

## What a mailbox shows (the bridge)

**The email.** Its sender is the caller's name and number, with the voicemail address. Its subject is the one of the
voice message, or "Voice message from ...". It has the duration, the recording as a WAV file, the transcript if Unity
Connection had one when the message was imported, and high importance if the message is urgent. When the caller is a
colleague, a reply with a WAV file goes back to them as a voice message. Two marks let the bridge find it again: the
keyword `$voicemail` and the header `X-CUC-Message-Id`.

**The delays.** The bridge looks for changes in each mailbox every 10 seconds. It lists each user's messages in Unity
Connection every minute, and at once when CUNI announces a change. It reads the list of users every 10 minutes.

**Read and unread** follow both ways: the side that changed since the last pass is copied to the other.

**Deleted** is always a soft delete: Trash in Stalwart, Deleted Items in Unity Connection. The bridge deletes nothing
for good. It acts on a message that disappeared only after a second look agrees. An email deleted for good in the
mailbox puts the message in Deleted Items too.

**Restored.** An email moved from Trash to any other folder brings the message back in Unity Connection. The email's
read state wins: an unread email lights the lamp again. If Unity Connection has already purged the message, only the
email stays. The call that restores is not in Cisco's guide: an upgrade of Unity Connection could change it.

**Without a recording.** A secure message never leaves Unity Connection. A message that is not plainly marked "Normal"
counts as private and stays there too, unless `DECOY_PRIVATE` is `false`. The email says so.

**Left out.** Dispatch messages are not imported: they belong to whoever accepts them.

**Outlook.** Classic Outlook does not move an email: it writes a new one, without the keyword, and removes the old
one. The bridge finds the new one by its sender and its header, follows it, and puts the keyword back. This needs
Stalwart's search. Without it, a move in Outlook counts as a delete.

**The database can be lost.** The bridge makes it again from the emails, without duplicates and without losing a
voicemail. For what happened meanwhile, "read" wins, and a delete in the mailbox wins. An email deleted for good
meanwhile comes back.

**Email to voicemail.** Only a user logged in to Stalwart can send one, and only as the Unity Connection user with the
same address. The WAV file may be PCM or G.711, 30 MB and 10 minutes at most. All the extensions are checked before
the first one receives the message.

## The bridge's settings

In `.env`, in the bridge's folder. After a change: `sudo docker compose up -d`. With a wrong value the bridge does not
start, and its log says `configuration error: ...`.

| Setting | Default | Meaning |
|---|---|---|
| `BRIDGE_UID`, `BRIDGE_GID` | `1000` | The owner of the folder: `id -u` and `id -g` |
| `LISTEN_ADDRESS` | none; `0.0.0.0` in the example | The server's address that Docker publishes, on port 8787 |
| `CUC_URL`, `CUC_USER` | required | Unity Connection's address, and the bridge's account there |
| `STALWART_URL` | required | Stalwart's address |
| `VOICEMAIL_ADDRESS` | required | The sender of the emails, and the address of email to voicemail |
| `SYNC_USERS` | empty | The aliases to synchronize, separated by commas. Empty: everybody who has a Stalwart account |
| `USER_MAP` | empty | The users whose address differs: `alias=user@example.com`, separated by commas |
| `DEFAULT_DOMAIN` | the one of `VOICEMAIL_ADDRESS` | The domain for a user without an address in Unity Connection: `alias@domain` |
| `LANGUAGE` | `fr` | The language of the emails, `fr` or `en`, the same for everybody |
| `AUDIO_FORMAT` | `pcm16` | `pcm16` plays everywhere. `original` keeps the G.711 file, half the size |
| `DECOY_PRIVATE` | `true` | `false`: the private messages are sent with their recording |
| `POLL_SECONDS` | `10` | Seconds between two looks at the mailboxes |
| `CUC_POLL_SECONDS` | `60` | Seconds between two listings of Unity Connection |
| `USER_REFRESH_SECONDS` | `600` | Seconds between two readings of the list of users |
| `MISSING_PASSES` | `2` | How many looks must agree before a delete is done |
| `CUNI_CALLBACK_URL` | empty | The address Unity Connection calls. Empty: no instant notifications |
| `CUNI_RENEW_HOURS`, `CUNI_LIFETIME_HOURS` | `24`, `168` | How often the CUNI subscription is renewed, and how long it lasts |
| `CUC_CA_FILE`, `STALWART_CA_FILE` | empty | The certificate of a private authority, for example `/secrets/ca.pem` |
| `CUC_VERIFY_TLS`, `STALWART_VERIFY_TLS` | `true` | `false` stops the check of the certificate. Prefer the settings above |
| `LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING` or `ERROR` |

The passwords and keys are in `secrets`, one file each: `cuc_password`, `stalwart_api_key`, `hook_token`, `cuni_secret`.
`compose.yml` names them.

## Files and folders

The application's, on its server:

| Path | What it is |
|---|---|
| `/opt/voice-umb/src` | the code, owned by root |
| `/opt/voice-umb/venv` | its Python environment |
| `/usr/local/bin/voice-umb` | the command, a link into this environment |
| `/etc/voice-umb/config.toml` | the [configuration file](#configuration-file): root writes it, the group `voice-umb` reads it (mode 640) |
| `/var/lib/voice-umb/` | the folder of the database, for the user `voice-umb` only (mode 700) |
| `/var/lib/voice-umb/voice-umb.db`, `-wal`, `-shm` | the database: today only the last settings that Voice Apps gave (mode 600) |
| `/run/voice-umb/http.sock` | the socket where Apache reaches the service |
| `/run/voice-apps.d/voice-umb/apps.sock` | the socket where UMB asks Voice Apps who is logged in |
| `/etc/systemd/system/voice-umb.service` | the service. `voice-umb.service.old`: the one it replaced |
| `/etc/voice-apps.d/voice-umb.toml` | the product file: Voice Apps reads it for the login and the **Navigation** menu |
| `/etc/apache2/svc.d/voice-umb.conf` | Apache, port 80: sends `/umb/` to HTTPS, except the addresses that servers call |
| `/etc/apache2/svc-ssl.d/voice-umb-ssl.conf` | Apache, port 443: the pages |
| `/var/backups/voice-apps/voice-umb/` | Voice Apps' copy of the previous version and of its database |

`svc` is the first part of the server's name: `voice-apps-update --site` prints it. A file of Apache or a product file
that the installer replaced is kept next to it, as `.bak`.

**To copy the database yourself**, as root: `systemctl stop voice-umb`,
`cp -a /var/lib/voice-umb /root/voice-umb.saved`, then `systemctl start voice-umb`. Keep the copy as private as the
original.

The bridge's, on its own server, in `/opt/compose/cuc-bridge`: `.env`, `compose.yml`, `secrets`, and `data` with the
database `bridge.sqlite3`.

## Network

The application:

| From | To | Port | For |
|---|---|---|---|
| the administrators' browsers | this server | TCP 443 | the pages (TCP 80 only sends to 443) |
| this server | GitHub and PyPI | TCP 443 | the installation and the upgrades only |

The service itself connects to Voice Apps only, on the same server, for the login and the time zone: not to CUCM, not to
Unity Connection, not to Stalwart. On port 80, Apache also passes `/umb/hook/` and `/umb/cuni` to UMB, for Stalwart's
MTA hook and Unity Connection's notifications. The application does not have them yet, and answers 404 there. The hook
and the notifications that work today are the bridge's.

The bridge:

| From | To | Port | For |
|---|---|---|---|
| the bridge | Unity Connection | the one of `CUC_URL` (TCP 443) | the users, the messages, the CUNI subscription |
| the bridge | Stalwart | the one of `STALWART_URL` (TCP 443) | the mailboxes (JMAP) |
| Unity Connection | the bridge | TCP 8787 | instant notifications, `/cuni/<secret>` (optional) |
| Stalwart | the bridge | TCP 8787 | email to voicemail, `/hook` (optional) |
| you | the bridge | TCP 8787 | its state, `/health` |

## The service and Apache

- **The service** is `voice-umb.service`, run by the system user `voice-umb`. systemd starts it at boot, and again 5
  seconds after a failure. It starts without Voice Apps, with the last settings it was given. It may use 256 MB of
  memory at most. Your own changes go in a drop-in (`systemctl edit voice-umb`): an upgrade replaces the service's file.
- **`/health`** answers on the socket only; Apache does not publish it. `"ready": true`, with status 200, means that the
  login answers. Otherwise the status is 503, and `"login (voice-apps)"` says "does not answer" or "not asked yet".
- **Port 80** sends `/umb/` to HTTPS, except `/umb/hook/` and `/umb/cuni`: Stalwart and Unity Connection follow no
  redirect. To check it:

  ```bash
  curl -s -o /dev/null -w '%{http_code} %{redirect_url}\n' -H 'Host: svc.example.net' http://127.0.0.1/umb/
                                    # 301 https://svc.example.net/umb/
  ```

- **Your own Apache lines** go in a file of your own in the same folder, for example `/etc/apache2/svc.d/zz-local.conf`.
  Apache reads these files in alphabetical order. This name puts yours after `voice-umb.conf`: your `<Location>` lines
  then win. An upgrade replaces a UMB file that was changed, and keeps the changed one as `.bak`.
- **CUCM's images** (logo, buttons, icons) come from Voice Apps' folder, `/var/www/voice-apps/cucm/`. Apache serves them
  at `/umb/static/cucm/`. The pages work without them.

## Passwords and security

- **The login** is Voice Apps'. UMB asks it at each page who is logged in, on a socket that only the user `voice-umb`
  can open. It never sees a password.
- **The database** is readable by the user `voice-umb` only (mode 600, its `-wal` and `-shm` files too). It holds no
  password today: among the settings that Voice Apps gives to UMB, there is none. Keep its copies as private.
- **The service's socket** can be opened by the group `voice-umb` only, which Apache's user, `www-data`, joins. So no
  other web application of this server should run as `www-data`.
- **The pages** are refused when they did not come over HTTPS: Apache adds a header that UMB checks, and removes the one
  a browser would send. The other applications of the server have the same address: each has its own header, and a form
  of one is worth nothing in another.
- **The bridge** keeps its password and its keys in files that only their owner can read. The hook needs a token, and
  the CUNI address has a secret in its path. Its key on Stalwart can open every mailbox: keep the folder `secrets`
  private.

## What the installer does

Voice Apps runs `deploy/install.sh`, as root. In this order:

1. It stops before any change if the server does not run Debian 13, or if Voice Apps is missing or older than level 8
   (`voice-apps-update --require 8`).
2. It creates the system user `voice-umb`.
3. It copies the code to `/opt/voice-umb/src`. It installs Voice Apps' library and UMB in `/opt/voice-umb/venv`: their
   Python libraries come from PyPI. It links `/usr/local/bin/voice-umb`.
4. It creates `/var/lib/voice-umb`, the folder of the database.
5. It writes `/etc/voice-umb/config.toml` for the server's name, which Voice Apps gives (`voice-apps-update --host`). A
   file already there is kept, and its name too.
6. It installs `voice-umb.service`, enables it and restarts it. The file it replaces is kept as `voice-umb.service.old`.
7. It adds `www-data` to the group `voice-umb`, and writes the two Apache files. It restarts Apache only when these
   files or the group changed, after `apache2ctl configtest`. If Apache refuses the files, they are taken back.
8. It writes the product file, `/etc/voice-apps.d/voice-umb.toml`, and runs `voice-apps-update`: the login then knows
   UMB, and **Navigation** lists it.
9. It checks that the login answers (`voice-umb check`).

An Apache file or a product file that differs from UMB's is replaced, and kept as `.bak`: the login needs the ones of
this version.

It asks nothing. The Debian packages, Apache's modules, the two sites, their certificate and CUCM's images are
Voice Apps': this installer never changes them, nor the files of the other applications. It does not touch the bridge.
