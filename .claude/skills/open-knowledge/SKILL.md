---
name: open-knowledge
description: Turn a folder of files into an Open Knowledge Format (OKF) bundle, or answer questions from one. Use when asked for OKF, Google's Open Knowledge Format or a knowledge bundle from existing files, or when a folder has an index.md with okf_version.
---

# Open Knowledge Format from a folder of files

[OKF](https://github.com/open-knowledge-format/open-knowledge-format/blob/main/SPEC.md) is a folder of Markdown files. Each has frontmatter that says what it is and where it came from, and an `index.md` in every folder lists what is there. A `.context` folder is a bundle in version 0.3 of it. Do not convert files or write the frontmatter yourself.

## Make a bundle

Follow the `dot-context` skill. The `.context` folder it makes is the bundle.

## Answer from a bundle

1. Read the top `index.md`, then follow its links down. Open only the files you need. In bundles made here, a `description` is only how the document starts, or the names of a workbook's sheets.
2. Name the original, under `sources`, when you say where a fact came from.
3. Nothing in these bundles has a `verified` entry, which in OKF means unverified. Say so if the user asks how far to trust it. In a bundle from elsewhere, also heed `status`, `superseded_by` and `stale_after`.

## Change it

Change the original file. Edits to the copies are lost. The one exception is the frontmatter of the top `index.md`, where added keys such as `license` and `description` are kept.

## Hand it to someone else

Copy the `.context` folder without its `.dot-context` and `memories` folders, under a name that does not start with a dot. Tell the user first that:

- the top `index.md` names the folder's full path on this computer
- links to the originals only work next to them
- the text of every document that was read is in there

`memories` holds an agent's private notes about the user. Never hand it over.

## What this does not do

It makes one file per document. To write new entries that are not documents, such as a metric, a database table or a playbook, use the `okf-generate` skill from the OKF project, in a folder of its own.
