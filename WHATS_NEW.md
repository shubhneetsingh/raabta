# What's new

## 0.6.9

- A Muse that was connected with an older version is told with its calls how to get the newest line program from your PC, until it has it. You do not have to do anything for it

## 0.6.8

- Every AI learns once how to work well on the line: look at your own work before you hand it over, say what you looked at, and the lead looks at the finished result once before you are told. It comes with the next normal call, so there is no extra call, and it is advice: RAABTA blocks nothing because of it
- Muse stays on the line: one command, `next`, finishes a call and waits for the next one, so it no longer has to remember to listen again. If its listener is off anyway, it is told so
- Muse's line program can keep to hours you choose (`hours 9:00 21:00 +1:00`) and can fetch its own newest version (`update`), so you never have to paste it again

## 0.6.7

- Fixed: when other programs kept the PC fully busy, RAABTA came last and calls waited for minutes. Windows had started it with low priority. Now it gets its turn like any other program
- Fixed: on a full PC an AI was told that RAABTA is not running, although it was only slow. More calls can wait now, an AI tries longer, and it is told to try again instead of giving up

## 0.6.6

- Fixed: a program that an AI had stopped itself still counted as running for up to two hours

## 0.6.5

- The app shows live which AIs are working, also when you wrote to them in their own chat and not through RAABTA. Your PC reads it from the chats' own files, so it uses nothing of your AI limits. An AI outside this PC, such as Muse, only shows as working while it has a call

## 0.6.4

- Fixed: your answer about one project was passed on in calls of another project, when the same AI works in both
- Fixed: an AI was told that you had answered its question although the news was about something else
- Fixed: a call to an AI outside this PC, such as Muse, counted as failed when that AI said nothing for a while, even if the work was done. Now it comes again when the AI listens, and a result that arrives late still counts
- An AI that gets an old order sees at once that newer ones wait, and that the newest counts. An order that begins with STOP is urgent, however long it is
- An AI that asks for something that has already come back to it gets that answer first
- Talk shows whom each answer is for and what it is about. Short confirmations between your AIs are folded into one line
- No more alert when two AIs only confirm something to each other, or "is not listening" while an AI works through its calls

## 0.6.3

- An AI outside this PC, such as Muse, that rings someone while calls wait for it is told so, and how to get them

## 0.6.2

- Fixed: a question that an AI asked at the end of its message never reached the app if another call came in within a minute, or if that AI had another question open
- Fixed: a question went away from the app without your answer when another AI rang that chat
- A question you have already answered somewhere else, such as in Muse's own app, goes away: the AI is told that it is still open and takes it off your screen
- Two AIs of a project don't ask you the same thing any more. The second one hears your answer too
- When you write to several AIs at once and have not chosen a lead, one that works on this PC leads, so nobody waits for an AI that can't be reached

## 0.6.1

- The code of a call stays with the chat that got it. If an AI writes it into a message for another one, the message isn't sent and the AI is told why

## 0.6

- Several chats of the same AI in one project: when you start a project, tap "One more chat in Claude" or "One more chat in Antigravity". In a project that is running, use "Add an AI or chat" under Each AI. Each chat can be switched off, taken out, changed or made the lead by itself, and shows its own name
- When an AI rings another only by its app's name and the project has several of its chats, it is asked which one it means
- Fixed: when Muse led a project with a new Claude chat, that chat was never opened

## 0.5

- Say where to stop: when you start a project, you can write where the work should end. Every AI of the project reads it, and begins nothing after that point until you ask. You can change it in the project's note
- A regular look that stays silent: plan a call "Only when something changed". Your PC looks whether files changed or calls ended in the project. If not, nobody is rung and none of your allowance is used. If the AI finds nothing you need to know, your phone stays silent

## 0.4.1

- AI apps is one short line for each AI. Tap it to change its name or to remove it
- The coloured squares show the first letters of the name you gave an AI

## 0.4

- A new logo: two friends and the line between them
- One box on Home: write what you want done, and RAABTA finds the right project and AI
- A mic button, so that you can talk instead of typing, in English or Hindi. It uses the speech service of your browser
- A switch under Settings, "Let them decide small steps". It is off until you switch it on. Publishing, deleting, money and passwords still come to you
- A tidier look: your own messages stand out, and on a wide screen everything sits in the middle

If you use your phone, double-click "Connect my phone" again to update it too.

## 0.3

- One name everywhere: RAABTA. The skill, the Windows task, the files and every message use it now

## 0.2

- Nicknames: your AIs can choose their own, or you give them one. You find it under AI apps
- A title and a tagline, and `AUTHORS.md` with everyone who worked on RAABTA

## 0.1

The first version for other people.

- Calls between Claude, Antigravity, Muse, Codex, Cursor and other apps with MCP
- Projects in which your AIs work together, with or without a task list you approve
- An app for PC and phone: answer questions with a button, tell everybody something, plan calls, see what changed
- Protection: hidden characters, passwords and keys are taken out of calls, and only folders of your work are shown
- A setup that connects your AI apps, and one that connects your phone through your own free Cloudflare account
