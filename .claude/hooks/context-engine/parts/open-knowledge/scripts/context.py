#!/usr/bin/env python3
"""The open-knowledge command. Needs only Python: the first run puts its packages in a folder of their own.

    python3 context.py FOLDER      see --help for the rest"""
import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent
PACKAGES = PLUGIN / "requirements.txt"
OLDEST = (3, 10)
READS_NO_DOCUMENT = {"--plan", "--check", "--clean", "--help", "-h"}


def main(args):
    if Path(sys.prefix).resolve() != environment().resolve() and not READS_NO_DOCUMENT & set(args):
        command = [str(ready()), "-B", str(Path(__file__).resolve()), *args]
        if os.name == "nt":
            return subprocess.run(command, check=False).returncode
        os.execv(command[0], command)
    sys.path.insert(0, str(PLUGIN))
    from open_knowledge import cli
    return cli.main(args)


def environment():
    """The folder for exactly these packages. An update that changes the list gets a new one."""
    return Path.home() / ".dot-context" / "python" / hashlib.sha256(PACKAGES.read_bytes()).hexdigest()[:12]


def ready():
    """The Python that has the packages, installed first if they are not there yet."""
    folder = environment()
    python = folder / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    done = folder / "installed"
    if done.is_file() and python.exists():
        return python
    folder.parent.mkdir(parents=True, exist_ok=True)
    with open(folder.parent / "lock", "w") as lock:
        if os.name != "nt":
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX)
        if done.is_file() and python.exists():
            return python  # another run did it while this one waited
        print("First run: installing the packages that read documents. This takes a minute.", file=sys.stderr, flush=True)
        for old in folder.parent.iterdir():
            if old.is_dir():
                shutil.rmtree(old)
        run([base(), "-m", "venv", str(folder)], "Python could not make a virtual environment. On Debian and Ubuntu, "
            "install python3-venv.")
        run([str(python), "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "--no-deps",
             "--only-binary", ":all:", "--require-hashes", "-r", str(PACKAGES)], "The packages could not be installed.")
        done.touch()
    return python


def base():
    """A Python that is new enough. The one that comes with macOS is not."""
    if sys.version_info >= OLDEST:
        return sys.executable
    places = os.pathsep.join([os.environ.get("PATH", ""), "/opt/homebrew/bin", "/usr/local/bin", str(Path.home() / ".local/bin")])
    for minor in range(14, OLDEST[1] - 1, -1):
        found = shutil.which(f"python3.{minor}", path=places)
        if found:
            return found
    sys.exit(f"Stopped: this needs Python 3.{OLDEST[1]} or later, from python.org or Homebrew. "
             f"This is {sys.version.split()[0]}.")


def run(command, problem):
    done = subprocess.run(command, capture_output=True, text=True, check=False)
    if done.returncode:
        sys.exit(f"Stopped: {problem}\n{(done.stderr or done.stdout).strip()[-1500:]}")


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
