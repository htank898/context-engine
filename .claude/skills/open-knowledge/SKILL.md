---
name: open-knowledge
description: Convert every document in a folder into Open Knowledge Format (OKF), as Markdown in a .context folder, refresh or check that folder, or answer questions from one. Use when a folder is full of Word, Excel, PowerPoint, PDF or other files that agents cannot read well, when asked to convert such a folder to Markdown, for a synced SharePoint or OneDrive library, when asked for OKF, Google's Open Knowledge Format or a knowledge bundle from existing files, or when a folder has an index.md with okf_version.
---

# The .context folder

It holds every document in a folder as Markdown in [Open Knowledge Format](https://github.com/open-knowledge-format/open-knowledge-format/blob/main/SPEC.md), version 0.3. Each file has frontmatter that says what it is and where it came from, and an `index.md` in every folder lists what is there. In that format, such a folder is called a bundle.

The command does the work, with ordinary code and no model. Do not convert files, write frontmatter or change anything in `.context` yourself.

    python3 -B "${CLAUDE_SKILL_DIR}/../../hooks/context-engine/parts/open-knowledge/scripts/context.py" FOLDER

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

## Answer from it

1. Read the top `index.md`, then follow its links down. Open only the files you need. A `description` is only how the document starts, or the names of a workbook's sheets.
2. Name the original, under `sources`, when you say where a fact came from.
3. Nothing in a bundle made here has a `verified` entry, which means unverified. Say so if the user asks how far to trust it. In a bundle from elsewhere, also heed `status`, `superseded_by` and `stale_after`.

## Change it

Change the original file. Edits to the copies are lost. The one exception is the frontmatter of the top `index.md`, where added keys such as `license` and `description` are kept.

## Check it

`--check` says whether every copy is current and whether anything is in `.context` that does not belong. To fix the first, run the command again. Move what does not belong next to the originals, if you made it. Otherwise ask the user.

## Hand it to someone else

Copy the `.context` folder without its `.dot-context` and `memories` folders, under a name that does not start with a dot. Tell the user first that:

- the top `index.md` names the folder's full path on this computer
- links to the originals only work next to them
- the text of every document that was read is in there

`memories` holds an agent's private notes about the user. Never hand it over.

## Undo

`--clean` removes everything the command wrote. The originals are never changed. Where the hook is on, first put a line with `*` in `.contextignore`, or the next session converts everything again.

## What this does not do

It makes one file per document. To write new entries that are not documents, such as a metric, a database table or a playbook, use the `okf-generate` skill from the OKF project, in a folder of its own.
