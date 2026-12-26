# The bridge: what was and was not tested

This document is about **the bridge**, the Docker container that synchronizes the voice messages
([Set up the bridge](setup.md)). It has nothing on the pages that Cisco Apps installs.

Steps 1 to 9 of [its installation](setup.md) ran on real servers, Unity Connection 15 and Stalwart, for one user. One part
did not: restoring an email from Trash, and following what Outlook does to an email it moves. CUCM was not touched, but
the lamp it drives was watched.

Everything else on Cisco's side was tested only against `tests/bridge/fake_cuc.py`, a stand-in written from Cisco's
documents and samples. A test that passes there proves that the bridge follows this reading of the documents. It does
not prove that a real server behaves in the same way.

## Proved on real servers

- **Reading clears the lamp.** `PUT /vmrest/messages/<id>` with `<Read>` changed a message's read state. The phone's
  lamp went off, then came back when the state was restored.
- **Roles.** `Mailbox Access Delegate Account` and `Help Desk Administrator` were enough for all of this. Without the
  second, `/vmrest/users` gives 403.
- **Acting on another user** with `userobjectid`: listing, reading, fetching the recording and changing Read.
- **Message format.** The JSON listing, the detail, the form of `Attachments` and the caller's fields. The recordings
  are A-law, 8 kHz, 8 bit, and they play after conversion.
- **The synchronization, both ways.** 21 voicemails were imported without duplicates. New messages, read, unread and
  deletes all followed, on the phone and in the webmail (Bulwark).
- **Secure messages.** A message made secure with **Mark Secure** arrived as an email without recording. `Sensitivity`
  was not tested, apart from `Secure`.
- **The undelete call.** `POST /vmrest/messages/<id>?method=undelete` is not in Cisco's guide. Run by hand, it
  answered 202 and brought one unread message back from Deleted Items to the inbox, with the same `MsgId`, and the
  lamp came on again.
- **Classic Outlook replaces an email it moves.** Over IMAP, a delete or a move left a new email, with a new id, the
  same headers and read state, and no `$voicemail`. Outlook's Deleted Items is Stalwart's Trash folder. The deletes of
  step 9 passed only because the bridge took each one for a permanent delete, and then stopped following that message.
- **Finding those copies.** The search by sender found all 15 tagged emails and all 11 copies. Filters on a header, even
  `Message-ID`, find nothing on Stalwart.
- **Stalwart.** `stalwart_setup.py` with an administrator's key, and an API key with `impersonate` that reads the
  mailboxes of an Active Directory user through an Active Directory account.
- **The network and TLS.** From the container to both servers by name, with their certificates checked.
- **Docker.** The image builds, and runs one-off commands with the settings of `compose.yml`.

## Proved on a PC

Against Stalwart 1.0.1 Community, its Windows release, with its internal directory:

- Every scenario of synchronization, through JMAP, with the API key permissions of `tools/stalwart_setup.py`.
- The real bridge process from end to end, with a stand-in for Unity Connection only.
- Moves as Outlook makes them, imitated: the same message uploaded again, and the first one destroyed. No real IMAP
  client took part.
- The MTA hook, through JMAP submission (the webmail's way) and authenticated SMTP (Outlook's way, but without TLS).
- A normal user cannot reach another mailbox, and ordinary emails do not reach the hook.
- The limit of uploads per hour: a key without `unlimitedUploads` got HTTP 429 after 40 MB. The key that the tool
  creates uploaded all 80 MB.

The code was also reviewed several times, and a second reviewer tried to refute each finding. These reviews read Cisco's
documents and Stalwart's source. They do not replace a run against a real server either.

## Unity Connection: ordered by risk

“Step” is a step of [the installation](setup.md).

| # | Assumption | Basis | If wrong | How to find out |
|---|---|---|---|---|
| 1 | `EmailAddress` is on the user object | Inferred from the documented query filter. `check` printed the right address, but the fallback gave the same one there | Falls back to `alias@domain`, or use `USER_MAP` | A user whose address differs from their alias |
| 2 | An administrator can send as another user | Cisco's sample sends with that user's own password | Email to voicemail gets a 451 | Step 11 |
| 3 | `(DtmfAccessId is 1002)` works on `/vmrest/users` | Seen only on a different endpoint | "No Unity Connection user has extension 1002" | Step 11 |
| 4 | CUNI works on version 15 as in the sample | Cisco tested up to 14. Upgrades drop subscriptions, and the bridge renews daily | No instant events; the listings still work | Step 10 |
| 5 | CUNI's `mailboxId` is the user's alias | One Cisco sample, `abell` | Events are ignored until the next listing | Step 10 |
| 6 | Transcripts appear as a text attachment | One Cisco community post | No transcript in the email | Needs SpeechView |
| 7 | Paging: `@total` is honest and `pagenumber` is honored | Cisco's samples only. 21 messages fit on one page, so it was not exercised | Above 100 voice messages, a user's listing could fail or stay partial | `check` shows the count; compare it with the phone |
| 8 | `From.DtmfAccessId` holds the sender's extension | Cisco's pages spell it two ways, and the code reads both | Falls back to the caller's number, so a voice reply could go to the phone they called from | Reply to a colleague's voicemail in step 11 |
| 9 | Undelete keeps a read message read | Seen for one unread message only; Cisco's notification guide implies it | A restored read email becomes unread and the lamp comes on | Restore a read email from Trash in step 9 |
| 10 | Undelete answers 400, 404 or 410 when it cannot restore a message | Refusals never seen. The bridge lists Deleted Items first, so this takes a race. These three are tried again at the next listing | Any other answer also fails each pass, and `/health` says `degraded` until the email goes back to Trash | Logs |

## Outlook and Stalwart's search

| # | Assumption | Basis | If wrong | How to find out |
|---|---|---|---|---|
| 11 | Outlook's copy can be found within two looks, about 10 seconds, after the old email went | The search was at most 0.13 s late on a PC. The time between Outlook's two steps was never measured | A move counts as a permanent delete, and a restore is lost: the email stays and the voicemail stays deleted. A lost restore must be corrected by hand | `email of message ... is gone, look 2` in the log during a move. `MISSING_PASSES=6` gives it a minute, and also slows a delete on the phone |
| 12 | Outlook removes the old email at once | Seen on one Outlook profile: 26 emails for 26 messages, nothing left behind. Microsoft also describes a mode that only marks messages as deleted | The lamp follows only when Outlook purges, because the old email is still there | Another Outlook profile |

## Stalwart on your server

- **The source address.** Stalwart may see the bridge at the address of a Docker gateway, in 10.x. If you limit the
  allowed addresses in Stalwart (`AllowedIp`), they may not include it. If the log shows connection errors, look here
  first.
- **Display.** How the webmail and Outlook show these emails was not checked. Bulwark has no audio player in the
  message, as far as was seen: expect to download the WAV file to play it.

## Not run yet

- **The long-running service.** `mem_limit` and the health check were not exercised on a server, and the memory used
  at most was measured on Windows.
- **Unity Connection clusters and failover.** The bridge talks to one address.
- **Scale.** Tested with a handful of messages per test. The bridge does one full comparison per user per minute: fine
  for tens of users, not for thousands.
- **Behaviour over a long time**, such as Stalwart's change log expiring. This was tested only with the stand-in for the
  mailbox.
