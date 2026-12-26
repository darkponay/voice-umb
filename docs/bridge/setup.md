# Set up the bridge

This document installs **the bridge**: the Docker container `cuc-bridge`, which synchronizes the voice messages between
Unity Connection and one Stalwart server. It has no pages. It is not installed by Cisco Apps, and does not need it.
(The pages, on the server of Cisco Apps: [Set up Cisco UMB](../setup.md).)

## Before you begin

- A server with Docker, its Compose plugin and Python 3: the mail server, for instance. Unity Connection and Stalwart
  must be reachable from it.
- Stalwart 1.0 or later (the Community edition is enough), with its search on: the bridge finds with it the emails that
  Outlook moves. Unity Connection: tested with version 15.
- An administrator's account on Unity Connection, and an administrator's API key on Stalwart.
- These examples are to be replaced by your own values: `192.0.2.14`, the address of this server;
  `voicemail@example.com`, the voicemail address; `/opt/compose/cuc-bridge`, the bridge's folder.

The bridge does not touch Stalwart's own Compose files, certificates or Domain settings, and joins none of its Docker
networks.

- The Docker commands need `sudo`. `python3 tools/stalwart_setup.py` must run without it: it reads the administrator's
  key in your own environment.
- Do one step at a time. Steps 7 and 8 matter most: they test what depends on your Unity Connection.
- You type the passwords at hidden prompts. They are stored in `./secrets`, never in `.env`. The one secret in `.env` is
  the CUNI path of step 10: this is why that file has mode 600.

## 1. Unity Connection service account

In Cisco Unity Connection Administration:

1. **Users > Users > Add New**. Alias `svc-bridge`, a user without voice mail.
2. **Edit > Change Password**, Web Application. Set a long password. Under Password Settings, clear "User Must Change at
   Next Sign-In" and check "Does Not Expire".
3. **Edit > Roles**. Assign `Mailbox Access Delegate Account` and `Help Desk Administrator`, and remove any other role.
   The template for users without voice mail gives `System Administrator` by default.

Cisco does not say which roles these calls need. These two were enough for steps 7 and 8 on version 15. Without
`Help Desk Administrator`, the list of users fails with status 403. CUNI, in step 10, needs administrative credentials:
it may want `System Administrator`.

Nothing else changes on Unity Connection or CUCM.

## 2. Account for the voicemail address

Create an account with the address `voicemail@example.com`, as for any other mailbox: in Active Directory, when Stalwart
takes its accounts there. Log in with it once, so that Stalwart knows it.

It is the sender of the voicemail emails, and the address of email to voicemail.

## 3. Copy the project

Create the folder and make it yours, so that `data` and `secrets` belong to you and the container can read them:

```bash
sudo mkdir -p /opt/compose/cuc-bridge && sudo chown "$(id -u):$(id -g)" /opt/compose/cuc-bridge
```

Copy the files of [this repository](https://github.com/darkponay/cisco-umb) into it (on GitHub: **Code > Download ZIP**),
the file `.env.example` included. Then:

```bash
cd /opt/compose/cuc-bridge && mkdir -p data secrets && chmod 700 secrets && cp .env.example .env && chmod 600 .env
```

Edit `.env`:

- `BRIDGE_UID` and `BRIDGE_GID`: the output of `id -u` and `id -g`.
- `CUC_URL`, `CUC_USER`, `STALWART_URL` and `VOICEMAIL_ADDRESS`: your own values.
- `LANGUAGE`: `en` or `fr`, the language of the emails for everybody. The file comes with `fr`.
- `SYNC_USERS`: leave it empty for now.

(All the settings: [reference](../reference.md#the-bridges-settings).)

In `compose.yml`, set the `dns:` line to your network's DNS servers and uncomment it. Without this line, Docker copies
the server's own DNS settings, and the container may have none after a restart of the server.

If Unity Connection's certificate is not from a public authority, copy the certificate of its authority to
`secrets/ca.pem`, and add `CUC_CA_FILE=/secrets/ca.pem` to `.env`.

## 4. Store the Unity Connection password

```bash
( umask 077; read -rsp 'Password of svc-bridge: ' p; printf '%s\n' "$p" > secrets/cuc_password; unset p; echo )
```

## 5. Create the Stalwart API key

The command needs two variables in your environment: `STALWART_URL`, and `STALWART_TOKEN`, an administrator's API key.
If you use `stalwart-cli`, its environment file may already have them.

```bash
python3 tools/stalwart_setup.py key --address voicemail@example.com --out secrets/stalwart_api_key
```

It gives the voicemail account the permissions `impersonate`, `sysAccountGet`, `sysAccountQuery`, `unlimitedUploads` and
`unlimitedRequests`. Then it creates a key that can do only what the bridge needs, and writes it to
`secrets/stalwart_api_key`. It does not show it.

## 6. Build

```bash
sudo docker compose build
```

## 7. Preflight check

It only reads. Leave yourself a voicemail first, so that the message checks run. Replace `alias` with your own Unity
Connection alias.

```bash
sudo docker compose run --rm bridge python -m ciscoumb.bridge.check alias
```

Every check should begin with `OK`, and none with `FAIL`. The attachment line shows the recording format.

## 8. Test that reading clears the lamp

Cisco documents this call without an example. The test changes "Read" on your newest message, and puts it back after
20 seconds: watch the phone's lamp. Have exactly one unread voicemail, because the lamp stays on while there is
another one.

```bash
sudo docker compose run --rm bridge python -m ciscoumb.bridge.check alias --toggle-read
```

The output should end with `OK   Read can be changed through CUMI`, and the lamp should go off, then come back. If it
does not, stop here: the synchronization needs this call.

## 9. Start with one user

Set `SYNC_USERS=alias` in `.env`, then:

```bash
sudo docker compose up -d
```

```bash
curl -s http://192.0.2.14:8787/health
```

It should say `"status": "ok"` and `"mailboxes": 1`. The voicemails already there are imported first. Until this first
pass ends, the status is `degraded` with `lastPass` at 0: repeat the command until it says `ok`. An empty answer means
that the bridge is not listening yet.

The reason of a failure is in the log, not in this answer. Then check each of these:

| Do this | Expect |
|---|---|
| Leave a voicemail | An email in the inbox within a minute. The WAV file plays, the lamp is on |
| Read the email | The lamp goes off within 10 seconds |
| Mark it unread | The lamp is on again |
| Listen on the phone | The email becomes read within a minute |
| Delete the email | The message is gone from the phone's menu |
| Delete a message on the phone | The email is in Trash within about 2 minutes |
| Move a deleted email from Trash back to the inbox | The voicemail is on the phone again within 20 seconds. The lamp is on if the email is unread |
| Delete an unread email in Outlook, then move it back to the inbox | The same. Outlook replaces the email at each move: allow 30 seconds for each |
| Check **Mark Secure** under **Edit > Message Settings** of this Unity Connection user, leave a message from an outside phone, then uncheck it | An email without attachment. If it has the recording, do not add users: their secure messages would leave Unity Connection |

If something looks wrong, look at the log and at
[Troubleshoot, "The voice messages"](../troubleshoot.md#the-voice-messages-the-bridge):

```bash
sudo docker compose logs --tail 50 bridge
```

## 10. Optional: instant notifications with CUNI

CUNI is Unity Connection's service of notifications. Without it, a new voicemail waits for the next listing, up to a
minute. With it, Unity Connection tells the bridge at once. The listings go on either way: the notifications are lost if
Unity Connection restarts.

This writes a secret and sets `CUNI_CALLBACK_URL` in `.env`, without showing it:

```bash
( umask 077; openssl rand -hex 24 > secrets/cuni_secret ) && sed -i "s#^CUNI_CALLBACK_URL=.*#CUNI_CALLBACK_URL=http://192.0.2.14:8787/cuni/$(cat secrets/cuni_secret)#" .env
```

Then:

```bash
sudo docker compose up -d
```

Unity Connection must reach `192.0.2.14` on port 8787. This port is open to the whole network. The hook needs its token
and this address its secret, but you can also limit the port to Unity Connection and Stalwart with a firewall.

After a minute, the log should show `CUNI subscription renewed`. If it shows `CUNI subscribe failed, polling only`, the
bridge goes on with the listings.

The address is plain HTTP, because Cisco's FAQ both allows and denies HTTPS there. The secret in the path protects it.

## 11. Optional: email to voicemail

A user sends a WAV file to `voicemail+<extension>@example.com`, and it becomes a voice message for this extension.
Stalwart hands these emails to the bridge with an MTA hook: an address it calls when an email arrives.

This creates the hook, and reloads Stalwart's settings:

```bash
python3 tools/stalwart_setup.py hook --address voicemail@example.com --url http://192.0.2.14:8787/hook --token-file secrets/hook_token
```

Restart the bridge, because it reads the token only when it starts:

```bash
sudo docker compose restart bridge
```

Stalwart calls the hook only for emails sent to the voicemail address by a user who is logged in. Other emails never
reach the bridge. If the bridge does not run, the emails to the voicemail address get a temporary failure, and the
others go on.

Test it: send a WAV file to `voicemail+<extension>@example.com`. Then send an email without one: you should get the
error "Attach a WAV file to send a voice message".

## 12. Add the other users

Add aliases to `SYNC_USERS`, separated by commas. Or empty it, to include everybody who has an account with the same
address in Stalwart. Then:

```bash
sudo docker compose up -d
```

When a user's address is not the same in Unity Connection and in Stalwart, add it to `USER_MAP`:
`alias=user@example.com`.

## Day to day

In `/opt/compose/cuc-bridge`:

| To | Command |
|---|---|
| see its state | `curl -s http://192.0.2.14:8787/health` |
| see its log | `sudo docker compose logs --tail 50 bridge` |
| check one user | `sudo docker compose run --rm bridge python -m ciscoumb.bridge.check alias` |
| apply a change of `.env` | `sudo docker compose up -d` |
| apply a change of a file of `secrets` | `sudo docker compose restart bridge` |
| stop it, start it again | `sudo docker compose stop`, `sudo docker compose start` |

## Upgrade

1. Copy the new files of this repository over the folder. Keep `.env`, `data` and `secrets`: the repository does not
   have them.
2. If you changed `dns:` in `compose.yml`, set it again.
3. Build and start:

   ```bash
   sudo docker compose build && sudo docker compose up -d
   ```

What happened meanwhile, on the phones and in the mailboxes, is synchronized at the first pass.

## Remove the bridge

Mind the folder: the same command in the folder of the mail server would stop all your mail.

```bash
cd /opt/compose/cuc-bridge && sudo docker compose down --rmi local
```

The emails already imported stay in the mailboxes, and the voicemails stay on Unity Connection. To remove the rest:

1. Disable `svc-bridge` on Unity Connection.
2. In Stalwart's web administration, delete the API key and the MTA hook, then reload the settings. If the hook stays,
   the emails to the voicemail address keep failing.
3. There too, remove `impersonate`, `sysAccountGet`, `sysAccountQuery`, `unlimitedUploads` and `unlimitedRequests` from
   `voicemail@example.com`.
4. Delete the account of step 2, if nothing else uses it.
5. Delete the folder.

A CUNI subscription ends by itself within 7 days.
