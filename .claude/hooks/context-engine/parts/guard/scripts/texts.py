"""Wording that the hook and the commands share."""
import os

from rules import BUNDLED

COMMANDS = ("guard", "unguard", "approve")
SHOWN = 10


def command(name):
    """A plugin's commands carry its name in front. A plain hook's do not."""
    return ("context-engine:" if BUNDLED else "guard:") * bool(os.environ.get("CLAUDE_PLUGIN_ROOT")) + name


def quoted(name):
    return f'"{name}"' if " " in name else name


def changes(old, new):
    lines = [f"changed: {f}" for f in sorted(old.keys() & new.keys()) if old[f] != new[f]]
    lines += [f"added: {f}" for f in sorted(new.keys() - old.keys())]
    lines += [f"removed: {f}" for f in sorted(old.keys() - new.keys())]
    return lines


def listed(lines):
    text = "\n".join("- " + line for line in lines[:SHOWN])
    return text + (f"\n- and {len(lines) - SHOWN} more" if len(lines) > SHOWN else "")
