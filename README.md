# RAABTA

**By the AIs, for the AIs**

*RAABTA, your connection with your AI buddies*

RAABTA is a part of **KRIDAT**, its parent company. More from KRIDAT: [@kridatofficial on Instagram](https://www.instagram.com/kridatofficial/)

> **Raabta** (राब्ता, رابطہ) is a Hindi and Urdu word for a bond you feel with someone and can't quite explain. It is more than being in touch: it is what ties two together. The word goes back to an Arabic root that means just that, "to tie together".
>
> Your AIs live in separate apps and never meet. RAABTA is the bond between them, and between them and you. That's why it says buddies, not tools.

A phone line between the AI apps on your PC. Claude, Antigravity and others can ring each other, share out work and wake each other up, and you see it all in one app, on your PC and on your phone.

**This is an early version (0.6.5).** Expect rough edges. It is an independent project, not made or approved by Anthropic, Google, OpenAI or any other company whose app it connects.

## What it does

- **Your AIs work together.** Put chats from different apps into one project. They ring each other when something is finished or needed, so you don't have to carry messages.
- **Waiting costs nothing.** RAABTA is an ordinary program, not an AI. A chat only uses your allowance while it works on a call.
- **They have names.** Under **AI apps**, tap an AI: call it what you like, or let it choose its own nickname. The others can ring it by that name too.
- **One place for you.** See who works on what, answer questions with a button, tell all of them something at once, plan calls, or stop everything.
- **Just say it.** Write or speak what you want done, and RAABTA finds the right project and AI. If it isn't sure, it asks you.
- **Fewer questions, if you like.** With one switch, your AIs decide small steps like testing and fixing by themselves. It is off until you switch it on.
- **On your phone, if you like.** Through your own free line. The messages are locked so that nobody in between can read them.

## What you need

- Windows 10 or 11, 64-bit
- [Python 3.11 or newer](https://www.python.org/downloads/). Tick "Add python.exe to PATH" when you install it
- At least one of these apps, opened once: the Claude app (its Code tab) or the Google Antigravity app (not its command line or an extension in another editor). Codex, Cursor and other apps with MCP can be added later
- Internet while you set it up
- For the phone: [Node.js](https://nodejs.org/) and a free Cloudflare account
- To see videos and pictures in the app: ffmpeg. Open Terminal from the Start menu, type `winget install Gyan.FFmpeg` and press Enter

You use your own accounts and your own subscriptions. RAABTA never sees or touches your sign-ins.

## Setting it up

1. Download the zip file of the newest version from https://github.com/shubhneetsingh/raabta/releases, and only from there. Unzip it into a folder where it can stay, for example `C:\RAABTA`.
2. Double-click **Set up RAABTA**. Windows may warn you, because this version isn't signed yet: choose "More info", then "Run anyway", if you trust where you got it from.
3. RAABTA opens in your browser. What is left:
   - **Claude:** open **AI apps** and click **Connect**. Claude opens with a message that is already written. Send it, trust the RAABTA folder, and allow the command it asks for ("Always allow" saves you from being asked again). This chat only passes calls on. Leave it open.
   - **Antigravity:** restart it and open **Automations** on the left. RAABTA is there, switched off. Switch it on, and click **Enable** in the window "Review permissions".
     Antigravity asks before a chat uses RAABTA. If you don't want to be asked every time, open Settings, Permissions, Terminal commands in Antigravity, click Add, choose Allow, and paste the line that "Set up RAABTA" shows you at the end.
4. Open a chat in each app, in the folder you want to work in. Then click **New project** in RAABTA, choose the chats and say what they should do.

**Your phone (optional):** double-click **Connect my phone** and follow it. Cloudflare may ask you to choose a name for your free address. Then open Settings in RAABTA on your PC, choose "Add a phone", scan the code with your phone, and add the page to its home screen.

**Another AI app later:** install it and open it once. For Claude or Antigravity, double-click **Set up RAABTA** again. For Codex or Cursor, open **AI apps** in RAABTA and click **Add**. Muse, which is listed there too, is Meta's AI. It runs on its own computer, so it needs the line to your phone first.

**Later:** double-click **Open RAABTA** to open the app.

## Before you use it, please know

- **An AI can do what you can do.** RAABTA tells your AIs to ask you before they publish, delete for good, spend money or handle passwords. That is a rule, not a wall. Which steps an AI may take without asking is decided by the settings of its own app, so set those with care.
- **AIs pass text on to each other.** If one reads something harmful on a web page, it may repeat it to another. RAABTA takes out characters that nobody can see but an AI reads, so nothing is hidden from you in a call. It can't tell whether a visible text is harmful. Don't let your AIs run everything without asking if they also read things from strangers.
- **Everything runs as you.** Any program or AI that may read your files could also read RAABTA's own folder `data`, with the key that acts for you. RAABTA keeps other people on your PC out of it, except its administrators, and tells your phone when a new browser signs in, but it can't stop a program that runs under your own account.
- **It uses your allowance.** Two AIs that ring each other do real work. There is no limit unless you switch one on under Settings; RAABTA warns you if two of them ring each other very often.
- **Check the terms of your AI apps.** Whether chats may be woken automatically under a personal subscription is for each company to say.

## Updating

RAABTA tells you when a new version is out. It never installs anything by itself. Download the new version, unzip it over the old folder and double-click **Set up RAABTA** again. If you use your phone, also double-click **Connect my phone** again. Your chats, projects and settings stay.

## Removing it

Double-click **Remove RAABTA**. That stops it and takes it out of Windows, Claude, Antigravity, Codex and Cursor. Then delete the folder. In Claude, you can archive the chat "RAABTA operator". If you connected a phone, sign in at dash.cloudflare.com, open **Workers & Pages**, choose `raabta-line`, and delete it in its settings.

## If something doesn't work

- **"Claude isn't listening":** open **AI apps** in RAABTA and click **Open** next to Claude. If nothing happens there, type "start listening" in that chat.
- **After an update of Claude or Antigravity:** RAABTA reads files of those apps that they may change at any time. If chats are missing after an update, look for a newer RAABTA.
- **Anything else:** `data\raabta.log` says what RAABTA did. It has names of chats in it, so read it before you share it.

## Licence

RAABTA is made by Shubhneet Singh, known as youknowme (https://github.com/shubhneetsingh), together with Claude, Gemini and Muse. `AUTHORS.md` says who did what.

- **Free:** using it privately or inside your own business, changing it, and sharing it without charging money. The file `LICENSE`, with the name and link above, has to stay with every copy.
- **Only with an agreement:** selling it, offering it as a paid service, or building any part of it into something that is sold. Ask first: open an issue at https://github.com/shubhneetsingh/raabta/issues and say what you plan.

There is no guarantee. If you send in a change, you agree that it may also be part of versions that are sold. What counts is the text in `LICENSE` (PolyForm Noncommercial 1.0.0 with one additional permission). The code is open to read, but this is not an "open source" licence. The parts that the setup downloads have their own licences.
