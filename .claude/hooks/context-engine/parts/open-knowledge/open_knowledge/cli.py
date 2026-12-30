"""open-knowledge: convert every document in a folder into Open Knowledge Format, in a .context folder. Calls no model."""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import convert, files, layout, okf, tree

JOBS = 4


class Stale(Exception):
    """Raised by --check when a page would change."""


class Run:
    def __init__(self, where, check=False, download=False):
        self.where, self.root, self.check, self.download = where, where.root, check, download
        self.state_path = where.state / "cache.json"
        self.state = {"unreadable": {}, "seen": {}}
        if self.state_path.is_file():
            self.state.update(json.loads(files.read(self.state_path)))
        self.seen, self.warnings, self.stale = {}, [], []
        self.lock = threading.Lock()

    def go(self):
        top = tree.scan(self.where, self.download)
        if self.state["seen"] and not (top.files or top.folders):
            raise ValueError(f"{self.root} is empty now. If it is a synced folder, check that it is connected.")
        for path in top.leftovers:
            if self.check:
                self.stale.append(f"{path.relative_to(self.where.out)} is left over from a file that is gone")
            else:
                path.unlink()
                _remove_empty(path.parent, self.where.out)
        folders = list(tree.walk(top))
        copied = [f for folder in folders for f in folder.files if f.copy]
        with ThreadPoolExecutor(JOBS) as pool:
            list(pool.map(self.attempt, copied))
        if not self.stale:
            for folder in folders:
                self.index(folder)
        if not self.check:
            self.state = {"seen": self.seen, "unreadable": {self.rel(f.path): f.note for f in copied if f.note}}
            self.save()
        self.strays = [str(p.relative_to(self.where.out)) for p in tree.strays(self.where, top)]
        return folders

    def rel(self, path):
        return path.relative_to(self.root).as_posix()

    def attempt(self, file):
        try:
            self.copy(file)
        except Stale as e:
            with self.lock:
                self.stale.append(f"{self.rel(file.path)}: {e}")

    def copy(self, file):
        """Bring one copy up to date. A file that cannot be copied gets a note that says why."""
        rel = self.rel(file.path)
        source = self.digest(file)
        if source is None:
            file.note = tree.CLOUD_NOTE
            if file.copy.is_file() and not self.check:
                file.copy.unlink()  # it shows an older version
            return
        # An edit to a copy is a mistake that would mislead the next reader, so it is undone.
        if not convert.is_current(file.copy, source) or convert.is_edited(file.copy):
            if file.cloud:  # its contents are known, but the copy is gone
                file.note = tree.CLOUD_NOTE
                return
            if self.check:
                if rel not in self.state["unreadable"]:
                    raise Stale("has no current Markdown copy")
                file.note = self.state["unreadable"][rel]
                return
            try:
                convert.write_copy(file.path, file.copy, source)
            except convert.ConvertError as e:
                file.note = f"Not read. The file {e}."
                file.copy.unlink(missing_ok=True)
                with self.lock:
                    self.warnings.append(f"{rel}: {e}")
                return
        text = okf.concept(file)
        if files.read(file.copy) != text:
            if self.check:
                raise Stale("the frontmatter of its copy is wrong")
            files.write(file.copy, text)

    def digest(self, file):
        """The file's digest, worked out again only if its size or time changed. None if that would download it."""
        rel, info = self.rel(file.path), file.path.stat()
        stamp = [info.st_size, info.st_mtime_ns]
        old = self.state["seen"].get(rel)
        if old and old[:2] == stamp:
            value = old[2]
        elif file.cloud:
            return None
        else:
            value = files.file_digest(file.path)
        with self.lock:
            self.seen[rel] = [*stamp, value]
        return value

    def index(self, folder):
        path, top = folder.index, folder.depth == 0
        if path.is_symlink():
            self.warnings.append(f"{path.relative_to(self.where.out)}: is a link, so it was left alone")
            return
        text = (okf.bundle(folder) if top else "") + okf.index(folder, str(self.root) if top else "")
        if path.is_file() and files.read(path) == text:
            return
        if self.check:
            self.stale.append(f"{path.relative_to(self.where.out)} is out of date")
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        files.write(path, text)

    def save(self):
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        if self.where.out.parent != self.root:
            files.write(self.where.state / "source", str(self.root))
        files.write(self.state_path, json.dumps(self.state, ensure_ascii=False, indent=1, sort_keys=True) + "\n")


def _remove_empty(folder, top):
    while folder != top and not any(folder.iterdir()):
        folder.rmdir()
        folder = folder.parent


def build(where, download):
    run = Run(where, download=download)
    folders = run.go()
    copies = sum(bool(f.copy and not f.note) for folder in folders for f in folder.files)
    print(f"{copies} documents in {len(folders)} folders have a current Markdown copy. {describe(where)} "
          f"Start at {where.start}")
    if run.warnings:
        print("\nWorth a look:\n" + "\n".join(f"  {w}" for w in sorted(run.warnings)))
    if run.strays:
        print(f"\nNot part of {where.out}, and left alone:\n" + "\n".join(f"  {s}" for s in run.strays))
    return 0


def check(where):
    if not layout.existing(where.root):
        print("There is no context folder yet.")
        return 1
    run = Run(where, check=True)
    run.go()
    problems = run.stale + [f"{s} does not belong in the context folder" for s in run.strays]
    print("\n".join([*problems, "Not in order." if problems else "Up to date, and structured correctly."]))
    return 1 if problems else 0


def only(where, path):
    file = tree.find(where, path)
    if not file or not file.copy:
        raise ValueError(f"{path} is not a document this tool copies")
    file.cloud = False  # someone is opening it now, so it may be downloaded
    run = Run(where)
    run.copy(file)
    if file.note:
        print(file.note)
    return 1 if file.note else 0


def plan(where, download):
    folders = list(tree.walk(tree.scan(where, download)))
    every = [f for folder in folders for f in folder.files]
    copied = [f for f in every if f.copy]
    print(f"{len(copied)} documents to copy into Markdown, in {len(folders)} folders. "
          f"{len(every) - len(copied)} other files to list by name.")
    print(describe(where))
    cloud = sum(f.cloud for f in every)
    if cloud:
        print(f"{cloud} files are only in the cloud. They are listed but not read, unless you add --download.")
    secret = [f for f in every if f.kind == "secret"]
    if secret:
        print("Not read, because they look like secrets:")
        print("\n".join(f"  {f.path.relative_to(where.root)}" for f in secret))
    return 0


def describe(where):
    service = layout.sync_service(where.root)
    if service and where.out.parent != where.root:
        return f"The context folder is {where.out}. It is outside this folder, so {service} does not upload it."
    return f"The context folder is {where.out}." + (f" {service} uploads it with the rest." if service else "")


def clean(where):
    """Remove everything this tool wrote. What people put in the context folder stays."""
    layout.take_over(where)
    top = tree.scan(where)
    for path in [*tree.expected(top), *top.leftovers]:
        if path.is_file() and tree.is_ours(path):
            path.unlink()
    shutil.rmtree(where.state, ignore_errors=True)
    if where.out.is_dir():
        for folder in sorted((p for p in where.out.rglob("*") if p.is_dir() and not p.is_symlink()), reverse=True):
            if not any(folder.iterdir()):
                folder.rmdir()
        if any(where.out.iterdir()):
            print(f"kept {where.out}, which holds files this tool did not write")
        else:
            where.out.rmdir()
    layout.forget(where)
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="open-knowledge", description=__doc__)
    parser.add_argument("folder", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--plan", action="store_true", help="show what a run would cover, and change nothing")
    mode.add_argument("--check", action="store_true",
                      help="exit with 1 if the context folder is out of date or not structured correctly")
    mode.add_argument("--clean", action="store_true", help="remove everything this tool wrote")
    mode.add_argument("--only", type=Path, metavar="FILE", help="bring the copy of one file up to date")
    parser.add_argument("--share", action="store_true",
                        help="keep .context inside a synced folder, so that it is uploaded and shared too")
    parser.add_argument("--download", action="store_true", help="also read files that are only in the cloud")
    args = parser.parse_args(argv)
    root = args.folder.expanduser().resolve()
    if not root.is_dir():
        parser.error(f"{args.folder} is not a folder")
    if root in (Path(root.anchor), Path.home()):
        parser.error("choose a folder inside your home folder, not all of it")
    try:
        where = layout.choose(root, args.share)
        if args.plan:
            return plan(where, args.download)
        if args.check:
            return check(where)
        if args.only:
            return only(where, args.only.expanduser().absolute())
        if args.clean:
            return clean(where)
        layout.take_over(where)
        with files.lock(where.state):
            layout.remember(where)
            return build(where, args.download)
    except (layout.LayoutError, files.Busy, OSError, ValueError) as e:
        print(f"Stopped: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
