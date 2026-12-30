"""Answers /guard, /unguard and /approve. Only reached when a person types them."""
import pathlib
import re

import rules as r
import skills
from texts import changes, command, listed, quoted

VERBS = "approve|deny"


def answer(name, text, cwd, project):
    text = text.strip()
    if name == "unguard":
        return Command(cwd, project).unguard(unquote(text))
    if name == "approve":
        return Command(cwd, project).guard(unquote(text), "approve" if text else None, new=False)
    last = re.fullmatch(rf"(?:(.*\S)\s+)?({VERBS})", text, re.I | re.S)
    first = re.fullmatch(rf"({VERBS})\s+(.+)", text, re.I | re.S)
    target, verb = (last[1] or "", last[2]) if last else (first[2], first[1]) if first else (text, None)
    return Command(cwd, project).guard(unquote(target), verb and verb.lower())


def unquote(text):
    text = text.strip()
    return text[1:-1].strip() if len(text) > 1 and text[0] in "'\"`\u2018\u201c" and text[-1] in "'\"`\u2019\u201d" else text


class Command:
    def __init__(self, cwd, project):
        self.cwd, self.project, self.rules = cwd, project, r.Rules(project)

    # ---- what a person named

    def find(self, target):
        """(skills, None), (None, path of a folder or file) or a text that says what is wrong."""
        explicit = target in (".", "..") or target.startswith(("./", "../", "~")) or target.endswith("/")
        known = {u.key: u for u in skills.everything(self.cwd, self.project)}
        if not explicit:
            name = target.removeprefix("/")
            units = skills.find(name, self.cwd, self.project) or [u for u in known.values() if name in u.names]
            if units:
                return units, None
        given = pathlib.Path(target).expanduser()
        path = next((p for p in (self.cwd / given, self.project / given, pathlib.Path("/") / given) if p.exists()), None)
        if not path:
            return f"guard: nothing called {target} was found, so nothing was changed. For something deeper in this project, give its path."
        path = next(iter(r.both(path)))
        if str(path) in known:
            return [known[str(path)]], None
        path = path.resolve()
        if not path.is_relative_to(self.project.resolve()):
            return f"guard: {path} is outside this project, so nothing was changed."
        if path.parent.name == "skills" and path.parent.parent.name == ".claude" and (path / "SKILL.md").is_file():
            return [skills.folder_unit(path)], None
        return None, path

    # ---- /guard

    def guard(self, target, verb, new=True):
        if not target or target == "all" and verb is None:
            return self.status() if verb is None else f"guard: name what to {verb}, or type /{command('guard')} to see what there is."
        if target == "all":
            if verb == "deny":
                return "guard: name what to deny. Nothing was changed."
            return self.approve_all()
        found = self.find(target)
        if isinstance(found, str):
            return found
        units, path = found
        if units:
            lines = [self.guard_skill(unit, verb) for unit in units]
        elif not new and not self.rules.files(path):
            return f"guard: {self.rules.name(path)} is not on guard, so nothing was approved. To put it on guard, type /{command('guard')} {quoted(self.rules.name(path))}"
        else:
            lines = [self.guard_path(path, verb)]
        self.rules.save()
        return say(lines)

    def guard_skill(self, unit, verb):
        rules = self.rules
        if verb == "deny":
            add(rules.denied, unit.key)
            return f"{unit.label}: denied. Claude can't use it until you approve it."
        already = rules.skill_needs_approval(unit)
        around = rules.denied_by(unit.path)
        if around and around != unit.key:
            return f"{unit.label}: still denied, because {self.rules.name(around)} is. Approve that first."
        if verb is None and (already or unit.key in rules.denied):
            return self.describe(unit)
        drop(rules.skills_off, unit.key)
        drop(rules.denied, unit.key)
        if not rules.settings["skills"]:
            add(rules.skills_on, unit.key)
        return self.approve([unit], unit.label) + ("" if already else ". It is on guard now")

    def guard_path(self, path, verb):
        rules, name = self.rules, self.rules.name(path)
        if verb == "deny":
            add(rules.denied, str(path))
            return f"{name}: denied. Claude can't read, search or change it with its file tools until you approve it."
        around = rules.denied_by(path)
        if around and around != str(path):
            return f"{name}: still denied, because {self.rules.name(around)} is. Approve that first."
        already = rules.around(path, rules.guarded) or path.is_file() and rules.listed(path)
        if verb is None and (already or around):
            return self.describe_path(path)
        if not already:
            add(rules.guarded, str(path))
        for key in [k for k in rules.denied if pathlib.Path(k).is_relative_to(path)]:
            drop(rules.denied, key)
        text = self.approve(rules.files(path), name)
        return text if already else f"{text}. It is on guard now, so what changes in it needs your approval"

    def approve(self, units, name):
        """Take the files as they are now."""
        approved, files, different, known = self.rules.approved, 0, 0, False
        for unit in units:
            now = unit.files()
            files += len(now)
            if unit.key in approved:
                known = True
                different += len(changes(approved[unit.key], now))
            else:
                different += len(now)
            approved[unit.key] = now
        if not known:
            return f"{name}: approved, {files} file(s)"
        return f"{name}: approved again, {different} file(s) different from before" if different else f"{name}: already approved, nothing changed"

    def approve_all(self):
        """Everything that needs it, but not what you denied."""
        lines = [self.approve([u], u.label) for u in self.skills() if self.rules.state(u) != "denied"]
        for name, units in self.groups():
            units = [u for u in units if self.rules.state(u) != "denied"]
            if units:
                lines.append(self.approve(units, name))
        self.rules.save()
        if self.rules.denied:
            lines.append("What you denied stays denied. To allow it, approve it by its name")
        return say(lines) if lines else "guard: nothing here needs approval."

    # ---- /unguard

    def unguard(self, target):
        if not target or target == "all":
            return f"guard: name what to take off guard, or type /{command('guard')} to see what there is. Nothing was changed."
        found = self.find(target)
        if isinstance(found, str):
            return found
        units, path = found
        lines = [self.unguard_skill(unit) for unit in units] if units else [self.unguard_path(path)]
        self.rules.save()
        return say(lines)

    def unguard_skill(self, unit):
        drop(self.rules.skills_on, unit.key)
        drop(self.rules.denied, unit.key)
        if self.rules.settings["skills"]:
            add(self.rules.skills_off, unit.key)
        around = self.rules.denied_by(unit.path)
        if around:
            return f"{unit.label}: still denied, because {self.rules.name(around)} is."
        return f"{unit.label}: off guard. It runs without approval from now on, also after it changes."

    def unguard_path(self, path):
        rules, name = self.rules, self.rules.name(path)
        was = drop(rules.guarded, str(path)) | drop(rules.denied, str(path))
        around = rules.denied_by(path) or rules.around(path, rules.guarded)
        if around:
            return f"{name}: still {'denied' if rules.denied_by(path) else 'on guard'}, because {self.rules.name(around)} is."
        left = rules.files(path)
        inside = [k for k in rules.denied if pathlib.Path(k).is_relative_to(path)]
        text = f"{name}: off guard." if was else f"{name}: was not on guard itself."
        if left:
            text += (f" {len(left)} file(s) in it still need approval, because they are on guard by themselves "
                     f'or in "files" in {" or ".join(map(str, r.settings_files(self.project)))}.')
        if inside:
            text += f" Still denied: {', '.join(map(self.rules.name, inside))}."
        return text

    # ---- what there is

    def skills(self):
        return [u for u in skills.everything(self.cwd, self.project) if self.rules.skill_needs_approval(u)]

    def groups(self):
        """(name, files on guard) for each folder or file you put on guard here, and each file from the settings."""
        rules, seen = self.rules, set()
        for key in sorted(rules.guarded):
            path = pathlib.Path(key)
            if path.exists() and path.is_relative_to(self.project.resolve()):
                units = [u for u in rules.files(path) if u.key not in seen]
                seen.update(u.key for u in units)
                if units or path.is_dir():
                    yield self.rules.name(path), units
        if rules.settings["files"]:
            for unit in rules.files(self.project):
                if unit.key not in seen:
                    yield self.rules.name(unit.path), [unit]

    def status(self):
        rules, lines = self.rules, []
        for unit in skills.everything(self.cwd, self.project):
            off = not rules.skill_needs_approval(unit) and rules.state(unit) != "denied"
            if not off or unit.key in rules.skills_off:
                lines.append(f"{'off guard' if off else rules.state(unit)}: {unit.label}")
        for name, units in self.groups():
            lines.append(self.summary(name, units))
        shown = "\n".join(lines)
        for key in sorted(rules.denied):
            path = pathlib.Path(key)
            if path.is_relative_to(self.project.resolve()) and f"denied: {self.rules.name(path)}" not in shown and key not in shown:
                lines.append(f"denied: {self.rules.name(path)}")
        text = "\n".join("- " + line for line in sorted(lines)) or "Nothing here is on guard."
        off = "" if rules.settings["skills"] else f"\nOther skills don't need approval, because that is turned off in {r.settings_files(self.project)[0]}."
        guard = "/" + command("guard")
        return (f"guard:\n{text}{off}\nTo change this, type {guard} and a folder, file or skill, with approve or deny after it. "
                f"{guard} all approve takes everything as it is now, and /{command('unguard')} takes something off guard.")

    def summary(self, name, units):
        states = [self.rules.state(u) for u in units]
        if states and set(states) == {"denied"}:
            return f"denied: {name}"
        waiting = sum(s != "approved" for s in states)
        if len(units) == 1 and not name.endswith("/") and name != ".":
            return f"{states[0]}: {name}"
        return f"{'CHANGED' if waiting else 'approved'}: {name}, " + (f"{waiting} of {len(units)} file(s) need approval" if waiting else f"{len(units)} file(s)")

    def describe(self, unit):
        state = self.rules.state(unit)
        text = f"{unit.label}: {'changed since you approved it' if state == 'CHANGED' else state}"
        if state == "CHANGED":
            text += "\n" + listed(changes(self.rules.approved[unit.key], unit.files()))
        return text if state == "approved" else text + f"\nTo allow it, type: /{command('guard')} {quoted(unit.names[0])} approve"

    def describe_path(self, path):
        name, units = self.rules.name(path), self.rules.files(path)
        if self.rules.denied_by(path):
            text = f"{name}: denied"
        else:
            waiting = [f"{'changed' if self.rules.state(u) == 'CHANGED' else self.rules.state(u)}: {self.rules.name(u.path)}" for u in units if self.rules.state(u) != "approved"]
            if not waiting:
                return f"{name}: on guard and approved, {len(units)} file(s)"
            text = f"{name}: {len(waiting)} of {len(units)} file(s) need approval\n{listed(waiting)}"
        return text + f"\nTo allow it, type: /{command('guard')} {quoted(name)} approve"


def add(keys, key):
    if key not in keys:
        keys.append(key)


def drop(keys, key):
    """Whether it was there."""
    found = [k for k in keys if k.lower() == key.lower()]
    for k in found:
        keys.remove(k)
    return bool(found)


def say(lines):
    return "guard: " + lines[0] if len(lines) == 1 else "guard:\n" + "\n".join("- " + line for line in lines)
