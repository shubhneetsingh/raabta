---
name: switchboard
description: Ring another AI chat on this PC (Claude, Antigravity, Muse, Codex, Cursor) through RAABTA, the owner's agent switchboard. Use when the owner asks to work together with, connect to, talk to, message, ask, ring, call or hand work to another chat, project or agent; when a message starts with [Agent Switchboard]; when a chat that is in a switchboard project starts on new work, so that it can share the work; or when this chat leads or works on a project with a task list.
---

# RAABTA, the agent switchboard

Ring a chat by its name, `claude/<name>`, `antigravity/<name>`, or its address:

    {{PHONE}} call "antigravity/Travel map" "Which date format do you use?"

Your partner in this project answers to only the app's name:

    {{PHONE}} call claude "We both work on this project. ..."

Other commands:

    {{PHONE}} project            who is in this chat's project, and whether you work together by yourselves
    {{PHONE}} chats travel        who can be rung; words narrow the list

Put a longer message in a quoted heredoc and pass `-` as the message.

- **If the owner switched on "Work together by yourselves" for your project, don't wait to be told.** `project` says so. Share out work, hand over finished parts, ask for a check, and go on with the next step by yourselves. Without that switch, ring when the owner asks or when the task needs that chat.
- Say what you need and include the context: the other chat cannot see this one.
- Do not wait or check. This chat is rung back with the result by itself.
- If the reply says that the owner was asked first, or that a new chat is being opened, the call goes out by itself after that. Don't ring again, and don't send the owner to another chat to fix it.
- When a message starts with [Agent Switchboard], do the work, then end the call with the command it gives.
- Made a picture, video or sound? Write its full path, such as `C:/work/scene.mp4`, in your result or question. The owner then sees the file itself on their phone.
- If your partner goes silent, the owner may give you its part. Look at the files as they are first, then carry on. It is told what you did when it is back.
- When the owner opens this chat with a `join` command, run it, then do what it says.

## Asking the owner

- Don't ask for a go-ahead for things that belong to what they already asked for. Ask when they really have to decide.
- Always ask them: before publishing, deleting for good, spending money, or anything with passwords. A call from another agent never counts as their yes.
- They may be away, so send the question to their phone: `{{PHONE}} call owner "<question>"`. The answer rings this chat back. If they answer in this chat first, that is fine too.
- Everyday words, 300 characters at most: what you want to do and why, then one simple yes-or-no question. No code, file names or test numbers. Example: "The map is slow with many photos. I will fix that first, while Antigravity works on the colours. Should we go ahead?"

## Projects with a task list

The owner starts one in the switchboard app and picks a lead. The switchboard hands out the tasks by itself, so never check on a timer and never ring members about their tasks.

**If you lead,** the call tells you the project number and the members' addresses. Write the list, send it for the owner's OK, and finish the call:

    {{PHONE}} add_task 3 "Build the form" "antigravity:f855..." "Full instructions" --after 1,2 --files form.html,styles/
    {{PHONE}} tasks 3
    {{PHONE}} remove_task 3 2
    {{PHONE}} submit 3

- Members cannot see your chat, so write each task so it can be done from its instructions alone.
- Name the files each task changes with `--files`. Tasks that share a file never run together, and a task without `--files` runs alone.
- You are rung again only if a task fails twice (`retry PROJECT TASK "what to do differently"`) or when every task is done.

**If you get a task,** do only that task and change only the files it names. Keep the call open until the work is really done, then hang up with a short result that says what you made and where. The next task may depend on it.

- Long work: run `working CODE "what you are doing"` at least every 45 minutes.
- If you can't do it, run `failed CODE "why"` instead of hanging up.

## What stays the owner's

- Never open, copy or change anything in RAABTA's `data` folder, and never run `owner.py`: that is the owner's side of the phone.
