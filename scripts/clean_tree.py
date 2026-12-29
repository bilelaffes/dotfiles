"""Preview and empty only selected entries under known, local user folders."""
from contextlib import contextmanager
import os
from pathlib import Path
import stat
import sys
from typing import NamedTuple
import unicodedata


# Read actual names to avoid duplicates on case-insensitive filesystems.
FOLDERS = {
    "documents", "downloads", "download", "téléchargements", "desktop", "bureau",
    "pictures", "images", "music", "musique", "movies", "videos", "vidéos", "public",
    "projects", "projets", "dev", "development", "developer", "workspace",
    "workspaces", "code", "src", "repos", "repositories", "git", "github", "gitlab",
}
FLAGS = os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW


def allowed(name):
    return unicodedata.normalize("NFC", name.casefold()) in FOLDERS


class Entry(NamedTuple):
    path: Path
    root: tuple
    identity: tuple
    contains_repo: bool


class Node(NamedTuple):
    name: str
    identity: tuple
    children: tuple


def display(path):
    # Escape control characters, including line breaks and terminal sequences.
    return "~/" + repr(str(path))[1:-1]


def identity(info):
    return (info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns)


def volume(fd):
    # Linux bind mounts may share a device number with the home directory.
    if sys.platform.startswith("linux"):
        with open(f"/proc/self/fdinfo/{fd}", encoding="ascii") as info:
            for line in info:
                if line.startswith("mnt_id:"):
                    return line.split()[1]
        raise RuntimeError("Impossible de vérifier le point de montage.")
    return os.fstat(fd).st_dev


@contextmanager
def opened(name, parent=None, expected=None):
    fd = os.open(name, FLAGS, dir_fd=parent)
    try:
        info = os.fstat(fd)
        if expected and identity(info)[:3] != expected[:3]:
            raise RuntimeError("Dossier remplacé depuis la sélection.")
        if parent is not None and volume(fd) != volume(parent):
            raise RuntimeError("Point de montage exclu.")
        yield fd
    finally:
        os.close(fd)


def discover(base, repo):
    """Offer immediate children only. Never infer ownership from file contents."""
    found = []
    ancestors = {(info.st_dev, info.st_ino) for info in
                 (path.stat() for path in (repo, *repo.parents))}
    with opened(base) as account:
        for folder in sorted(os.listdir(account)):
            if not allowed(folder):
                continue
            try:
                with opened(folder, account) as fd:
                    info = os.fstat(fd)
                    if info.st_uid != os.getuid():
                        raise RuntimeError("Autre propriétaire.")
                    if os.path.samestat(info, repo.stat()):
                        raise RuntimeError("Ce dossier est lui-même le dépôt actif.")
                    items = []
                    for name in sorted(os.listdir(fd)):
                        path = Path(folder) / name
                        item = os.stat(name, dir_fd=fd, follow_symlinks=False)
                        contains_repo = (item.st_dev, item.st_ino) in ancestors
                        items.append(Entry(path, identity(info), identity(item), contains_repo))
                    found.extend(items)
            except (OSError, RuntimeError) as error:
                reason = error.strerror if isinstance(error, OSError) else str(error)
                print(f"Exclu  {display(folder)} ({reason})", file=sys.stderr)
    return found


def check(fd, name, expected):
    info = os.stat(name, dir_fd=fd, follow_symlinks=False)
    if identity(info) != expected:
        raise RuntimeError("Élément modifié depuis l’inventaire.")
    if info.st_dev != os.fstat(fd).st_dev:
        raise RuntimeError("Volume externe exclu.")
    return info


def scan(fd, name, expected):
    info = check(fd, name, expected)
    children = []
    if stat.S_ISDIR(info.st_mode):
        with opened(name, fd, expected) as child:
            for member in sorted(os.listdir(child)):
                item = os.stat(member, dir_fd=child, follow_symlinks=False)
                children.append(scan(child, member, identity(item)))
            check(fd, name, expected)
    return Node(name, expected, tuple(children))


@contextmanager
def root_fd(base, entry):
    parts = entry.path.parts
    if (len(parts) != 2 or not allowed(parts[0]) or parts[1] == ".."
            or entry.path.is_absolute()):
        raise RuntimeError("Chemin hors périmètre.")
    with opened(base) as account, opened(parts[0], account, entry.root) as root:
        yield root


def plan(base, selection):
    """Freeze each selected tree. New files will never be scheduled for deletion."""
    result = []
    for entry in sorted(selection, key=lambda e: e.contains_repo):
        with root_fd(base, entry) as fd:
            result.append((entry, scan(fd, entry.path.name, entry.identity)))
    return result


def count(node):
    return 1 + sum(count(child) for child in node.children)


def erase(fd, node):
    info = check(fd, node.name, node.identity)
    if stat.S_ISDIR(info.st_mode):
        with opened(node.name, fd, node.identity) as child:
            for member in node.children:
                erase(child, member)
            current = os.stat(node.name, dir_fd=fd, follow_symlinks=False)
            if not os.path.samestat(current, info):
                raise RuntimeError("Dossier remplacé pendant le nettoyage.")
        os.rmdir(node.name, dir_fd=fd)
    else:
        # unlink removes the directory entry, never the target of a symlink.
        os.unlink(node.name, dir_fd=fd)


def apply(base, planned):
    for entry, node in planned:
        try:
            with root_fd(base, entry) as fd:
                erase(fd, node)
        except (OSError, RuntimeError) as error:
            reason = error.strerror if isinstance(error, OSError) else str(error)
            print(f"Nettoyage interrompu  {display(entry.path)} ({reason})", file=sys.stderr)
            return False
        print(f"Supprimé  {display(entry.path)}")
    return True
