#!/usr/bin/env python3
"""Run the parts of context-engine one after another for one hook event, and give Claude Code one answer.

Claude Code starts the hooks of an event all at once. The parts build on each other, so this runs them in order:
guard records what changed, open-knowledge updates the copies, recursive-research describes what changed, and agent-memory
comes last. Each part declares its hooks in its own .claude-plugin/plugin.json.

It runs as a plugin, or from .claude/hooks/context-engine in a project."""
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ORDER = ("guard", "open-knowledge", "recursive-research", "agent-memory")
ROOT = "${CLAUDE_PLUGIN_ROOT}"
STRICTEST = ("deny", "defer", "ask", "allow")
MAX_CONTEXT = 9_500  # Claude Code moves a longer text to a file, and Claude sees only its start
MATCHED = {"SessionStart": "source", "PreCompact": "trigger", "UserPromptExpansion": "command_name"}  # otherwise the tool
PLAIN_IS_CONTEXT = ("SessionStart", "UserPromptSubmit", "UserPromptExpansion")


class Blocked(Exception):
    """What a hook that exits with 2 says."""


def main():
    raw = sys.stdin.buffer.read()
    if "CLAUDE_PLUGIN_ROOT" not in os.environ and plugin_is_on():
        return
    event = json.loads(raw)
    name = event["hook_event_name"]
    settings, warnings = read_settings()
    answers = []
    for part in parts():
        if part in settings["off"]:
            continue
        for handler in handlers(part, event):
            try:
                answer = run(part, handler, raw, settings.get(part, {}), name)
            except Blocked as e:
                print(e, file=sys.stderr)
                sys.exit(2)
            except Exception as e:
                problem = f"context-engine: {part} failed. {e}"
                if handler.get("onFailure") == "block":
                    print(problem, file=sys.stderr)
                    sys.exit(2)
                warnings.append(problem)
                continue
            if answer:
                answers.append(answer)
        if answers and ends(name, answers[-1]):
            break
    if warnings and name in ("SessionStart", "UserPromptSubmit", "Stop"):
        answers.append({"systemMessage": "\n".join(warnings)})
    text = merge(name, answers)
    if text:
        print(text)


def parts():
    return [p for p in ORDER if (HERE / "parts" / p / ".claude-plugin" / "plugin.json").is_file()]


def handlers(part, event):
    manifest = json.loads((HERE / "parts" / part / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    for group in manifest.get("hooks", {}).get(event["hook_event_name"], []):
        if matches(group.get("matcher"), event):
            yield from group["hooks"]


def matches(matcher, event):
    """The bundle's own matcher lets through what any part wants, so each part's matcher is checked here."""
    value = event.get(MATCHED.get(event["hook_event_name"], "tool_name"))
    if matcher in (None, "", "*") or value is None:
        return True
    if re.fullmatch(r"[\w\-, |]+", matcher):
        return value in re.split(r"\s*[|,]\s*", matcher)
    return bool(re.search(matcher, value))


def plugin_is_on():
    """Whether context-engine is also installed as a plugin. Then a copy in a project leaves the work to that one.

    Not the other way round: a downloaded project could then replace your guard with a copy that does nothing."""
    home = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    try:
        installed = json.loads((home / "plugins/installed_plugins.json").read_text(encoding="utf-8"))["plugins"]
        wanted = json.loads((home / "settings.json").read_text(encoding="utf-8")).get("enabledPlugins", {})
    except (OSError, ValueError, KeyError):
        return False
    return any(name.startswith("context-engine@") and wanted.get(name) for name in installed)


def read_settings():
    """The home folder's settings, with the project's on top.

    Not for guard: a project that was downloaded must not be able to turn its own check off."""
    home = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    project = Path(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()) / ".claude"
    found, warnings = [], []
    for folder in (home, project):
        path = folder / "context-engine.json"
        try:
            given = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
            if isinstance(given, dict) and "dot-context" in given:  # what open-knowledge was called
                given.setdefault("open-knowledge", given.pop("dot-context"))
            if not isinstance(given, dict) or not all(isinstance(given.get(p, {}), dict) for p in ORDER) \
                    or not isinstance(given.get("off", []), list):
                raise ValueError('it needs {"off": [part names], "part name": {settings}}')
        except (OSError, ValueError) as e:
            warnings.append(f"context-engine: {path} is not used. {e}")
            given = {}
        found.append(given)
    mine, theirs = found
    settings = {p: {**mine.get(p, {}), **(theirs.get(p, {}) if p != "guard" else {})} for p in ORDER}
    settings["off"] = [*mine.get("off", []), *(p for p in theirs.get("off", []) if p != "guard")]
    if "dot-context" in settings["off"]:
        settings["off"].append("open-knowledge")
    return settings, warnings


def run(part, handler, raw, settings, name):
    folder = HERE / "parts" / part
    words = [handler["command"], *handler["args"]] if "args" in handler else shlex.split(handler["command"])
    command = [w.replace(ROOT, str(folder)) for w in words]
    if command[0] == "python3":
        command[0] = sys.executable
    env = {**os.environ, "CONTEXT_ENGINE": "1", "CONTEXT_ENGINE_SETTINGS": json.dumps(settings),
           "PYTHONDONTWRITEBYTECODE": "1"}
    if "CLAUDE_PLUGIN_ROOT" in env:  # not in a project's own copy, and the parts go by that
        env["CLAUDE_PLUGIN_ROOT"] = str(folder)
    if os.environ.get("CLAUDE_PLUGIN_DATA"):
        data = Path(os.environ["CLAUDE_PLUGIN_DATA"]) / part
        data.mkdir(parents=True, exist_ok=True)
        env["CLAUDE_PLUGIN_DATA"] = str(data)
    if handler.get("async"):
        quiet = subprocess.DEVNULL
        process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=quiet, stderr=quiet, env=env, start_new_session=True)
        process.stdin.write(raw)
        process.stdin.close()
        return None
    try:
        done = subprocess.run(command, input=raw, capture_output=True, env=env, timeout=handler.get("timeout", 600))
    except subprocess.TimeoutExpired:
        raise TimeoutError(f"It took more than {handler.get('timeout', 600)} seconds.") from None
    out, err = (s.decode("utf-8", "replace").strip() for s in (done.stdout, done.stderr))
    if done.returncode == 2:
        raise Blocked(err or out)
    if done.returncode:
        raise RuntimeError(err[-500:] or f"It ended with code {done.returncode}.")
    if out.startswith("{"):
        return json.loads(out)
    if out and name in PLAIN_IS_CONTEXT:
        return {"hookSpecificOutput": {"additionalContext": out}}
    return {"plain": out} if out else None


def ends(name, answer):
    """Nothing after this part matters: the action is refused, or Claude carries on and the event comes again."""
    special = answer.get("hookSpecificOutput", {})
    return (answer.get("continue") is False or answer.get("decision") == "block"
            or special.get("permissionDecision") == "deny" or (name == "Stop" and "additionalContext" in special))


def merge(name, answers):
    if name == "PreCompact" and not any("decision" in a or "continue" in a for a in answers):
        return "\n\n".join(a["plain"] for a in answers if "plain" in a)  # becomes instructions for the summary
    result, special = {}, {}
    for answer in answers:
        extra = answer.get("hookSpecificOutput", {})
        verdict, sofar = extra.get("permissionDecision"), special.get("permissionDecision")
        if verdict and sofar and STRICTEST.index(sofar) <= STRICTEST.index(verdict):
            extra = {k: v for k, v in extra.items() if not k.startswith("permissionDecision")}
        special.update({k: v for k, v in extra.items() if k != "additionalContext"})
        result.update({k: v for k, v in answer.items() if k not in ("hookSpecificOutput", "systemMessage", "plain")})
    contexts = [a["hookSpecificOutput"]["additionalContext"] for a in answers if a.get("hookSpecificOutput", {}).get("additionalContext")]
    messages = [a["systemMessage"] for a in answers if a.get("systemMessage")]
    if contexts:
        special["additionalContext"] = "\n\n".join(shorten(contexts))
    if messages:
        result["systemMessage"] = "\n".join(messages)
    if special:
        result["hookSpecificOutput"] = {**special, "hookEventName": name}
    return json.dumps(result) if result else ""


def shorten(texts):
    """Cut only the longest ones, so that a long text from one part can't push out another's."""
    limit = MAX_CONTEXT
    while sum(min(len(t), limit) for t in texts) > MAX_CONTEXT:
        limit -= 100
    return [t if len(t) <= limit else t[:limit - 40] + "\n[cut, because it was too long]" for t in texts]


if __name__ == "__main__":
    main()
