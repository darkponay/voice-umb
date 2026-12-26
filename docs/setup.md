# Set up UMB

This document installs **the application**: UMB's pages, on the server of Voice Apps. The application does not
synchronize voice messages yet. **The bridge**, a Docker container, does it: [set up the bridge](bridge/setup.md). One
runs without the other, in any order.

The examples use `svc.example.net` for the server and `cucm-pub.example.net` for the CUCM publisher. Put your own names
in their place.

## Before you begin

- Voice Apps is installed on the server and set up: https://github.com/darkponay/voice-apps, version 1.3.0 or later (its
  [Set up](https://github.com/darkponay/voice-apps/blob/main/docs/setup.md)).
- Nothing else: no account in CUCM, Unity Connection or Stalwart, and no port to open.

## Install

1. Open Voice Apps Administration, `https://svc.example.net/voice-apps/`, then **Software Upgrades > Install/Upgrade**.
2. Paste this link, then **Next**:

   `https://github.com/darkponay/voice-umb`

3. The page says what it found. Click **Install**, and wait for "Installation Status" to say "Installation successful:
   Unified Messaging Bridge 0.3.0 is installed and running." (with the version you install). You may leave the page
   meanwhile: the installation goes on.

The first installation restarts Apache: every application of the server is unreachable for a few seconds.

UMB is then in the **Navigation** menu, as "Unified Messaging Bridge". Nothing else is to be done on the server, and
nothing is asked: the host's name, the login, the administrators, the connection to CUCM and the time zone are
Voice Apps'.

The same on the server's command line, as root: `voice-apps-install https://github.com/darkponay/voice-umb`

(What the installer does: [reference](reference.md#what-the-installer-does). By hand, for development:
[develop](develop.md#install-by-hand).)

## First setup

The application has no setting to make. Open `https://svc.example.net/`, choose "Unified Messaging Bridge" in
**Navigation**, and log in with your CUCM account. The About page opens.

## Check that it works

1. The About page shows "System version: 0.3.0".
2. On the server, as root:

   ```bash
   sudo -u voice-umb voice-umb check
   ```

   It shows three lines, without "does not answer" and without "WARNING":

   ```
   Configuration  /etc/voice-umb/config.toml
   Login          voice-apps answers on /run/voice-apps.d/voice-umb/apps.sock: CUCM publisher cucm-pub.example.net, time zone Europe/Paris
   Database       /var/lib/voice-umb/voice-umb.db: OK
   ```

   (`time zone the server's`: none is chosen on Voice Apps Administration. This is right too.)

If something is wrong: [Troubleshoot](troubleshoot.md).

These checks say nothing of the voice messages. The bridge has [its own checks](bridge/setup.md#9-start-with-one-user).

## Upgrade

The same as the installation, with the same link: **Software Upgrades > Install/Upgrade**, or, as root on the server,
`voice-apps-install https://github.com/darkponay/voice-umb`. The page shows the version installed and the one it found.

- **What stays**: the settings (`/etc/voice-umb/config.toml`) and the database.
- **What restarts**: UMB. Its pages do not answer for a few seconds, and nobody is logged out. Apache restarts only when
  UMB's Apache files changed: every application of the server is then unreachable for a few seconds.
- **What is not touched**: the bridge. It has its own copy of the code, and is
  [upgraded apart](bridge/setup.md#upgrade).
- **If the new version needs a newer Voice Apps**, the page says so, and nothing is changed:
  [upgrade Voice Apps](https://github.com/darkponay/voice-apps/blob/main/docs/setup.md#upgrade) first.
- **If the new version does not run**, the one before comes back by itself:
  [Backups and the way back](https://github.com/darkponay/voice-apps/blob/main/docs/reference.md#backups-and-the-way-back).

## Uninstall

On the server, as root. These commands remove only what is UMB's: first its service, then its Apache files and its place
in the menu, then its files and its user.

```bash
systemctl disable --now voice-umb                # stopped, and no longer started at boot
site=$(voice-apps-update --site)                 # the sites' folders: <site>.d/ and <site>-ssl.d/
rm -f /etc/apache2/$site.d/voice-umb.conf /etc/apache2/$site.d/voice-umb.conf.bak
rm -f /etc/apache2/$site-ssl.d/voice-umb-ssl.conf /etc/apache2/$site-ssl.d/voice-umb-ssl.conf.bak
rm -f /etc/voice-apps.d/voice-umb.toml /etc/voice-apps.d/voice-umb.toml.bak
gpasswd -d www-data voice-umb                    # Apache no longer opens UMB's socket
apache2ctl configtest && systemctl restart apache2
voice-apps-update                                # "Navigation" no longer lists UMB
cp -a /var/lib/voice-umb /root/voice-umb.saved   # only if the database may be needed again
chown -R root:root /root/voice-umb.saved         # (its user's number may be given to another user)
rm -f /etc/systemd/system/voice-umb.service /etc/systemd/system/voice-umb.service.old
rm -rf /etc/systemd/system/voice-umb.service.d   # your changes made with "systemctl edit voice-umb", if any
systemctl daemon-reload
rm -f /usr/local/bin/voice-umb
rm -rf /opt/voice-umb /etc/voice-umb /var/lib/voice-umb
rm -rf /var/backups/voice-apps/voice-umb         # Voice Apps' copy of the previous version and of its database
userdel voice-umb                                # and its group, voice-umb (www-data left it above)
```

- **The database** goes with `/var/lib/voice-umb`. Keep a copy as private as the original. Only root can read `/root`.
- If `database.path`, in `/etc/voice-umb/config.toml`, names another folder, copy or delete that database by hand.
- **What is shared stays**: Voice Apps, its Apache sites, CUCM's images, the other applications and the Debian packages.
- **In CUCM, Unity Connection and Stalwart**, the application leaves nothing.
- **The bridge** goes on. To remove it: [its own steps](bridge/setup.md#remove-the-bridge).
