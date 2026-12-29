"""Inventory and remove individual files selected in the clean.sh menu."""
import os
from pathlib import Path
import re
import stat
import sys
from contextlib import contextmanager
from typing import NamedTuple


# Only literal paths relative to the login account, plus the two AWS caches below.
FILES = {
    "Historique des commandes": (".bash_history", ".zsh_history"),
    "Réglages locaux": (".bashrc.local", ".bash_profile.local", ".gitconfig.local"),
    "Identifiants Git": (".git-credentials", ".config/git/credentials"),
    "GitHub CLI": (".config/gh/hosts.yml", ".config/gh/config.yml"),
    "AWS": (".aws/credentials", ".aws/config"),
    "Kubernetes": (".kube/config",),
    "Docker": (".docker/config.json",),
    "Terraform": (".terraform.d/credentials.tfrc.json",),
    "SSH": (".ssh/config", ".ssh/known_hosts", ".ssh/known_hosts.old"),
    "Clés SSH (vérifier la sauvegarde des clés privées avant suppression)": tuple(
        ".ssh/id_" + kind + suffix
        for kind in ("ed25519", "rsa", "ecdsa", "ed25519_sk", "ecdsa_sk", "dsa")
        for suffix in ("", ".pub")
    ),
}
AWS_CACHES = (".aws/cli/cache", ".aws/sso/cache")


class Candidate(NamedTuple):
    path: Path
    snapshot: tuple


@contextmanager
def directory(base, relative):
    """Walk one component at a time without ever following a symlink."""
    flags = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY
    fd = os.open(base, flags)
    try:
        for part in relative.parts:
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def snapshot(fd, name):
    info = os.stat(name, dir_fd=fd, follow_symlinks=False)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid():
        return None
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def inventory(base):
    groups = dict(FILES)
    warnings = set()
    for cache in AWS_CACHES:
        try:
            with directory(base, Path(cache)) as fd:
                groups["Sessions AWS dans ~/" + cache] = [
                    cache + "/" + name for name in sorted(os.listdir(fd))
                    if re.fullmatch(r"[a-f0-9]{40}\.json", name)
                ]
        except FileNotFoundError:
            continue
        except OSError:
            warnings.add("~/" + cache + " (accès impossible ou lien)")
    found = []
    for group, paths in groups.items():
        first = True
        for item in paths:
            path = Path(item)
            try:
                with directory(base, path.parent) as fd:
                    identity = snapshot(fd, path.name)
            except FileNotFoundError:
                continue
            except OSError:
                warnings.add("~/" + item + " (accès impossible ou lien parent)")
                continue
            if identity is None:
                warnings.add("~/" + item + " (lien, dossier, fichier spécial ou autre propriétaire)")
                continue
            if first:
                print(f"\n{group}")
                first = False
            found.append(Candidate(path, identity))
            print(f"  {len(found):2}  ~/{path}")
    if warnings:
        print("\nExclus de la sélection")
        for warning in sorted(warnings):
            print("  " + warning)
    return found


def selection(answer, count):
    if not answer.strip():
        return set()
    indices = set()
    for part in re.split(r"[\s,]+", answer.strip()):
        match = re.fullmatch(r"([0-9]+)(?:-([0-9]+))?", part)
        if not match:
            raise ValueError
        left = int(match[1])
        right = int(match[2]) if match[2] else left
        if not 1 <= left <= right <= count:
            raise ValueError
        indices.update(range(left, right + 1))
    return indices


def remove(base, selected):
    removed = 0
    for target in selected:
        path = target.path
        try:
            with directory(base, path.parent) as fd:
                if snapshot(fd, path.name) != target.snapshot:
                    print(f"Conservé (modifié depuis la sélection)  ~/{path}", file=sys.stderr)
                    continue
                os.unlink(path.name, dir_fd=fd)
                removed += 1
        except OSError as error:
            print(f"Échec  ~/{path} ({error.strerror})", file=sys.stderr)
            continue
        print(f"Supprimé  ~/{path}")
    print(f"\n{removed} suppression(s) sur {len(selected)} fichier(s) sélectionné(s).")
    return 0 if removed == len(selected) else 1
