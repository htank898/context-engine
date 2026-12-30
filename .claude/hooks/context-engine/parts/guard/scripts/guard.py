#!/usr/bin/env python3
"""Claude Code hook: keeps a hash of every file in the project, and blocks what you have not approved as it is now.

  PreToolUse  Skill                   blocks a skill that is new or changed when Claude uses it
  UserPromptExpansion                 the same when you type it, and answers /guard and /unguard
  PreToolUse  Read|Grep|Write|Edit    blocks the files and folders you put on guard
  PreToolUse  Write|Edit|Bash         asks a person before the approvals or settings are changed
  SessionStart, Interrupt             bring the record up to date, and leave what changed for the next message
  UserPromptSubmit                    the same, and tells you and Claude what changed since Claude last finished
  Stop                                the same, and tells you what changed during the turn

A skill is checked before it is loaded, so before any command inside it."""
import json
import os
import pathlib
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import commands
import record
import rules as r
import skills
from texts import COMMANDS, changes, command, listed, quoted

OWN_FILES = re.compile(r"(?<![\w-])context-engine\.json|(?<![\w-])guard(?:\.json|/\S*(?:approved\.json|guarded\.json|guard\.py))|\.claude/guard(?![\w.-]|/projects)"
                       # the commands, typed into a second claude from the shell. A folder called guard is not meant.
                       r"|/(?:guard:|context-engine:)?(?:approve|unguard)(?![\w./-])|/(?:guard|context-engine):guard(?![\w./-])"
                       r"|(?<![\w.~})-])/guard(?![\w./-])|/guard\s[^|;&]*\b(?:approve|deny)\b")
ONLY_YOU = "\nOnly the person can approve it. Tell them, and don't work around it by reading or running the files another way."


def elsewhere(approved, project):
    """Approved skills deeper in this project, which can be used without their folder in front of the name."""
    return [skills.folder_unit(key) for key in approved if pathlib.Path(key).is_relative_to(project) and os.path.isdir(key)]


def denied(name, typed):
    return f"guard blocked {name}, because you denied it. To allow it, type: /{command('guard')} {quoted(typed)} approve"


def judge(name, units, rules, typed=None):
    """Why this may not be used, or None."""
    say = f"/{command('guard')} {quoted(typed or name)} approve"
    for unit in units:
        if unit.key not in rules.approved:
            if any(u.key in rules.approved for u in units):
                return (f"guard blocked {name}. You approved a skill with this name, but there is now another one at {unit.path}.\n"
                        f"If you want both, look at it and then type: /{command('guard')} {quoted(str(unit.path))} approve")
            return (f"guard blocked {name}, because you have not approved it yet.\n"
                    f"It is in {unit.path}. Look at it, and then type: {say}")
        found = changes(rules.approved[unit.key], unit.files())
        if found:
            what = "its plugin has" if unit.key.startswith("plugin ") else "it has"
            return (f"guard blocked {name}, because {what} changed since you approved it.\n{listed(found)}\n"
                    f"It is in {unit.path}. If you expected this, look at it and then type: {say}")
    return None


def skill_problem(name, cwd, project):
    rules = r.Rules(project)
    units = skills.find(name, cwd, project)
    if any(rules.skill_needs_approval(u) for u in units) or not units:
        units += [u for u in elsewhere(rules.approved, project) if name in u.names and u.key not in {x.key for x in units}]
    if any(rules.state(u) == "denied" for u in units):
        return denied(name, name)
    return judge(name, [u for u in units if rules.skill_needs_approval(u)], rules)


def file_problem(tool, path, project):
    rules = r.Rules(project)
    around = rules.denied_by(path)
    if around:
        return denied(rules.name(around), rules.name(around))
    if tool == "Grep" and path.is_dir():
        units = rules.files(path) if rules.around(path, rules.guarded) else []
    else:
        units = [u for u in [rules.file(path)] if u]
    for unit in units:
        reason = judge(unit.names[0], [unit], rules, rules.name(unit.path))
        if reason:
            return reason
    return None


def touches_own_files(event, project):
    args = event["tool_input"]
    if event["tool_name"] == "Bash":
        return bool(OWN_FILES.search(args.get("command", "")))
    path = os.path.realpath(os.path.join(event.get("cwd") or "", args.get("file_path") or ""))
    own = (r.approvals_file(), r.choices_file(), *(f for name in r.SETTINGS for f in r.settings_files(project, name)))
    return path in [os.path.realpath(p) for p in own]


def before_tool(event, cwd, project):
    tool, args, answer = event["tool_name"], event["tool_input"], None
    if tool == "Skill":
        reason = skill_problem(args.get("skill", "").removeprefix("/"), cwd, project)
    else:
        if tool in ("Write", "Edit", "Bash") and touches_own_files(event, project):
            answer = "ask", "guard: this approves something, or changes what is on guard or guard's settings."
        path = args.get("file_path") or args.get("notebook_path") or args.get("path") or ("." if tool == "Grep" else None)
        reason = path and file_problem(tool, cwd / path, project)
    if reason:
        answer = "deny", reason + ONLY_YOU
    if answer:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": answer[0], "permissionDecisionReason": answer[1]}}))


def before_expansion(event, cwd, project):
    name = event.get("command_name", "").removeprefix("/")
    own = next((c for c in COMMANDS if name == command(c)), None)
    if own:  # ends the turn with an answer, so nothing goes to the model
        print(json.dumps({"continue": False, "stopReason": commands.answer(own, event.get("command_args", ""), cwd, project)}))
        return
    reason = skill_problem(name, cwd, project)
    if reason:
        print(json.dumps({"decision": "block", "reason": reason}))


def keep_record(event, cwd, project):
    rules, kind = r.Rules(project), event["hook_event_name"]
    tell = kind in ("UserPromptSubmit", "Stop")  # Claude Code shows nothing that a hook says at Interrupt
    try:
        found, late = record.update(project, rules.settings["ignore"], tell=tell)
    except record.Unfinished:
        if tell and rules.settings["report"]:
            print(json.dumps({"systemMessage": f"guard: checking this project took more than {record.SECONDS} seconds, so the check is incomplete. "
                                               "If files changed, you are told which ones once a check finishes."}))
        return
    found = {name: what for name, what in found.items() if not name.startswith(tuple(p + "/" for p in r.OTHER_PARTS))}
    if not tell or not found or not rules.settings["report"]:
        return
    lines = []
    for name, what in sorted(found.items()):
        shown = name if name.isprintable() else ascii(name)
        lines.append(f"{what}: {shown}" + (" (needs approval)" if what != "removed" and (rules.around(project / name, rules.guarded) or rules.listed(project / name)) else ""))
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
    except (r.Unreadable, OSError) as e:
        if handle is keep_record:  # nothing to block here, and a prompt must not be lost over it
            print(json.dumps({"systemMessage": f"guard could not update its record of this project. {e}"}))
            return
        print(f"guard could not check this, so it was blocked. {e}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
