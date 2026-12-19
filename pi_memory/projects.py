import os
from pathlib import Path
from typing import Optional


def real(path: str) -> Path:
    return Path(os.path.realpath(os.path.expanduser(path)))


def recorded(path: Optional[str]) -> Optional[Path]:
    """A path read from a note or session. Only an absolute one says where the project is."""
    path = os.path.expanduser(path or "")
    return real(path) if os.path.isabs(path) else None


def _too_broad(path: Path) -> bool:
    return path == real("~") or path == Path(path.anchor)


def project_root(path: str) -> Path:
    """Nearest git root, except that a repo covering the whole home folder is not a project."""
    here = real(path)
    for parent in [here] + list(here.parents):
        if _too_broad(parent):
            break
        if (parent / ".git").exists():
            return parent
    return here


def same_narrow_project(a: Optional[str], b: Optional[str]) -> bool:
    """Same project for two recorded paths; the home folder is too broad to count as one."""
    x, y = recorded(a), recorded(b)
    if x is None or y is None:
        return False
    root = project_root(str(x))
    return root == project_root(str(y)) and not _too_broad(root)


def same_project(note_project: str, cwd: str) -> bool:
    owner = recorded(note_project)
    if owner is None:
        return False
    if project_root(str(owner)) == project_root(cwd):
        return True
    return not _too_broad(owner) and owner in real(cwd).parents
