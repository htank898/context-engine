"""Decide where the context folder is: inside the folder it covers, or in the home folder if an app uploads that."""
from __future__ import annotations

import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

from . import files

# This tool was called dot-context. Its names on disk stay, here and in the marker on each copy, because projects have them
# already and recursive-research finds the copies by them.
STATE_DIR = ".dot-context"
CONTEXT_DIR = ".context"
# In the context folder, but kept by other plugins: an agent's own notes (agent-memory), and the READMEs that Claude writes.
OTHERS = {"memories", "recursive-research"}
PAGE_BEFORE = "<!-- recursive-research:start "
BEFORE = ".recursive-research"  # these folders were part of that tool until its version 0.4


class LayoutError(Exception):
    """The folder cannot be set up as asked. The message says why."""


@dataclass
class Layout:
    root: Path
    out: Path

    @property
    def start(self):
        """The page to read first."""
        return self.out / "index.md"

    @property
    def state(self):
        return self.out / STATE_DIR


def outside(root, home=STATE_DIR):
    """The context folder for a folder whose own .context would be uploaded by a sync app."""
    return Path.home() / home / f"{root.name}-{files.digest(str(root))[:8]}"


def existing(root):
    """The context folder that an earlier run made for this folder, if there is one."""
    for out in (root / CONTEXT_DIR, outside(root)):
        if (out / STATE_DIR).is_dir():
            return Layout(root, out)
    return None


def choose(root, share):
    now = existing(root)
    inside = root / CONTEXT_DIR
    if now:
        if share and now.out != inside:
            raise LayoutError("this folder's context is kept outside it. Run --clean first, then --share.")
        return now
    if (inside / BEFORE).is_dir():
        return Layout(root, inside)
    if sync_service(root) and not share:
        return Layout(root, outside(root))
    if inside.is_symlink() or (inside.exists() and (not any(inside.iterdir()) or {p.name for p in inside.iterdir()} - OTHERS)):
        raise LayoutError(f"there is already a {CONTEXT_DIR} folder here that this tool did not make.")
    return Layout(root, inside)


def take_over(where):
    """Carry on with a context folder that recursive-research made. Its copies are written again."""
    old = outside(where.root, BEFORE)
    if where.out == outside(where.root) and not where.out.exists() and (old / BEFORE).is_dir():
        where.out.parent.mkdir(parents=True, exist_ok=True)
        old.rename(where.out)
    if not (where.out / BEFORE).is_dir():
        return
    for page in [*where.out.rglob("README.md"), *where.out.rglob("index.md")]:
        # The first page stays until it is written again, for the keys that people added to it.
        if page != where.start and not page.is_symlink() and not is_others(where, page) and PAGE_BEFORE in files.read(page):
            page.unlink()
    shutil.rmtree(where.out / BEFORE)


def covering(path):
    """The context that covers this path, whether the path is an original or already inside the context folder."""
    home = Path.home() / STATE_DIR
    for folder in (path, *path.parents):
        if folder.name == CONTEXT_DIR and (folder / STATE_DIR).is_dir():
            return Layout(folder.parent, folder)
        if folder.parent == home and (folder / STATE_DIR / "source").is_file():
            return Layout(Path(files.read(folder / STATE_DIR / "source")), folder)
        layout = existing(folder)
        if layout:
            return layout
    return None


def is_others(where, path):
    """Whether this path in the context folder belongs to another plugin."""
    return where.out in path.parents and path.relative_to(where.out).parts[0] in OTHERS


def _known(where, home=STATE_DIR):
    return Path.home() / home / "known" / files.digest(f"{where.root}\n{where.out}")[:16]


def remember(where):
    """Note that someone set up this context on this computer. The hooks act only on those, not on downloaded ones."""
    _known(where).parent.mkdir(parents=True, exist_ok=True)
    files.write(_known(where).resolve(), str(where.root))


def is_known(where):
    return _known(where).is_file()


def _before(root):
    return [out for out in (root / CONTEXT_DIR, outside(root, BEFORE)) if (out / BEFORE).is_dir()]


def was_made_before(root):
    """Whether recursive-research made a context folder for this folder, before this was its own tool."""
    return bool(_before(root))


def was_known(root):
    """Whether that was done on this computer, and not in a folder that was downloaded since."""
    return any(_known(Layout(root, out), BEFORE).is_file() for out in _before(root))


def forget(where):
    _known(where).unlink(missing_ok=True)


def sync_service(root):
    """The name of the app that uploads this folder, if one does."""
    home = Path.home()
    places = [(home / "Library/Mobile Documents", "iCloud Drive"), (home / "Dropbox", "Dropbox")]
    places += [(Path(os.environ[k]), "OneDrive") for k in ("OneDrive", "OneDriveCommercial", "OneDriveConsumer")
               if os.environ.get(k)]
    places += [(Path(p), "OneDrive or SharePoint") for p in _windows_mounts()]
    mac = home / "Library/CloudStorage"
    if mac in root.parents:
        return root.relative_to(mac).parts[0].split("-")[0]
    for place, name in places:
        if place == root or place in root.parents:
            return name
    return None


def _windows_mounts():
    """Synced SharePoint libraries on Windows sit in ordinary-looking folders, which only the registry names."""
    if sys.platform != "win32":
        return []
    import winreg
    found = []
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\SyncEngines\Providers\OneDrive") as key:
            for n in range(winreg.QueryInfoKey(key)[0]):
                with winreg.OpenKey(key, winreg.EnumKey(key, n)) as mount:
                    found.append(winreg.QueryValueEx(mount, "MountPoint")[0])
    except OSError:
        pass
    return found
