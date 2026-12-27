# UMB

**Unified Messaging Bridge**: UMB synchronizes voice messages between Cisco Unity Connection and the users' Stalwart
mailboxes.

Not a Cisco product.

## What it is for

Cisco Unity Connection can put each user's voice messages in their mailbox. Cisco calls it Single Inbox, and it works
with Exchange, Office 365 or Google only. UMB does it with a Stalwart mail server: the users read, delete and restore
their voice messages as emails, and the lamp of their phone follows.

UMB has two parts today. Both are in this repository, and each one runs without the other:

| Part | What it does | Where it runs |
|---|---|---|
| **The bridge** (`cuc-bridge`) | It synchronizes the voice messages. It has no pages | A Docker container, on the mail server for instance |
| **The application** (`voice-umb`) | A login, an About page and an online help. **It does not synchronize anything yet** | The server of Voice Apps |

To have the voice messages in the mailboxes, [set up the bridge](docs/bridge/setup.md).

![About page of the application: its version, the system it runs on and the previous login](docs/images/about.png)

## What it does

The bridge, for the users:

- **Voice messages in the inbox**: each one arrives as an email, with its recording attached as a WAV file.
- **The lamp follows**: a message heard on the phone is marked read in the mailbox. An email read in the mailbox is
  marked read in Unity Connection, which turns the lamp off.
- **Delete and restore**: a message deleted on one side is deleted on the other. Restored on one side, it comes back on
  the other.
- **Secure messages stay in Unity Connection**: their email has no recording, and says to call the voicemail.
- **Email to voicemail** (optional): a WAV file sent to the voicemail address becomes a voice message for a colleague.

The application, for the administrators:

- **One login, one menu**: its pages open with the login of the other applications of the server, and look like CUCM's
  own.

## What it does not do

- The application does not read Unity Connection or Stalwart, and has no page to set them. The bridge does this work,
  with its settings in a file, for one Stalwart server.
- No ViewMail for Outlook, no emails read aloud on the phone, no meetings or contacts by phone: they need Exchange,
  Office 365 or Google ([why](docs/bridge/research.md)).
- It never changes CUCM. Unity Connection keeps the voice messages, and drives the lamp.
- It never deletes a message for good: a deleted one goes to Trash in the mailbox, and to Deleted Items in Unity
  Connection.

## How it works

```
The bridge
  phone ── CUCM ── Unity Connection ── Cisco's APIs ── bridge ── JMAP ── Stalwart ── the user's mail program
                   (messages, lamp)                   (Docker)          (mailboxes)

The application
  administrator's browser ── HTTPS ── Apache ── UMB ── Voice Apps (login, time zone) ── CUCM
```

The bridge looks at each mailbox every 10 seconds, and at Unity Connection every minute. It compares both with the last
state they agreed on, and copies what changed. (JMAP is Stalwart's protocol for the programs that read mail.)

The application is installed by [Voice Apps](https://github.com/darkponay/voice-apps), next to the other applications of
the same server, and shares their login page and their menu.

## Documentation

The first five documents are about the application, except their sections marked "the bridge".

| You want to | Read |
|---|---|
| install it, make its first settings, upgrade it, remove it | [Set up](docs/setup.md) |
| work with its pages and its commands | [Use](docs/use.md) |
| find what is wrong, and correct it | [Troubleshoot](docs/troubleshoot.md) |
| look up a setting, a file, a port, what the installer does | [Reference](docs/reference.md) |
| work on its code | [Develop](docs/develop.md) |
| install the bridge, which synchronizes the voice messages | [Set up the bridge](docs/bridge/setup.md) |

The pages have their own help: **Help > Contents**, and **Help > This Page**.

## Status

> UMB 0.3.0. The application has its login, its About page and its help; it does not synchronize anything yet, and its
> installation was not tested on a real server. The bridge does synchronize: it ran with a real Unity Connection 15 and
> a real Stalwart server, for one user. See [what was not tested](docs/develop.md#not-tested).
