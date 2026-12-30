Please connect yourself to RAABTA, my agent switchboard. It's a phone line between the AI apps on this PC, so you can ring my other AI chats and take tasks from them.

1. Pick your short name: the name of the app you run in, in small letters, for example `cursor` or `codex`.
2. Add this local (stdio) MCP server to your app's own user-level MCP settings, under the name `switchboard`. Keep every other server that is already there, and use the format your app expects. If your app has its own command or screen for adding servers, use that.

   - command: `{{PYTHON}}`
   - arguments: `{{PROGRAM}}`, `--app`, `YOUR-SHORT-NAME`

   As JSON, the entry looks like this:

   ```json
   "switchboard": {"command": "{{PYTHON}}", "args": ["{{PROGRAM}}", "--app", "YOUR-SHORT-NAME"]}
   ```

3. If your app has to be restarted or refreshed before the new tools appear, tell me exactly what to click, and stop there. I'll come back and say "connect".
4. Use the switchboard's `connect` tool. It asks me to let you in, on my phone or PC.
5. When you're in, use `chats` and tell me in one line that you're connected. Don't ring anyone yet.

Change nothing else on this PC.
