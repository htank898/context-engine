---
name: dot-context
description: Convert every document in a folder into Open Knowledge Format, as Markdown in a .context folder, and refresh or check that folder. Use when a folder is full of Word, Excel, PowerPoint, PDF or other files that agents cannot read well, when asked to convert such a folder to Markdown, or for a synced SharePoint or OneDrive library.
---

# The .context folder

It holds every document as Markdown in [Open Knowledge Format](https://github.com/open-knowledge-format/open-knowledge-format). The command does the work, with ordinary code and no model. Do not convert files or change anything in `.context` yourself.

    python3 -B "${CLAUDE_SKILL_DIR}/../../hooks/context-engine/parts/dot-context/scripts/context.py" FOLDER

If there is no such file, this is not installed as a plugin. Use `.claude/hooks/dot-context/scripts/context.py` in the project instead.

It needs Python 3.10 or later. The first run downloads the packages that read documents, about 250 MB, into `~/.dot-context`.

A hook does this by itself when a session starts in a project with documents. Use the command for another folder, or if there is no `.context` folder yet.

## Set it up

1. Run it with `--plan` added. This changes nothing. Tell the user how many documents it covers, and which files it takes for secrets.
2. If something should be left out, list it in a `.contextignore` file at the top of the folder, one name or path pattern per line.
3. In a folder synced by SharePoint, OneDrive or similar, the copies are kept outside it, so that they are not uploaded. Add `--share` only if the user wants them uploaded for others.
4. If `--plan` counts files that are only in the cloud, ask before adding `--download`. It can be a lot of data.
5. Run it without `--plan`. Report where to start and everything it lists under "Worth a look".

`memories` and `recursive-research` in `.context` belong to other plugins. Leave them alone.

From then on the hooks keep it current. Without them, run the same command again after files change.

## Check it

`--check` says whether every copy is current and whether anything is in `.context` that does not belong. To fix the first, run the command again. Move what does not belong next to the originals, if you made it. Otherwise ask the user.

## Undo

`--clean` removes everything the command wrote. The originals are never changed. Where the hook is on, first put a line with `*` in `.contextignore`, or the next session converts everything again.
