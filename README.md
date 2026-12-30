# context-engine

A `.claude` folder that keeps a project's context current and readable for Claude. Start a project from this template, or copy `.claude` into one you have. There is nothing to install.

| Part | What it does by itself |
| --- | --- |
| guard | Keeps a hash of every file, says what changed, and blocks skills until you approve them |
| open-knowledge | Copies Word, Excel, PowerPoint, PDF and text files into `.context` as Markdown |
| recursive-research | Describes every folder, and redoes only what changed and the folders above it |
| agent-memory | Reminds Claude of what it learned about you and the project |

## Start

You need Claude Code 2.1.295 or later, signed in, and Python 3.10 or later as `python3`, on macOS or Linux. Without `python3`, the hooks block most of what Claude does.

1. Choose **Use this template** on GitHub and clone the result. Or copy `.claude` into your project. If it has a `.claude/settings.json` already, add what is under `"hooks"` and `"permissions"` here to it.
2. Open the folder in Claude Code and type `/guard all approve`. Skills are blocked until you do, including the ones in here and the ones you already have.
3. Add your files, in any layout. The first session with documents downloads about 250 MB of packages that read them, once per computer.
4. To have the folders described, ask Claude to run recursive-research on the project. That sends text from your files to Claude and uses your account, so the first run is yours to start. After that it stays up to date by itself.

Then replace this README with your own.

## What you get

    .claude/
      settings.json          when the hooks run
      context-engine.json    your settings
      hooks/context-engine/  the four parts, and run.py, which runs them in order
      skills/                how Claude uses them
    .context/                made by the hooks. Claude starts reading at index.md
      memories/              Claude's notes about you and the project. Git skips these
      recursive-research/    the description of each folder

`.context` is in `.gitignore`, because it is made again from your files. If you copied only `.claude`, add it to yours.

## Settings

Everything is optional. Put it in `.claude/context-engine.json`, or in `~/.claude/context-engine.json` for all your projects:

    {
      "off": ["agent-memory"],
      "guard": { "files": ["AGENTS.md"] },
      "recursive-research": { "model": "haiku", "auto": true }
    }

`off` turns parts off, and `files` lists files that also need your approval. To put a folder on guard, type `/guard` and its name. Add `approve` or `deny` to decide about it, and `/unguard` takes it off again. guard can be turned off only in the file in your home folder, so that a project you download can't do it. To leave documents out of `.context`, list them in a `.contextignore` file.

[More about each part](https://github.com/htank898/context-engineering-tools/tree/main/context-engine)

## Update

This copy does not update itself. Replace `.claude/hooks/context-engine` and the six folders in `.claude/skills` with newer ones, and approve them again. If there is a `dot-context` folder in `.claude/skills`, delete it. It is now `open-knowledge`, and carries on with the copies you have.
