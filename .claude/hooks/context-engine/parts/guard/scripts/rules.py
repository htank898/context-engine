"""What is on guard, what you approved and what you denied. All of it is in your home folder, out of a project's reach."""
import fnmatch
import functools
import json
import os
import pathlib

import record
import skills

# The context-engine plugin contains guard, and keeps the settings of all its parts in one file.
BUNDLED = os.environ.get("CONTEXT_ENGINE") == "1"
OTHER_PARTS = (".context", ".recursive-research") if BUNDLED else ()  # folders the plugin itself writes to
SETTINGS = ("guard.json", "context-engine.json")
CHOICES = ("guarded", "denied", "skills_on", "skills_off")
LEFT_OUT = record.LEFT_OUT | set(OTHER_PARTS)


class Unreadable(Exception):
    pass


def read(path, kind):
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(value, dict):
            return value
    except FileNotFoundError:
        return {}
    except ValueError:
        pass
    raise Unreadable(f"{kind} can't be read: {path}. Fix or delete it.")


def settings_files(project, name=SETTINGS[BUNDLED]):
    return [skills.config() / name, project / ".claude" / name]


def settings(project):
    """Yours, plus what the project adds. A project can't turn approval off, or a repository you cloned could."""
    mine, shared = (read(p, "The settings file") for p in settings_files(project))
    if BUNDLED:
        mine, shared = mine.get("guard", {}), shared.get("guard", {})
        if not isinstance(mine, dict) or not isinstance(shared, dict):
            raise Unreadable('"guard" in context-engine.json must be a group of settings.')
    found = {"skills": mine.get("skills", True), "report": mine.get("report", True)}
    for key in ("files", "ignore"):
        found[key] = [*mine.get(key, []), *shared.get(key, [])]
        if not all(isinstance(v, str) for v in found[key]):
            raise Unreadable(f'"{key}" in {SETTINGS[BUNDLED]} must be a list of names.')
    if not isinstance(found["skills"], bool) or not isinstance(found["report"], bool):
        raise Unreadable(f'"skills" and "report" in {SETTINGS[BUNDLED]} must be true or false.')
    return found


def approvals_file():
    return skills.config() / "guard/approved.json"


def choices_file():
    return skills.config() / "guard/guarded.json"


def covered(name, patterns):
    """Without a slash, a pattern is a file name anywhere. With one, it is a path from the project. * also matches slashes."""
    name = name.lower()
    return any(fnmatch.fnmatchcase(name if "/" in p else name.rpartition("/")[2], p.lower().lstrip("/") + ("*" if p.endswith("/") else "")) for p in patterns)


def relative(path, folder):
    """The path from the folder, or None if it is outside."""
    for base in (folder, folder.resolve()):
        if path.is_relative_to(base):
            return path.relative_to(base).as_posix()
    return None


def reachable(name):
    """Not in a folder that is left out, such as node_modules, so that no file is blocked that approving would not find."""
    folders = name.split("/")[:-1]
    return not LEFT_OUT & set(folders) and ".claude/worktrees" not in "/".join(folders)


def both(path):
    """The path itself and what it links to. Either can be on guard."""
    path = pathlib.Path(os.path.abspath(path))
    return dict.fromkeys((path, path.resolve()))


class Rules:
    def __init__(self, project):
        self.project = project
        self.settings = settings(project)
        given = read(choices_file(), "The list of what is on guard")
        # guarded: folders and files. denied: those and skills. skills_on and skills_off: skills that differ from the setting.
        self.guarded, self.denied, self.skills_on, self.skills_off = (given.get(k, []) for k in CHOICES)
        for keys in (self.guarded, self.denied, self.skills_on, self.skills_off):
            if not isinstance(keys, list) or not all(isinstance(k, str) for k in keys):
                raise Unreadable(f"The list of what is on guard can't be read: {choices_file()}. Fix or delete it.")

    @functools.cached_property
    def approved(self):
        approved = read(approvals_file(), "The list of approvals")
        if not all(isinstance(files, dict) for files in approved.values()):
            raise Unreadable(f"The list of approvals can't be read: {approvals_file()}. Fix or delete it.")
        return approved

    def save(self):
        record.save(choices_file(), {k: sorted(set(getattr(self, k))) for k in CHOICES})
        record.save(approvals_file(), self.approved)

    def around(self, path, keys):
        """The one of these that is this path or a folder around it, or None. A Mac opens a file in any case, so that is ignored."""
        known = {k.lower(): k for k in keys}
        for given in both(path):
            for folder in (given, *given.parents):
                key = known.get(str(folder).lower())
                if key and reachable(os.path.relpath(str(given).lower(), key.lower()).replace(os.sep, "/")):
                    return key
        return None

    def name(self, path):
        """The path as shown, and as it can be typed: ./ or a slash at the end tells it from a skill with the same name."""
        path = pathlib.Path(path)
        name = relative(path, self.project) or str(path)
        if path.is_dir():
            return name if name == "." else name + "/"
        return name if "/" in name else "./" + name

    def denied_by(self, path):
        for given in both(path):
            for folder in (given, *given.parents):
                key = next((k for k in self.denied if k.lower() == str(folder).lower()), None)
                if key:
                    return key
        return None

    def listed(self, path):
        """In the "files" setting."""
        names = [relative(p, self.project) for p in both(path)]
        return any(n and reachable(n) and covered(n, self.settings["files"]) for n in names)

    def file(self, path):
        """The file as something to approve, if it exists and is on guard."""
        real = pathlib.Path(path).resolve()
        if real.is_file() and (self.around(path, self.guarded) or self.listed(path)):
            return skills.Unit(str(real), real, [relative(real, self.project) or str(real)])
        return None

    def files(self, folder):
        """Every file on guard in this folder, or the file itself."""
        paths = record.walk(folder, LEFT_OUT) if folder.is_dir() else [folder]
        return list({u.key: u for u in map(self.file, paths) if u}.values())

    def skill_needs_approval(self, unit):
        return unit.key in self.skills_on or self.settings["skills"] and unit.key not in self.skills_off

    def state(self, unit):
        if unit.key in self.denied or self.denied_by(unit.path):
            return "denied"
        if unit.key not in self.approved:
            return "not approved"
        return "CHANGED" if self.approved[unit.key] != unit.files() else "approved"
