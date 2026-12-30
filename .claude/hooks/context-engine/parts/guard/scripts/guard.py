#!/usr/bin/env python3
"""Claude Code hook: keeps a hash of every file in the project, and blocks what you have not approved as it is now.

  PreToolUse  Skill                   blocks a skill that is new or changed when Claude uses it
  UserPromptExpansion                 the same when you type it, and answers the approve command
  PreToolUse  Read|Grep|Write|Edit    blocks the files you listed in the settings
  PreToolUse  Write|Edit|Bash         asks a person before the approvals or settings are changed
  SessionStart, Interrupt             bring the record up to date, and leave what changed for the next message
  UserPromptSubmit                    the same, and tells you and Claude what changed since Claude last finished
  Stop                                the same, and tells you what changed during the turn

A skill is checked before it is loaded, so before any command inside it."""
import fnmatch
import json
import os
import pathlib
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import record
import skills

# The context-engine plugin contains guard, and keeps the settings of all its parts in one file.
BUNDLED = os.environ.get("CONTEXT_ENGINE") == "1"
# A plugin's commands carry its name in front. A plain hook's do not.
APPROVE = ("context-engine:" if BUNDLED else "guard:") * bool(os.environ.get("CLAUDE_PLUGIN_ROOT")) + "approve"
OTHER_PARTS = (".context/", ".recursive-research/") if BUNDLED else ()  # written by the plugin itself, so not worth telling
SETTINGS = ("guard.json", "context-engine.json")
SHOWN = 10
OWN_FILES = re.compile(r"(?<![\w-])context-engine\.json|(?<![\w-])guard(?:\.json|/\S*(?:approved\.json|guard\.py))|\.claude/guard(?![\w.-]|/projects)"
                       r"|/(?:guard:|context-engine:)?approve(?![\w./-])")  # the command, typed into a second claude from the shell


class Unreadable(Exception):
    pass


# ---- settings and approvals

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


def load():
    approved = read(approvals_file(), "The list of approvals")
    if not all(isinstance(files, dict) for files in approved.values()):
        raise Unreadable(f"The list of approvals can't be read: {approvals_file()}. Fix or delete it.")
    return approved


def changes(old, new):
    lines = [f"changed: {f}" for f in sorted(old.keys() & new.keys()) if old[f] != new[f]]
    lines += [f"added: {f}" for f in sorted(new.keys() - old.keys())]
    lines += [f"removed: {f}" for f in sorted(old.keys() - new.keys())]
    return lines


def listed(lines):
    text = "\n".join("- " + line for line in lines[:SHOWN])
    return text + (f"\n- and {len(lines) - SHOWN} more" if len(lines) > SHOWN else "")


# ---- files that need approval

def covered(name, patterns):
    """Without a slash, a pattern is a file name anywhere. With one, it is a path from the project. * also matches slashes."""
    name = name.lower()
    return any(fnmatch.fnmatchcase(name if "/" in p else name.rpartition("/")[2], p.lower().lstrip("/") + ("*" if p.endswith("/") else "")) for p in patterns)


def relative(path, project):
    """The path from the project, or None if it is outside."""
    for base in (project, project.resolve()):
        if path.is_relative_to(base):
            return path.relative_to(base).as_posix()
    return None


def file_unit(path, project, patterns):
    """The file as something to approve, if it exists and is covered, by its own name or by what it links to."""
    path = pathlib.Path(os.path.abspath(path))
    real = path.resolve()
    if real.is_file() and any(name and covered(name, patterns) for name in (relative(path, project), relative(real, project))):
        return skills.Unit(str(real), real, [relative(real, project) or str(real)])
    return None


def covered_files(project, wanted):
    if wanted["files"]:
        for path in record.walk(project, record.LEFT_OUT | set(wanted["ignore"])):
            unit = file_unit(path, project, wanted["files"])
            if unit:
                yield unit


# ---- events

def elsewhere(approved, project):
    """Approved skills deeper in this project, which can be used without their folder in front of the name."""
    return [skills.folder_unit(key) for key in approved if pathlib.Path(key).is_relative_to(project) and os.path.isdir(key)]


def judge(name, units):
    """Why this may not be used, or None."""
    approved = load()
    for unit in units:
        if unit.key not in approved:
            if any(u.key in approved for u in units):
                return (f"guard blocked {name}. You approved a skill with this name, but there is now another one at {unit.path}.\n"
                        f"If you want both, look at it and then type: /{APPROVE} {unit.path}")
            return (f"guard blocked {name}, because you have not approved it yet.\n"
                    f"It is in {unit.path}. Look at it, and then type: /{APPROVE} {name}")
        found = changes(approved[unit.key], unit.files())
        if found:
            what = "its plugin has" if unit.key.startswith("plugin ") else "it has"
            return (f"guard blocked {name}, because {what} changed since you approved it.\n{listed(found)}\n"
                    f"It is in {unit.path}. If you expected this, look at it and then type: /{APPROVE} {name}")
    return None


def skill_problem(name, cwd, project):
    if not settings(project)["skills"]:
        return None
    units = skills.find(name, cwd, project)
    return judge(name, units + [u for u in elsewhere(load(), project) if name in u.names and u.key not in {x.key for x in units}])


def approve(wanted, cwd, project):
    """Only reached when a person types the command. Returns what to tell them."""
    approved, rules = load(), settings(project)
    if not wanted:
        return status(approved, rules, cwd, project)
    if wanted == "all":
        units = [*(skills.everything(cwd, project) if rules["skills"] else []), *covered_files(project, rules)]
    else:
        wanted = wanted.removeprefix("/")
        units = skills.find(wanted, cwd, project) or [u for u in [*skills.folder_plugins(cwd, project), *skills.plugins(project)] if wanted in u.names]
        for path in () if units else (cwd / pathlib.Path(wanted).expanduser(), project / wanted, pathlib.Path("/" + wanted)):
            unit = skills.folder_unit(path) if (path / "SKILL.md").is_file() else file_unit(path, project, rules["files"])
            if unit:
                units = [unit]
                break
        if units and not units[0].path.is_relative_to(project.resolve()) and not units[0].path.is_relative_to(project) \
                and units[0].key not in [u.key for u in skills.everything(cwd, project)]:
            return f"guard: {units[0].path} is outside this project and your own skills, so it can't be checked here. Nothing was approved."
    if not units:
        return f"guard: nothing that needs approval was found for {wanted}, so nothing was approved. For a skill or file deeper in this project, give its path."
    lines = []
    for unit in units:
        files = unit.files()
        if unit.key in approved:
            count = len(changes(approved[unit.key], files))
            lines.append(f"{unit.label}: " + (f"approved again, {count} file(s) different from before" if count else "already approved, nothing changed"))
        else:
            lines.append(f"{unit.label}: approved, {len(files)} file(s)")
        approved[unit.key] = files
    record.save(approvals_file(), approved)
    return "guard: " + lines[0] if len(lines) == 1 else "guard:\n" + "\n".join("- " + line for line in lines)


def status(approved, rules, cwd, project):
    lines = []
    for unit in [*(skills.everything(cwd, project) if rules["skills"] else []), *covered_files(project, rules)]:
        state = "not approved" if unit.key not in approved else "CHANGED" if changes(approved[unit.key], unit.files()) else "approved"
        lines.append(f"{state}: {unit.label}")
    text = "\n".join("- " + line for line in sorted(lines)) or "Nothing here needs approval."
    off = "" if rules["skills"] else f"\nSkills don't need approval, because that is turned off in {settings_files(project)[0]}."
    return f"guard:\n{text}{off}\nTo approve something, type /{APPROVE} and its name, or all."


def touches_own_files(event, project):
    args = event["tool_input"]
    if event["tool_name"] == "Bash":
        return bool(OWN_FILES.search(args.get("command", "")))
    path = os.path.realpath(os.path.join(event.get("cwd") or "", args.get("file_path") or ""))
    return path in [os.path.realpath(p) for p in (approvals_file(), *(f for name in SETTINGS for f in settings_files(project, name)))]


def before_tool(event, cwd, project):
    tool, args, answer = event["tool_name"], event["tool_input"], None
    if tool == "Skill":
        reason = skill_problem(args.get("skill", "").removeprefix("/"), cwd, project)
    else:
        if tool in ("Write", "Edit", "Bash") and touches_own_files(event, project):
            answer = "ask", "guard: this approves something, or changes what you approved or guard's settings."
        path = args.get("file_path") or args.get("notebook_path") or args.get("path")
        unit = path and file_unit(cwd / path, project, settings(project)["files"])
        reason = unit and judge(unit.names[0], [unit])
    if reason:
        answer = "deny", reason + "\nOnly the person can approve it. Tell them, and don't work around it by reading or running the files another way."
    if answer:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": answer[0], "permissionDecisionReason": answer[1]}}))


def before_expansion(event, cwd, project):
    name = event.get("command_name", "").removeprefix("/")
    if name == APPROVE:  # ends the turn with an answer, so nothing goes to the model
        print(json.dumps({"continue": False, "stopReason": approve(event.get("command_args", "").strip(), cwd, project)}))
        return
    reason = skill_problem(name, cwd, project)
    if reason:
        print(json.dumps({"decision": "block", "reason": reason}))


def keep_record(event, cwd, project):
    rules, kind = settings(project), event["hook_event_name"]
    tell = kind in ("UserPromptSubmit", "Stop")  # Claude Code shows nothing that a hook says at Interrupt
    try:
        found, late = record.update(project, rules["ignore"], tell=tell)
    except record.Unfinished:
        if tell and rules["report"]:
            print(json.dumps({"systemMessage": f"guard: checking this project took more than {record.SECONDS} seconds, so the check is incomplete. "
                                               "If files changed, you are told which ones once a check finishes."}))
        return
    found = {name: what for name, what in found.items() if not name.startswith(OTHER_PARTS)}
    if not tell or not found or not rules["report"]:
        return
    lines = []
    for name, what in sorted(found.items()):
        shown = name if name.isprintable() else ascii(name)
        lines.append(f"{what}: {shown}" + (" (needs approval)" if what != "removed" and covered(name, rules["files"]) else ""))
    when = "since the last complete check" if late else "during this turn" if kind == "Stop" else "since Claude last finished"
    text = f"guard: {len(lines)} file(s) in this project changed {when}.\n{listed(lines)}"
    answer = {"systemMessage": text}
    if kind == "UserPromptSubmit":  # at Stop, this would make Claude go on
        answer["hookSpecificOutput"] = {"hookEventName": kind, "additionalContext":
                                        text + "\nIf you read any of these before, read them again before relying on them."}
    print(json.dumps(answer))


def main():
    event = json.load(sys.stdin)
    cwd = pathlib.Path(event.get("cwd") or os.getcwd())
    project = pathlib.Path(os.environ.get("CLAUDE_PROJECT_DIR") or cwd)
    handle = {"PreToolUse": before_tool, "UserPromptExpansion": before_expansion}.get(event["hook_event_name"], keep_record)
    try:
        handle(event, cwd, project)
    except (Unreadable, OSError) as e:
        if handle is keep_record:  # nothing to block here, and a prompt must not be lost over it
            print(json.dumps({"systemMessage": f"guard could not update its record of this project. {e}"}))
            return
        print(f"guard could not check this, so it was blocked. {e}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
