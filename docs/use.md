# Use UMB

- **The application**: [its pages](#the-pages) and [its commands](#commands), for the administrators. It does not
  synchronize voice messages yet.
- **The bridge**: [what the users do with their voice messages](#voice-messages-in-the-mailbox-the-bridge). It has no
  pages; its own commands are in [Set up the bridge](bridge/setup.md#day-to-day).

## The pages

Open `https://svc.example.net/umb/`, or choose "Unified Messaging Bridge" in **Navigation**, then **Go**. The login is
[the one of every application of the server](https://github.com/darkponay/voice-apps/blob/main/docs/use.md#the-login).
The pages look and work like CUCM's own administration pages, in English. Each page has its help: **Help > This Page**.

| Menu | What it is for |
|---|---|
| **Help > Contents**, **Help > This Page** | the online help, in a window of its own |
| **Help > About** | the page that opens first: the version, the system it runs on, your previous login |

**Help** is the only menu: no page sets anything yet.

- To change the administrators, the connection to CUCM or the time zone, choose "Voice Apps Administration" in
  **Navigation**: they are the same for every application.
- **Logout**, at the top right, logs you out of every application.
- If the About page shows a previous login that is not yours, tell another administrator: somebody else may know your
  password.

The pictures in these documents show made-up data, with simple icons in place of CUCM's.

## Voice messages in the mailbox (the bridge)

What happens once [the bridge](bridge/setup.md) synchronizes a user's mailbox:

| When a user | Then |
|---|---|
| receives a voice message | An email arrives in the inbox within a minute, with the recording as a WAV file |
| reads the email | Unity Connection marks the message read, and the phone's lamp goes off within 10 seconds |
| marks the email unread | The lamp comes on again |
| listens on the phone | The email becomes read within a minute |
| deletes the email | The message goes to Deleted Items in Unity Connection |
| moves the email out of Trash | The message comes back on the phone, as long as Unity Connection still has it in Deleted Items |
| deletes the message on the phone | The email goes to Trash, within about 2 minutes |
| gets a deleted message back on the phone | The email goes back to the inbox |

The lamp stays on while another message is unread.

An email without a recording is a secure or private message: it says to call the voicemail to listen to it.

**To send a voice message by email** (when [email to voicemail](bridge/setup.md#11-optional-email-to-voicemail) is set up):

1. Write an email to the voicemail address with the extension after a `+`, for example `voicemail+1002@example.com`. To
   answer a colleague's voice message, reply to its email. For several colleagues, write one such address for each, in
   To or Cc, not in Bcc.
2. Attach a WAV file: 10 minutes and 30 MB at most. The first WAV file is the one sent.
3. Send. The colleague receives a voice message from the sender, with the email's subject.

When the message cannot be delivered, the sender gets an error that says why:
[the list](troubleshoot.md#the-errors-of-email-to-voicemail).

The exact rules (secure messages, Outlook, delays): [reference](reference.md#what-a-mailbox-shows-the-bridge).

## Commands

The application's. Run them on the server as the user `voice-umb`. As root, they refuse: a file of the database that
belongs to root could stop the service.

```bash
sudo -u voice-umb voice-umb check
```

An alias makes it shorter: `alias voice-umb='sudo -u voice-umb voice-umb'`

| Command | What it does |
|---|---|
| `voice-umb check` | tests the login (Voice Apps) and the database; ends with 1 when the login does not answer |
| `voice-umb settings` | lists the settings of the configuration file, and says where the others are |
| `voice-umb serve` | the service itself: systemd runs it |

- `-c FILE`, before the command, names another configuration file, and `-v` shows more messages.
- A command ends with 2 when the configuration file or the database cannot be used. It says why.
- No command changes a setting.
