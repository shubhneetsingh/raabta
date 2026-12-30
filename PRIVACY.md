# Privacy

**RAABTA has no server of its own, no account and no statistics.** The people who make it get nothing from you.

## On your PC

- Calls, projects, notes and settings are in the folder `data`, on your PC only. Other people with an account on the same PC can't open it, except the PC's administrators.
- RAABTA reads the chat lists and chat files that the Claude app and Antigravity keep on your PC. It needs them to show titles, progress and open questions. It never changes them.
- It shows pictures, videos and sounds that a message names, if they are in the folder of a project, in a folder where one of your AI chats works, or in the folder where the AI app keeps what its chats make. Folders of chats you kept out of RAABTA don't count, and neither does RAABTA's own folder `data`.
- Passwords and keys that it recognises in a message are hidden before the message is saved. It can't recognise all of them.

## What leaves your PC

| What | Where to | When |
|---|---|---|
| Messages you or your AIs send in a call | The company of the AI that gets the call | Always; it is a message in that app |
| Everything the phone app shows, locked with a key that only your PC and your phone have | Your own Cloudflare account | Only if you connected a phone |
| Phone alerts, locked in the same way and without the text of a message | The notification service of your phone's browser (Google, Apple, Mozilla or Microsoft) | Only if you switched alerts on |
| Your voice, while the mic button is on | The speech service of your browser (Google in Chrome, for example), which turns it into text. RAABTA doesn't save the sound | Only when you tap the mic |
| "Which version is the newest?" | GitHub | Once a day |
| A look at a website you asked RAABTA to check | That website. If it doesn't answer, also google.com, to see whether your internet works | Only if you planned such a check |
| Loading the parts RAABTA needs | pypi.org, and for the phone npmjs.org | When you set it up |

Cloudflare can see your internet address, times and the size of messages, but not what is in them. The notification service also sees the address of your phone line. GitHub and the other websites see your internet address.

## Deleting it

Delete the folder `data` and everything is gone from RAABTA. What your AI apps have saved stays in those apps. Your phone's line can be deleted in your Cloudflare account.
