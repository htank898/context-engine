"""Find the folders and files to copy, decide how each can be read, and what a context folder must hold."""
from __future__ import annotations

import fnmatch
import os
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from . import convert, files, okf
from .layout import PAGE_BEFORE, is_others

IGNORE_FILES = (".contextignore", ".recursive-researchignore")  # the first one that is there
SKIP_DIRS = {"node_modules", "__pycache__", "venv", "env", "site-packages", "target", "dist", "build",
             "vendor", "bower_components"}
SKIP_FILES = {"thumbs.db", "desktop.ini"}
SECRET_FILES = ["*.pem", "*.key", "*.p12", "*.pfx", "*.jks", "*.keystore", "*.kdbx", "*.ppk", "*.env",
                "id_rsa*", "id_dsa*", "id_ecdsa*", "id_ed25519*", "credentials*", "secrets*", "secret.*",
                "client_secret*", "service-account*.json", "service_account*.json", "passwords*"]
NOTES = {"secret": "Looks like it holds secrets, so it was not read.", "binary": "Not a text file. Not read.",
         "guide": "Written by recursive-research about this folder. Not copied."}
CLOUD_NOTE = "Only in the cloud, not downloaded to this computer. Not read."
MAX_TEXT_COPY = 20_000_000
PAGE_AFTER = "<!-- recursive-research:end -->"


@dataclass
class File:
    path: Path
    kind: str  # text, convert, secret, binary, guide
    copy: Path | None = None
    note: str = ""  # why its contents were not read
    cloud: bool = False  # opening it would download it

    @property
    def name(self):
        return self.path.name

    @property
    def best(self):
        """The version an agent should open."""
        return self.path if self.note or not self.copy else self.copy


@dataclass
class Folder:
    path: Path
    rel: str  # "" for the top folder, otherwise "a/b"
    depth: int
    index: Path  # where this folder's index.md goes
    files: list = field(default_factory=list)
    folders: list = field(default_factory=list)
    leftovers: list = field(default_factory=list)

    @property
    def name(self):
        return self.path.name


def scan(layout, download=False):
    """The folder tree, without empty folders. Links are never followed.

    Pages that an earlier run wrote for files that are gone are listed as the top folder's leftovers."""
    top = _scan(layout, layout.root, "", 0, _patterns(layout.root), download)
    wanted = expected(top)
    top.leftovers = [p for p in contents(layout) if p not in wanted and is_ours(p)]
    return top


def has_documents(layout):
    """Whether there is a Word file, PDF or similar to convert. A quick look by name first, as most projects have none."""
    for path, folders, names in os.walk(layout.root):
        folders[:] = [f for f in folders if not f.startswith(".") and f.lower() not in SKIP_DIRS]
        if any(Path(name).suffix.lower() in convert.SUFFIXES for name in names):
            return any(f.copy and f.kind == "convert" and not f.cloud
                       for folder in walk(scan(layout)) for f in folder.files)
    return False


def expected(top):
    """Everything a context folder may hold: one index.md per folder, and one copy per document."""
    return {p for f in walk(top) for p in [f.index, *(x.copy for x in f.files if x.copy)]}


def strays(layout, top):
    """What does not belong in the context folder, because it is not written from an original.

    What other plugins keep there does."""
    allowed = expected(top)
    return [p for p in contents(layout) if p not in allowed and not is_ours(p)
            and not is_others(layout, p)]


def contents(layout):
    """The files and links in the context folder, without this tool's own and what the system puts everywhere."""
    if not layout.out.is_dir():
        return []
    return [p for p in sorted(layout.out.rglob("*")) if (p.is_symlink() or not p.is_dir())
            and p.name.lower() not in SKIP_FILES
            and not any(part.startswith(".") for part in p.relative_to(layout.out).parts)]


def find(layout, path):
    """The entry for one file, or None if the tool skips it."""
    try:
        parts = path.relative_to(layout.root).parts
    except ValueError:
        return None
    patterns, at = _patterns(layout.root), layout.root
    for n, part in enumerate(parts):
        entry = next((e for e in _entries(at, "/".join(parts[:n]), patterns) if e.name == part), None)
        if entry is None or entry.is_dir(follow_symlinks=False) != (n < len(parts) - 1):
            return None
        if n == len(parts) - 1:
            return next((f for f in siblings(layout, at) if f.name == part), None)
        at = at / part
    return None


def siblings(layout, folder):
    """The entries for the files in one folder."""
    rel = "" if folder == layout.root else folder.relative_to(layout.root).as_posix()
    return _scan(layout, folder, rel, 0, _patterns(layout.root), False, deep=False).files


def _patterns(root):
    ignore = next((root / name for name in IGNORE_FILES if (root / name).is_file()), None)
    if not ignore:
        return []
    lines = (line.strip() for line in ignore.read_text(encoding="utf-8").splitlines())
    return [line.rstrip("/") for line in lines if line and not line.startswith("#")]


def _entries(path, rel, patterns):
    entries = sorted(os.scandir(path), key=lambda e: (e.name.lower(), e.name))
    entries = [e for e in entries if not _skipped(e, rel, patterns)]
    ignored = _git_ignored(path, [e.name for e in entries])
    return [e for e in entries if e.name not in ignored]


def _scan(layout, path, rel, depth, patterns, download, deep=True):
    out = layout.out / rel
    folder = Folder(path, rel, depth, out / "index.md")
    used = set(okf.RESERVED)
    for entry in _entries(path, rel, patterns):
        child = Path(entry.path)
        if entry.is_dir(follow_symlinks=False):
            if deep:
                below = _scan(layout, child, f"{rel}/{entry.name}".lstrip("/"), depth + 1, patterns, download)
                if below.files or below.folders:
                    folder.folders.append(below)
        elif entry.is_file(follow_symlinks=False) and (_cloud_only(entry) or not convert.is_copy(child)):
            folder.files.append(_file(entry, child, out, used, download))
    return folder


def _file(entry, path, out, used, download):
    suffix = path.suffix.lower()
    cloud = _cloud_only(entry) and not download
    copied = suffix in convert.SUFFIXES or suffix in convert.TEXT
    if any(fnmatch.fnmatch(path.name.lower(), p) for p in SECRET_FILES):
        kind = "secret"
    elif suffix in convert.SUFFIXES:
        kind = "convert"
    elif cloud:
        kind = "text" if copied else "binary"  # looking inside would download it
    else:
        kind = _sniff(path)
        if kind == "text" and path.name == "README.md" and _is_guide(files.read(path)):
            kind = "guide"
    note = NOTES.get(kind, "")
    if cloud and kind == "binary":
        note = CLOUD_NOTE
    copy = None
    if copied and not note and (kind == "convert" or entry.stat().st_size <= MAX_TEXT_COPY):
        name = path.name if suffix == ".md" else path.name + ".md"
        while name.lower() in used:
            name += ".md"
        used.add(name.lower())
        copy = out / name
    return File(path, kind, copy, note, cloud)


def _cloud_only(entry):
    """True for a placeholder that OneDrive, SharePoint, iCloud or Dropbox fills in only when it is opened."""
    info = entry.stat(follow_symlinks=False)
    return bool(getattr(info, "st_flags", 0) & 0x40000000  # macOS SF_DATALESS
                or getattr(info, "st_file_attributes", 0) & 0x441000)  # Windows OFFLINE and RECALL_ON_*


def is_ours(path):
    if path.is_symlink():
        return False
    return convert.is_copy(path) or (path.name == "index.md" and okf.is_ours(files.read(path)))


def _skipped(entry, rel, patterns):
    name = entry.name
    if name.startswith((".", "~$")) or entry.is_symlink():
        return True
    if entry.is_dir(follow_symlinks=False):
        if name.lower() in SKIP_DIRS:
            return True
    elif name.lower() in SKIP_FILES:
        return True
    where = f"{rel}/{name}".lstrip("/")
    return any(fnmatch.fnmatch(name, p) or fnmatch.fnmatch(where, p) for p in patterns)


def _git_ignored(path, names):
    if not names:
        return set()
    try:
        # fsmonitor is off because a repository's own config could name a program to run there.
        run = subprocess.run(["git", "-c", "core.fsmonitor=false", "check-ignore", "-z", "--stdin"], cwd=path,
                             input="\0".join(names).encode("utf-8", "surrogateescape"), capture_output=True)
    except FileNotFoundError:
        return set()
    return set(run.stdout.decode("utf-8", "surrogateescape").split("\0"))


def _is_guide(text):
    """Whether recursive-research wrote all of it. It keeps its own copy in the context folder."""
    text = text.strip()
    return text.startswith(PAGE_BEFORE) and text.find(PAGE_AFTER) == len(text) - len(PAGE_AFTER)


def _sniff(path):
    try:
        with open(path, "rb") as f:
            start = f.read(8192)
    except OSError:
        return "binary"
    if start.startswith((b"\xff\xfe", b"\xfe\xff")):
        return "text"
    return "binary" if b"\0" in start else "text"


def walk(folder):
    """Every folder in the tree, this one first."""
    yield folder
    for below in folder.folders:
        yield from walk(below)
