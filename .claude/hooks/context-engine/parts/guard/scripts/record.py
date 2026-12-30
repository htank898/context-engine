"""Keeps a hash of every file in the project, and a revision number that says when each one last changed.

The format is in the README, because other tools read it."""
import contextlib
import hashlib
import json
import os
import pathlib
import stat
import time
import uuid

import skills

LEFT_OUT = skills.IGNORED_FOLDERS | skills.DEPENDENCIES
LARGE = 100 * 1024 * 1024
SECONDS = 20  # then the rest is left for the next time
ONLINE_ONLY = 0x400000 | 0x1000  # Windows: reading the file would download it
DATALESS = 0x40000000  # the same on a Mac


class Unfinished(Exception):
    """The project was not looked through in time. What was hashed so far is kept, and what changed is told later."""


def path_for(project):
    key = hashlib.sha256(os.path.realpath(project).encode("utf-8", "surrogateescape")).hexdigest()[:16]
    return skills.config() / "guard/projects" / f"{key}.json"


def load(project):
    try:
        state = json.loads(path_for(project).read_text(encoding="utf-8"))
        if state["version"] == 1 and all(k in state for k in ("id", "revision", "updated", "files", "removed")):
            return state
    except (FileNotFoundError, ValueError, KeyError, TypeError):
        pass
    return {"version": 1, "project": os.path.realpath(project), "id": uuid.uuid4().hex, "updated": 0, "revision": 0, "files": {}, "removed": {}}


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(f".{os.getpid()}")
    part.write_text(json.dumps(value), encoding="utf-8")
    part.replace(path)


@contextlib.contextmanager
def locked(project):
    """Two sessions in one project take turns. Windows has no fcntl, so there the last one wins."""
    path = path_for(project).with_suffix(".lock")
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w") as f:
        with contextlib.suppress(ImportError):
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX)
        yield


def look(path, before):
    """{hash, stat} of one file, read only if it is different from before."""
    info = os.lstat(path)
    if stat.S_ISLNK(info.st_mode):
        return {"hash": "link to " + os.readlink(path)}
    if not stat.S_ISREG(info.st_mode):
        return None
    seen = [info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_ino]
    if before and before.get("stat") == seen:
        return {"hash": before["hash"], "stat": seen}
    unread = f"{info.st_size} bytes, modified {info.st_mtime_ns}"
    away = getattr(info, "st_file_attributes", 0) & ONLINE_ONLY or getattr(info, "st_flags", 0) & DATALESS
    if away or info.st_size > LARGE:
        same = before and before.get("stat", [])[:2] == seen[:2]  # moved out to the cloud, not changed
        return {"hash": before["hash"] if same else unread, "stat": seen}
    try:
        return {"hash": skills.digest(path), "stat": seen}
    except PermissionError:
        return {"hash": "not readable, " + unread, "stat": seen}


def walk(project, ignore):
    for folder, folders, files in os.walk(project):
        links = [f for f in folders if os.path.islink(os.path.join(folder, f))]
        folders[:] = [f for f in folders if f not in ignore and not (f == "worktrees" and os.path.basename(folder) == ".claude")]
        for name in files + links:
            if name not in skills.IGNORED_FILES and name not in ignore:
                yield os.path.join(folder, name)


def update(project, ignore=(), tell=False):
    """Look through the project and save what changed.

    Returns {path: "added", "changed" or "removed"} since the last time with tell, and whether a check failed to finish
    since then. With tell, the next time starts from here. There is nothing to compare with the first time."""
    project = pathlib.Path(os.path.realpath(project))
    if project in (pathlib.Path.home().resolve(), *pathlib.Path.home().resolve().parents):
        return {}, False
    with locked(project):
        state = load(project)
        old, waiting = state["files"], state.pop("waiting", {})
        revision, end = state["revision"] + 1, time.monotonic() + SECONDS
        files, news = {}, False
        for path in walk(project, LEFT_OUT | set(ignore)):
            if time.monotonic() > end:
                save(path_for(project), {**state, "waiting": {**waiting, **files}, "late": state.get("late", False) or tell})
                raise Unfinished
            name = os.path.relpath(path, project).replace(os.sep, "/")
            try:
                found = look(path, waiting.get(name) or old.get(name))
            except FileNotFoundError:  # gone since it was listed
                continue
            if found is None:
                continue
            was = old.get(name)
            same = was and was["hash"] == found["hash"]
            files[name] = {**found, "revision": was["revision"] if same else revision, "added": was["added"] if was else revision}
            news = news or not same
        gone = old.keys() - files.keys()
        state["removed"] = {**{n: r for n, r in state["removed"].items() if n not in files}, **dict.fromkeys(gone, revision)}
        if news or gone or not state["revision"]:
            state["revision"] = revision
        state.update(files=files, updated=time.time())
        told, late = state.get("told"), state.get("late", False)
        if tell or told is None:
            state.update(told=state["revision"], late=False)
        save(path_for(project), state)
        return ({} if told is None else since(state, told)), late


def since(state, revision):
    changed = {n: "added" if f["added"] > revision else "changed" for n, f in state["files"].items() if f["revision"] > revision}
    return {**changed, **{n: "removed" for n, r in state["removed"].items() if r > revision}}
