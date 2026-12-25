# Cisco UMB

Cisco UMB (Cisco Unified Messaging Bridge): Single Inbox for Cisco Unity Connection with Stalwart mail servers.

Cisco UMB reproduces the part of the Cisco Unity Connection + Exchange integration
that does not need Exchange, on Stalwart v1.0 Community and later: each user's
voice messages appear in their Stalwart mailbox, and what they do there (read,
delete, restore) goes back to Unity Connection, which drives the lamp. Unity
Connection cannot talk to Stalwart directly, so Cisco UMB sits between them. It
serves several Stalwart servers (one Unified Messaging service each), and its
admins manage it on a config page. It is installed on the foundation of cisco-apps, next
to the other applications, and shares their login: one login page for all of them, with
the CUCM account of an administrator, and one menu to go from one to another.

```
CUCM ── SIP ── Unity Connection ── CUMI, CUPI, CUNI ── Cisco UMB ── JMAP ── Stalwart
                 (MWI lamp)                                ▲
                                                           └── MTA hook (email to voicemail)
```

CUCM is not touched and Unity Connection only gains one service account. Unity
Connection stays the owner of the voicemail and still drives the lamp.

> Status: phase 1 of the native version. Its core is done and tested, but not
> installed anywhere yet: the config page (About, Help) with the login of
> cisco-apps, the command line and the installer (`deploy/install.sh`: only its
> `--dry-run` has run on a real server, in version 0.1).
> Being done: Unity Connection, the Stalwart servers, the synchronization, the
> MTA hook, CUNI and the Unified Messaging pages. Until then the bridge runs as
> the `cuc-bridge` Docker container on a mail server, for one Stalwart server, from
> `src/ciscoumb/bridge/` (see `docs/DEPLOY.md`). That bridge was tested on the
> real servers (Unity Connection 15, Stalwart) for one user, except restoring an
> email from Trash and following what Outlook does to an email it moves; the rest
> of Unity Connection's behaviour was tested only against a fake written from
> Cisco's documents (`docs/NOT-TESTED.md` lists each assumption and how to check it).

## How it decides what a mailbox shows

This is what the bridge does today; the native version keeps it as it is.

- A voicemail appears in the user's inbox as an email with a WAV attachment,
  tagged `$voicemail`, from the service's voicemail address.
- Heard on the phone, the email becomes read. Read in mail, the message becomes
  read on Unity Connection, which turns the lamp off. Marking it unread lights it again.
  Read in mail reaches the lamp within 10 seconds; a new voicemail takes up to a
  minute, or a moment with CUNI.
- Deleted on either side, it is deleted on the other, softly: Trash in Stalwart,
  Deleted Items on Unity Connection. Cisco UMB never hard-deletes anything. A
  delete on the phone is acted on after a second listing agrees.
- Restored from Trash in mail (any folder but Trash counts), the message is
  undeleted and the email's read state wins, so an unread email lights the lamp
  again. Once Unity Connection has purged the message, the email just stays. The
  undelete call is not in Cisco's guide, so an upgrade could change it.
- Secure messages, and any message not plainly marked Normal, arrive as a decoy
  without audio, as with Exchange. A transcript is added if it exists when the
  message is imported (not one that arrives later).
- **Classic Outlook replaces an email when it moves it.** The new one has another
  id and loses `$voicemail`, but keeps its headers. Cisco UMB finds it by its
  sender and `X-CUC-Message-Id`, follows it and puts the keyword back. This needs
  Stalwart's search to be on; without it, a move in Outlook counts as a permanent
  delete.
- Dispatch messages are skipped: they belong to whoever accepts them.
- **Email to voicemail**: a WAV mailed to `voicemail+1002@example.com`, or a reply
  to a colleague's voicemail, is delivered to extension 1002 as a voice message.
  Only an authenticated sender of the service's Stalwart server can do it.
- **Losing the database is safe**: it is rebuilt from `$voicemail`, the sender and
  `X-CUC-Message-Id`, without duplicates and without losing a voicemail. For what
  happened meanwhile, read wins and a delete in mail wins; an email permanently
  deleted meanwhile comes back.

Not included: ViewMail for Outlook, TTS of email, and meetings or contacts by
phone. Those need Exchange, Office 365 or Google (`docs/RESEARCH.md`).

## Install

1. cisco-apps, installed and set up, once for all the applications of the server:
   https://github.com/darkponay/cisco-apps, version 1.2.0 or later (its README.md, "Install
   on Debian 13").
2. In Cisco Apps Administration, **Software Upgrades > Install/Upgrade**: paste this link,
   **Next**, **Install**.

   `https://github.com/darkponay/cisco-umb`

Cisco UMB is then in the Navigation menu. There is nothing else to do on the server, and
nothing is asked: the host's name, the login, the administrators, the connection to CUCM and
the time zone are cisco-apps'.

The same on the server's command line, as root: `cisco-apps-install https://github.com/darkponay/cisco-umb`

By hand, for development, as root, from a copy of the repository: `bash deploy/install.sh`
(`--dry-run`: what it would do; nothing is changed).

What the installer (`deploy/install.sh`) does, in this order:

1. stops before any change if cisco-apps is missing or older than level 7
   (`cisco-apps-update --require 7`);
2. creates the system user `cisco-umb`;
3. copies the code to `/opt/cisco-umb/src` (owned by root), installs cisco-apps' library
   (`/opt/cisco-apps/src/client`) and Cisco UMB in `/opt/cisco-umb/venv` (their Python
   libraries come from PyPI), and links `/usr/local/bin/cisco-umb`;
4. creates `/var/lib/cisco-umb` (mode 700, owned by `cisco-umb`), the database's folder;
5. writes `/etc/cisco-umb/config.toml`, the bootstrap file (see "Configuration and
   secrets"), for cisco-apps' host name (`cisco-apps-update --host`). One already there is
   never overwritten, and its host name stays;
6. installs the systemd unit `cisco-umb.service`, enables it and (re)starts it. The one it
   replaces is kept as `cisco-umb.service.old`: local changes go in a drop-in
   (`systemctl edit cisco-umb`);
7. adds `www-data` to the `cisco-umb` group and Cisco UMB's two Apache snippets,
   `/etc/apache2/<site>.d/cisco-umb.conf` and `/etc/apache2/<site>-ssl.d/cisco-umb-ssl.conf`
   (`<site>`: cisco-apps' site, `cisco-apps-update --site`), and restarts Apache only when
   they or the group changed, after `apache2ctl configtest`. If Apache refuses them, they
   are taken back;
8. writes the product file, `/etc/cisco-apps.d/cisco-umb.toml` (`shared_login = true`), and
   runs `cisco-apps-update`, which opens the login to Cisco UMB and lists it in the
   "Navigation" menu;
9. checks that the login answers (`cisco-umb check`).

A snippet or a product file that differs from Cisco UMB's is replaced, and kept as `.bak`:
the login needs this version's. Your own Apache lines belong in a file of your own in the same folder
(`/etc/apache2/svc.d/local.conf`). The Debian packages, Apache's modules, the host's two sites,
their certificate and CUCM's images are cisco-apps': Cisco UMB's installer never changes
them, nor the other applications' files. No secret file at any point.

### First setup

Open `https://svc.example.net/` and choose "Cisco Unified Messaging Bridge" in Navigation.
There is nothing to set in Cisco UMB yet: Unity Connection's and the Stalwart servers'
settings come with phase 2.

### Upgrade

The same as the install, with the same link: **Software Upgrades > Install/Upgrade** (or,
on the server's command line,
`cisco-apps-install https://github.com/darkponay/cisco-umb`). The page shows the version
installed and the one it found. When Cisco UMB needs a newer cisco-apps, it says so:
upgrade cisco-apps first, in the same way (https://github.com/darkponay/cisco-apps). A
cisco-apps older than 1.2.0 has neither this page nor this command: upgrade it by hand,
once, as its README.md says ("Upgrade").

The settings and the data stay; cisco-umb restarts. `/etc/cisco-umb/config.toml` is left
as it is: a setting still in it that is no longer read there is ignored, and
`cisco-umb check` and `cisco-umb settings` name it. If you limited the addresses in
`cisco-umb.conf` itself (0.2.0 and before), first put these lines in a file of your own,
`/etc/apache2/svc.d/local.conf`: the upgrade replaces `cisco-umb.conf`, and keeps yours as
`.bak`.

From version 0.1 (it had a login page and CUCM settings of its own), the database is
upgraded when the new version starts: the CUCM settings, the CUCM account's password, the
administrators, the login domain and the time zone are deleted, as cisco-apps has its own.
That cannot be undone: to be able to go back, copy `/var/lib/cisco-umb` first
(`systemctl stop cisco-umb`, `cp -a`, then `systemctl start cisco-umb`: the installation
keeps a copy of the installed version only when it runs). In CUCM, the account
`cisco-umb-api` and the `Cisco UMB API` access control group are no longer used, unless
cisco-apps uses that account.

A database migrated by a newer version refuses an older one ("created by a newer
version of Cisco UMB"): when a version changes the database's schema, this README
says so and asks for a backup of `/var/lib/cisco-umb` first.

### Uninstall

As root, Cisco UMB's own pieces only, in this order: the service; its snippets
and its product file, then Apache and the menu without them; then its
files and its user:

```bash
systemctl disable --now cisco-umb                # stopped, and no longer started at boot
site=$(cisco-apps-update --site)                 # the sites' folders: <site>.d/ and <site>-ssl.d/
rm -f /etc/apache2/$site.d/cisco-umb.conf /etc/apache2/$site.d/cisco-umb.conf.bak
rm -f /etc/apache2/$site-ssl.d/cisco-umb-ssl.conf /etc/apache2/$site-ssl.d/cisco-umb-ssl.conf.bak
rm -f /etc/cisco-apps.d/cisco-umb.toml /etc/cisco-apps.d/cisco-umb.toml.bak
gpasswd -d www-data cisco-umb                    # Apache no longer opens Cisco UMB's socket
apache2ctl configtest && systemctl restart apache2
cisco-apps-update                                # "Navigation" no longer lists Cisco UMB
cp -a /var/lib/cisco-umb /root/cisco-umb.saved   # only if the database may be needed again
chown -R root:root /root/cisco-umb.saved          # (its user's number may be given to another user)
rm -f /etc/systemd/system/cisco-umb.service /etc/systemd/system/cisco-umb.service.old
rm -rf /etc/systemd/system/cisco-umb.service.d   # a drop-in (systemctl edit cisco-umb), if any
systemctl daemon-reload
rm -f /usr/local/bin/cisco-umb
rm -rf /opt/cisco-umb /etc/cisco-umb /var/lib/cisco-umb
rm -rf /var/backups/cisco-apps/cisco-umb         # cisco-apps-install's copy of the previous version and its database
userdel cisco-umb                                # and its group, cisco-umb (www-data left it above)
```

The database goes with `/var/lib/cisco-umb`: copy it first, as above, if it may
be needed again, and keep the copy as private (`/root` is readable by root only).
If `database.path` (in `/etc/cisco-umb/config.toml`) names another folder, copy or
delete that database by hand.

Nothing shared is touched: cisco-apps' sites and their folders, the other
applications' snippets, `/var/www/cisco-apps` and the Debian packages stay (they
are cisco-apps'). Cisco UMB has nothing in CUCM.
Once the Unified Messaging services exist (phases 2 to 4), remove on each Stalwart
server the MTA hook that calls `http://<host>/umb/hook/<service>`, and delete the
accounts made for Cisco UMB in Unity Connection and Stalwart if nothing else uses
them: Stalwart would otherwise keep calling a hook that Cisco UMB no longer answers.

### Service, Apache and checks

```bash
journalctl -u cisco-umb -f
curl --unix-socket /run/cisco-umb/http.sock http://localhost/health   # ready: the login answers
curl -s -o /dev/null -w '%{http_code} %{redirect_url}\n' -H 'Host: svc.example.net' http://127.0.0.1/umb/
                                  # 301 to https://svc.example.net/umb/
```

While cisco-apps does not answer, the pages say so (nobody can log in), and `/health` says
`"ready": false`.

The service listens on the Unix socket `/run/cisco-umb/http.sock`
(`web.listen_socket`). Only members of the `cisco-umb` group (`www-data` joins it)
can reach it. Port 80 passes only `/umb/hook/<service>` and `/umb/cuni` to it
(Stalwart and Unity Connection post there and follow no redirect); the rest of
`/umb/` is redirected to HTTPS. No other web application of this host should run
as `www-data`, since `www-data` can open the socket. Once the hook exists (phase
3), this must answer Cisco UMB's 403, not an Apache page:

```bash
curl -s -w ' %{http_code}\n' -H 'Host: svc.example.net' -X POST -H 'Content-Type: application/json' \
    --data '{}' http://127.0.0.1/umb/hook/example
```

Run the command line as the `cisco-umb` user, so that the database files keep the
right owner (as root, Cisco UMB refuses to open a database that belongs to
another user):

```bash
alias cisco-umb='sudo -u cisco-umb /opt/cisco-umb/venv/bin/cisco-umb -c /etc/cisco-umb/config.toml'
cisco-umb check
```

(`sudo -u cisco-umb cisco-umb check` works too: the installer links
`/usr/local/bin/cisco-umb`, and `/etc/cisco-umb/config.toml` is the default.)

### Config page (HTTPS)

The config page's address, `web.admin_base_url` (`https://svc.example.net/umb/`), opens
Cisco UMB's About page, through the host's login page (`https://svc.example.net/`,
cisco-apps') when nobody is logged in. That login is the one of every application of
the host: "Navigation" goes from one to another, and Logout ends it everywhere. Who may log
in, how CUCM checks the passwords and how long a session lasts: cisco-apps' README.md.
Cisco UMB asks cisco-apps at each page, on a socket only its system user can reach, and never
sees a password.

The login is for the config page only. The MTA hook and CUNI (port 80: Stalwart and Unity
Connection) never need it, and Apache never gives them its cookie.

The pages look and work like CUCM's own administration pages, in English only. Their Cisco
images (logo, header and toolbar images, icons, favicon) are cisco-apps' copies of the CUCM
publisher's own: Apache serves them from `/var/www/cisco-apps/cucm/` at `/umb/static/cucm/`,
and Cisco UMB never fetches or serves them; any of them may be missing, the pages then keep
their colours. Cisco UMB shares the origin `https://svc.example.net` with the other
applications: a form's token is worth nothing in another one, and each has its own HTTPS
marker and path.

## Unity Connection setup

Phase 2: the service account (`svc-bridge`, say) with the roles `Mailbox
Access Delegate Account` and `Help Desk Administrator`; the mailbox store; CUNI by
host name; the credential lockout policy.

### Email languages

Phase 3: the emails follow each user's language in Unity Connection.

## Stalwart servers

Phases 3 and 4, one Unified Messaging service per server: the `voicemail@<domain>`
account and its permissions, an API key with exactly the permissions Cisco UMB
uses, the MTA hook, full-text search on.

## Configuration and secrets

No secret file to fill. Two places:

- **The bootstrap file**, `/etc/cisco-umb/config.toml` (see `config.example.toml`):
  what Cisco UMB needs before its database and pages exist. The installer writes
  it; edit it by hand only to change the config page's address or where Cisco UMB
  listens (then `systemctl restart cisco-umb`): `database.path`, where the service
  listens (`web.listen_socket`, or `web.listen_host`, `web.listen_port` and
  `web.trusted_proxies`), and `web.admin_base_url`, the config page's own address
  (every form's origin is checked against it).
- **Cisco Apps Administration** (Navigation), for what every application of the host
  shares: the connection to CUCM, the administrators and the time zone. Cisco UMB uses
  only the time zone. It keeps the last settings it was given (no password among them),
  to start without cisco-apps.

Cisco UMB's own settings (Unity Connection Settings, Single Inbox Settings and the
Unified Messaging services and accounts) come in later phases, on its config page, kept in the
database. Passwords and keys will be kept there as they are, not encrypted: Cisco UMB makes
the database and its `-wal` and `-shm` files readable by the `cisco-umb` user only (mode
600). Its backups must stay as private.

`cisco-umb settings` lists the bootstrap file's settings, and says where the others are.

Unknown or misspelled settings in the file are refused, so a typo never falls
back to a default silently.

## Commands

```bash
cisco-umb settings                      # the bootstrap file's settings, and where the others are set
cisco-umb check                         # the shared login (cisco-apps) and the database: 1 if the login
                                        # does not answer
cisco-umb serve                         # the service (systemd runs it)
```

## Development

```bash
python3 -m venv .venv
.venv/bin/pip install -e ../cisco-apps/client   # cisco-apps' library, from its clone
.venv/bin/pip install -e '.[test]'
.venv/bin/pytest
```

The login and the pages' common parts are cisco-apps' (`ciscoapps_client`); parts of the
code are copied from Cisco PDM (`https://github.com/darkponay/cisco-pdm`). The Docker bridge
(`src/ciscoumb/bridge/`) uses none of them: Python's standard library only. On a host
where Cisco UMB is installed, run the suite from a copy in a temporary folder as
`nobody`, one run at a time, never in `/opt`. The Docker bridge's own tests are in
`tests/bridge/` until the native version replaces it; its live tests
(`tests/bridge/test_live_stalwart.py`) run only against a throwaway Stalwart: they
delete mail, so never point them at a real server.
