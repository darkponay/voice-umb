# Troubleshoot Cisco UMB

Which part is in trouble?

- **The application**: its pages, `https://svc.example.net/umb/`, its installation, its service. Begin with
  [First checks](#first-checks).
- **The bridge**: the voice messages, the lamp, email to voicemail. Go to
  [The voice messages](#the-voice-messages-the-bridge). The application has no part in them.

Search this page for the words you see. "..." stands for a name, a number or a reason.

## First checks

On the server, as root. The first line that fails says where to look.

```bash
systemctl status cisco-umb --no-pager        # does the service run?
sudo -u cisco-umb cisco-umb check            # what it needs, one line each
curl --unix-socket /run/cisco-umb/http.sock http://localhost/health   # its state: "ready": true when all is well
journalctl -u cisco-umb -n 50 --no-pager     # its log, the last lines
systemctl status cisco-apps --no-pager       # the login page of every application
```

- When all is well, `check` says "cisco-apps answers" in its line "Login", and "OK" in its line "Database".
- When all is well, `/health` answers `{"ready":true,"login (cisco-apps)":"answers"}`.

Without the command line: **System > Installed Applications**, on Cisco Apps Administration, says whether Cisco UMB
runs.

## The pages do not open

A refused page has a heading, for example "This page is not available now." Search for the sentence under it, or for
the heading when there is no sentence.

| What you see | Why | What to do |
|---|---|---|
| The browser finds nothing at `https://svc.example.net/` | Apache or the server is stopped | `apache2ctl configtest`, then `systemctl restart apache2` |
| "The common login of this server does not answer", or `cisco-apps does not answer on ...` from `cisco-umb check` | Cisco Apps' service is stopped: nobody can open the pages. The bridge goes on: it does not need Cisco Apps | `systemctl restart cisco-apps`; its log: `journalctl -u cisco-apps` |
| Apache's "Service Unavailable" at `/umb/` | Cisco UMB's service is stopped. The bridge goes on | `systemctl restart cisco-umb`, then the first checks above |
| The login page comes back again and again | Cisco UMB's Apache file is not the one of its installer | [Install it again](setup.md#install), with the same link |
| "cisco-umb is not among the applications of this server now" | Cisco UMB was installed or upgraded a moment ago, or its product file, `/etc/cisco-apps.d/cisco-umb.toml`, is missing or wrong | Wait a minute. If it stays, install it again, with the same link |
| "HTTPS only." | The request did not come through Cisco UMB's Apache file for HTTPS, or that file was changed. Or Cisco UMB listens on a TCP address, and Apache's address is not in [`web.trusted_proxies`](reference.md#configuration-file) | Open `https://svc.example.net/umb/`. If it stays, install it again, with the same link |
| "Form refused (wrong origin)." | The address in the browser is not the one of `web.admin_base_url`: another name, or the IP address | Open the pages with the server's exact name: `cisco-apps-update --host` prints it |
| "Form refused (expired page)." when you log out | The page was opened before your last login | "click here", on this page, opens the About page: log out there |
| "The rights cannot be checked: the list of administrators could not be read from CUCM for 15 minutes" | CUCM does not answer Cisco Apps. Your session is still there | [Cisco Apps' table on CUCM](https://github.com/darkponay/cisco-apps/blob/main/docs/troubleshoot.md#cucm) |
| "The requested page does not exist." | The address is not one of Cisco UMB's: an old bookmark, for example | "click here", on this page, opens the About page |
| "An error has occurred" | Cisco UMB made a mistake: its log says which one | `journalctl -u cisco-umb -n 50 --no-pager`. Load the page again; if it stays, `systemctl restart cisco-umb` |
| "Not Found" at `/umb/` | `web.admin_base_url` is empty in `/etc/cisco-umb/config.toml`: there are no pages then | [Set it](reference.md#configuration-file), then `systemctl restart cisco-umb` |
| Your password is refused, nobody can log in | The login page is Cisco Apps' | [Its own table](https://github.com/darkponay/cisco-apps/blob/main/docs/troubleshoot.md#nobody-can-log-in) |
| CUCM's images are missing | They are Cisco Apps' | [Its own table](https://github.com/darkponay/cisco-apps/blob/main/docs/troubleshoot.md#images-of-cucm) |

## The service does not start

`journalctl -u cisco-umb -n 50 --no-pager` shows a line that begins with `error:`. When the mistake is in the
configuration file, `sudo -u cisco-umb cisco-umb check` shows it too.

| What you see | Why | What to do |
|---|---|---|
| `configuration file not found: ...` | `/etc/cisco-umb/config.toml` is missing | Install it again, with the same link: the installer writes it |
| `...: invalid TOML: ...` | The file is not well written: a quote is missing, for example | Correct the line that the message names |
| `unknown setting(s) in [web]: ...`, or `unknown section or setting at top level: ...` | A name is misspelled: an unknown name is refused | Correct it: [the settings](reference.md#configuration-file) |
| `web.admin_base_url must be an https:// address such as ...` | This address begins with `http://`, or is not complete | Write it as `https://svc.example.net/umb` |
| `cannot open the database ...`, or `cannot create the database folder ...` | The service cannot write in the folder of `database.path`. It may write in `/var/lib/cisco-umb` only. (`cisco-umb check` does not have this limit: it may say "OK") | Put `/var/lib/cisco-umb/cisco-umb.db` back in `database.path`. For another folder: make the user `cisco-umb` its owner, then `systemctl edit cisco-umb`, and write `[Service]` and `ReadWritePaths=/the/folder` on two lines |
| `... was created by a newer version of Cisco UMB` | An older version was installed over a newer one, and the newer one changed the database | Install the newer version again |
| `run cisco-umb as the owner of ...`, from a command | The command was run as root. The files it leaves could stop the service | `sudo -u cisco-umb cisco-umb check` |
| `cannot read /etc/cisco-umb/config.toml: Permission denied`, from a command | The command was run by another user | The same |

After a correction: `systemctl restart cisco-umb`.

A warning `config.toml still sets ...`, or `config.toml still has a [cucm] section`, stops nothing. The setting is
ignored: the login and the connection to CUCM are Cisco Apps', for every application. Remove it from the file.

## The voice messages (the bridge)

The bridge runs in Docker, usually on the mail server. On that server:

```bash
cd /opt/compose/cuc-bridge
curl -s http://192.0.2.14:8787/health                     # its state: "status": "ok" when all is well
sudo docker compose logs --tail 50 bridge                 # its log
sudo docker compose run --rm bridge python -m ciscoumb.bridge.check alias   # one user, step by step: OK or FAIL
```

| What you see | Why | What to do |
|---|---|---|
| `/health` does not answer | The container does not run, or has just started | `sudo docker compose up -d`, then the log |
| `configuration error: ...` in the log | A setting of `.env` or a file of `secrets` is missing or wrong | Correct what the message names, then `sudo docker compose up -d` |
| `/health` says `degraded`, with `lastPass` at 0 | The first pass is not finished: it imports the messages already there | Wait, then ask again |
| `/health` says `degraded` | The last pass failed for at least one user, or the list of users was not read | The log says for whom and why |
| `user refresh failed: ...` in the log | Unity Connection or Stalwart does not answer, or refuses the account | Status 401: the password or the key is wrong. The bridge tries again every 10 seconds, so Unity Connection may lock the account: `sudo docker compose stop`, correct the file in `secrets`, unlock the account, `sudo docker compose start`. Status 403 on `/vmrest/users`: the role `Help Desk Administrator` is missing. Status 0: network, DNS or certificate |
| Status 0, with `CERTIFICATE_VERIFY_FAILED` | The certificate's authority is not known | `CUC_CA_FILE` or `STALWART_CA_FILE`: [settings](reference.md#the-bridges-settings) |
| `sync failed for ...: ...`, `mailboxes of ... could not be read: ...` in the log | One user has a problem. The others go on, and the bridge tries again at each pass | The end of the line says why. The check of this user, above, says at which step |
| `import of message ... failed: ...`, `sync of message ... failed: ...` in the log | One message has a problem. The others go on, and the bridge tries again at each pass | The same |
| `user ... has no Stalwart account yet` in the log | No Stalwart account has this user's address, or nobody logged in with it yet | Log in once. If the addresses differ: `USER_MAP` |
| `user ... has no inbox or trash folder` in the log | The bridge needs both folders | Look at the folders of this mailbox in Stalwart |
| No voice message arrives, and nothing in the log | The user's alias is not in `SYNC_USERS`. Or `SYNC_USERS` is empty, and no Stalwart account has this user's address | Do the check of this user, above. "no Stalwart account for ...": add the address to `USER_MAP`. Everything is OK: add the alias to `SYNC_USERS` |
| The lamp stays on after the email was read | Another message is unread | Listen to the voicemail on the phone. If there is none, do [step 8](bridge/setup.md#8-test-that-reading-clears-the-lamp) again |
| An email has no recording | The message is secure or private. This is on purpose | For the private ones only: `DECOY_PRIVATE=false` |
| The WAV file does not play | With `AUDIO_FORMAT=original`, it is in the telephone format, G.711, which many programs do not play | `AUDIO_FORMAT=pcm16`. It applies to the messages to come |
| An email moved in Outlook is deleted on the phone; the log shows `email of message ... is gone, look 2` | Outlook replaces an email that it moves. The bridge found the copy too late, or not at all: Stalwart's search is off | Is Stalwart's search on? If it is: `MISSING_PASSES=6`. A delete on the phone then takes longer too |
| `message ... could not be restored yet` in the log | Unity Connection no longer has the message, or refuses to restore it | Nothing: the bridge tries again. Put the email back in Trash to end it |
| `CUNI subscribe failed, polling only: ...` in the log | Unity Connection refused the instant notifications | New messages still arrive within a minute. [Step 10](bridge/setup.md#10-optional-instant-notifications-with-cuni): the account may need another role |
| The bridge's database, `data/bridge.sqlite3`, is lost | A disk, a mistake | Nothing: [it is made again](reference.md#what-a-mailbox-shows-the-bridge) from the emails |

After a change of `.env`: `sudo docker compose up -d`.

What was never seen on a real server, and how to recognize it: [not tested](bridge/not-tested.md).

### The errors of email to voicemail

The sender gets them in the mail program, or in an email of Stalwart.

| The sender reads | Why | What to do |
|---|---|---|
| "Attach a WAV file to send a voice message" | The email has no WAV file | Attach one: MP3 and others are not taken |
| "This WAV file cannot be used: ..." | It is damaged, or in a format that the bridge does not read | Save it again as PCM, 16 bits |
| "The WAV file is over 30 MB", "This message is too large for a voice message" | The file is too big | Send a shorter message, or a smaller file (8 kHz, mono) |
| "Voice messages are limited to 10 minutes" | The recording is too long | Send a shorter one |
| "No Unity Connection user matches your address" | The sender's address is not the one of a Unity Connection user | Correct the address in Unity Connection, or use `USER_MAP` |
| "No Unity Connection user has extension ..." | The extension after the `+` is wrong | Correct it. Nothing was sent to anybody |
| "Sent to ... but not to ..." | One of several extensions failed, and the bridge stopped there | Send again to this extension and to the ones after it, not to the first ones |
| "Another voice message is being processed, try again" | Large messages are taken one at a time | Send again in a moment |
| "Unity Connection did not accept the message, try again later" | Unity Connection does not answer, or refused | The bridge's log: `voice message failed: ...` |
| No error, and nobody receives the voice message | The address had no extension after a `+`, or was in Bcc. The email is in the mailbox of the voicemail address | Send it again, to `voicemail+1002@example.com` for example, in To or Cc |

If every email to the voicemail address fails for a time, the bridge does not run, or its token is not the one of the
hook in Stalwart. Start it, or do [step 11](bridge/setup.md#11-optional-email-to-voicemail) again.

## Installation and upgrade

These messages are in the "Installation Log" of the page "Installation Status". `error:` says what stopped the
installation, `WARNING:` what is still to be done.

| What you see | Why | What to do |
|---|---|---|
| "... needs cisco-apps level 8: upgrade Cisco Apps first.", "cisco-apps is not installed", "Cisco UMB needs cisco-apps level 8 or later" | Cisco Apps is missing, or too old. Nothing was changed | [Upgrade Cisco Apps](https://github.com/darkponay/cisco-apps/blob/main/docs/setup.md#upgrade), then install Cisco UMB again |
| "Cisco UMB is installed for ... (web.admin_base_url in ...), not ...: to move it, edit web.admin_base_url there first" | The installer was run by hand with another `--host` | Leave `--host` out. To change the name: [Configuration file](reference.md#configuration-file) |
| An error of `pip` | The server cannot download the Python libraries from PyPI | Let it reach `pypi.org` and `files.pythonhosted.org`, port 443, then install again |
| "Cisco UMB did not start (above: its last log lines; systemctl status cisco-umb)" | The service stops by itself. The lines above this message say why | [The service does not start](#the-service-does-not-start) |
| "Apache refused Cisco UMB's snippets: they were taken back, Apache was not restarted" | Apache does not accept its configuration with Cisco UMB's two files. The other applications go on | The lines above this message name the file and the line. A file of your own in the same folder, such as `local.conf`, may be the cause: correct it, then install again |
| "Apache refuses its configuration (not Cisco UMB's snippets: unchanged); Apache was not restarted" | Another file of Apache is wrong | `apache2ctl configtest` names it. Correct it, then install again |
| "... a ServerAlias of theirs must name ..." | The server's name in Cisco Apps is not the one of `web.admin_base_url` | If the server changed its name, correct `web.admin_base_url` in `/etc/cisco-umb/config.toml`, then install again |
| "cisco-apps-update failed (above)" | Cisco Apps could not add Cisco UMB to the login and the menu | Correct what the lines above it say, then run `cisco-apps-update` |
| "the shared login does not answer Cisco UMB (above): systemctl status cisco-apps" | It is installed, but Cisco Apps' service is stopped, or does not know Cisco UMB yet | `systemctl status cisco-apps`, then `cisco-apps-update`, then the first checks above |

Refusals of a link, "Interrupted", the way back to the previous version:
[Cisco Apps](https://github.com/darkponay/cisco-apps/blob/main/docs/troubleshoot.md#installation-and-upgrade).

## Logs

The application's, on its server:

```bash
journalctl -u cisco-umb -f              # as it comes
journalctl -u cisco-umb --since today   # today's
journalctl -t cisco-apps-install        # the installations and upgrades: who asked, how each one ended
```

| Line | Meaning |
|---|---|
| `config page enabled at https://svc.example.net/umb` | the service started, with its pages |
| `cisco-apps' settings: CUCM publisher ..., time zone ...` | Cisco Apps gave its settings: at the first start, then at each change |
| `cisco-apps does not answer on ...`, then `cisco-apps answers again on ...` | Cisco Apps' service was stopped meanwhile. Each line is written once, not at each page |
| `refused a keep-alive for ...` | "Continue", in the box that announces the end of a session, was clicked on an old page. The session was not extended |

A password and the login's cookie are never in the log. The pages opened are in Apache's log, not in this one.

The bridge's: `sudo docker compose logs bridge`, in its folder. Docker keeps the last three files of 10 MB.
`LOG_LEVEL` in `.env` sets how much it says. It never shows a password, a key or the CUNI address's secret.
