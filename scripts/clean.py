"""Single interactive entry point for restoring settings and cleaning a workstation."""
import argparse
import os
from pathlib import Path
import pwd
import subprocess
import sys

# The launcher runs Python in isolated mode. Only import helpers from this clone.
if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import clean_tree
import manage
import offboard


def uninstall(base, repo, *, dry_run, purge, no_vscode, previous):
    """Stop on conflicts before removing tools, personal files or projects."""
    manager = manage.Manager(repo, base, dry_run=dry_run, no_vscode=no_vscode)
    with manager.locked(create=False):
        if not manager.state_file.exists() or manage.fingerprint(manager.state_file) != previous:
            raise RuntimeError("L’inventaire d’installation a changé. Relancer la simulation.")
        manager.restore_configs()
        if purge and not manager.problems:
            manager.purge_tools()
        if manager.problems:
            raise RuntimeError("Désinstallation incomplète. Les dossiers et le dépôt sont conservés.")


def show_items(entries):
    for number, entry in enumerate(entries, 1):
        print(f"  {number:3}  {clean_tree.display(entry.path)}")


def choose(prompt, count, allow_all=False):
    answer = input(prompt)
    if allow_all and answer == "TOUT":
        return set(range(1, count + 1))
    return offboard.selection(answer, count)


def folder_menu(base, repo, offset):
    groups = {}
    clone = None
    for entry in clean_tree.discover(base, repo):
        if entry.contains_repo:
            clone = entry
        else:
            groups.setdefault(entry.path.parent, []).append(entry)
    folders = {}
    if groups:
        print("\nDossiers (choix du contenu à l’étape suivante, dépôt actif séparé)")
        for folder, entries in groups.items():
            offset += 1
            folders[offset] = entries
            label = "élément direct" if len(entries) == 1 else "éléments directs"
            print(f"  {offset:2}  {clean_tree.display(folder)}/  ({len(entries)} {label})")
    if clone:
        offset += 1
        print(f"\n  {offset:2}  {clean_tree.display(clone.path)}  [contient ce dépôt, supprimé en dernier]")
    return folders, clone, offset


def run(base, repo, dry_run, interactive, *, files_only=False, configs_only=False,
        purge_tools=False, no_vscode=False):
    if not dry_run and not interactive:
        print("Un terminal interactif est requis pour nettoyer. Utiliser --dry-run pour l’inventaire.",
              file=sys.stderr)
        return 2
    print("SIMULATION — aucune suppression." if dry_run else "NETTOYAGE — confirmation avant application")
    environment_only = configs_only or purge_tools
    full_menu = not (environment_only or files_only)
    if full_menu:
        print("Les dossiers synchronisés peuvent aussi être effacés dans le cloud.")
        print("La sélection inclut les fichiers cachés, .git et les modifications non publiées.")
    if not environment_only:
        print("Rien n’est sélectionné par défaut. Un fichier peut contenir plusieurs comptes.")
        print("Aucun accès distant ne sera révoqué. Les trousseaux restent en place.")
    files = [] if environment_only else offboard.inventory(base)
    number = len(files)
    folders, clone, clone_number = {}, None, None
    if full_menu:
        folders, clone, number = folder_menu(base, repo, number)
        if clone:
            clone_number = number

    recorded = restore_number = purge_number = None
    if not files_only:
        manager = manage.Manager(repo, base, dry_run=True, no_vscode=no_vscode)
        manager.load()
        print("\nEnvironnement installé par le dépôt")
        if manager.state_file.exists():
            recorded = manage.fingerprint(manager.state_file)
            if full_menu:
                number += 1
                restore_number = number
                print(f"  {number:2}  Désinstaller les configurations et garder les outils")
                number += 1
                purge_number = number
                print(f"  {number:2}  Restaurer les configurations et retirer aussi les outils suivis")
        else:
            print("Aucune installation enregistrée sur ce compte.")
            if environment_only:
                return 0
    if not number and not environment_only:
        print("Aucun élément disponible.")
        return 0
    if not interactive and not environment_only:
        if recorded:
            uninstall(base, repo, dry_run=True, purge=True, no_vscode=no_vscode, previous=recorded)
        for entries in folders.values():
            print(f"\nContenu proposé sous {clean_tree.display(entries[0].path.parent)}")
            show_items(entries)
        print("\nInventaire uniquement. Relancer dans un terminal pour choisir.")
        return 0

    try:
        choices = set() if environment_only else choose(
            "\nNuméros à retirer (ex. 1 3,5-7) ou Entrée pour tout garder : ", number)
        if restore_number in choices and purge_number in choices:
            print("Choisir une seule des deux options de désinstallation. Aucune opération lancée.",
                  file=sys.stderr)
            return 2
        selected_files = [item for i, item in enumerate(files, 1) if i in choices]
        purge = purge_tools or purge_number in choices
        restore = configs_only or purge or restore_number in choices
        if clone_number in choices and recorded and (not restore or no_vscode):
            raise RuntimeError("Restaurer aussi les configurations, y compris VS Code, avant de retirer le dépôt.")
        selection = []
        for index, entries in folders.items():
            if index not in choices:
                continue
            print(f"\nContenu de {clean_tree.display(entries[0].path.parent)} (numéros propres à ce dossier)")
            show_items(entries)
            indices = choose("TOUT pour vider cette liste, numéros à retirer, ou Entrée pour la garder : ",
                             len(entries), allow_all=True)
            selection.extend(entries[i - 1] for i in sorted(indices))
        if clone_number in choices:
            selection.append(clone)
    except ValueError:
        print("Sélection invalide. Aucune opération lancée.", file=sys.stderr)
        return 2
    except (KeyboardInterrupt, EOFError):
        print("\nAnnulé. Aucune opération lancée.")
        return 0
    if not (selection or selected_files or restore):
        print("Tout est conservé.")
        return 0

    if selection:
        print("\nVérification du contenu sélectionné…", flush=True)
    planned = clean_tree.plan(base, selection) if selection else []
    print("\nRécapitulatif des opérations sélectionnées")
    if restore:
        print("  Restaurer les configurations" + (" et retirer les outils suivis." if purge else " uniquement."))
        if no_vscode:
            print("  Conserver VS Code, ses réglages et ses extensions.")
        uninstall(base, repo, dry_run=True, purge=purge, no_vscode=no_vscode, previous=recorded)
    for item in selected_files:
        print(f"  Supprimer  ~/{item.path}")
    if any(item.path.name in (".bash_history", ".zsh_history") for item in selected_files):
        print("  Les terminaux ouverts peuvent réécrire leur historique en quittant.")
    for entry, node in planned:
        label = " [DÉPÔT ACTIF INCLUS]" if entry.contains_repo else ""
        total = clean_tree.count(node)
        detail = f" ({total} éléments)" if total > 1 else ""
        print(f"  Supprimer  {clean_tree.display(entry.path)}{detail}{label}")
    if dry_run:
        print("Simulation terminée. Aucun changement. La sélection ne sera pas enregistrée.")
        return 0

    if planned or selected_files:
        print("\nSuppression définitive sans corbeille. Vérifier les sauvegardes et la synchronisation cloud.")
    try:
        confirmed = input("Taper SUPPRIMER pour confirmer, ou Entrée pour annuler : ") == "SUPPRIMER"
    except (KeyboardInterrupt, EOFError):
        confirmed = False
    if not confirmed:
        print("Annulé. Aucune opération lancée.")
        return 0

    if restore:
        uninstall(base, repo, dry_run=False, purge=purge, no_vscode=no_vscode, previous=recorded)
    if selected_files and offboard.remove(base, selected_files):
        print("Nettoyage incomplet. Les dossiers sont conservés.", file=sys.stderr)
        return 1
    if planned and not clean_tree.apply(base, planned):
        return 1
    print("Nettoyage terminé pour la sélection.")
    return 0



def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="clean.sh", allow_abbrev=False,
        description="Sans option, choisir les configurations, outils, fichiers et dossiers à retirer.",
    )
    parser.add_argument("--dry-run", action="store_true", help="prévisualiser sans rien supprimer")
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument("--configs-only", action="store_true", help="restaurer seulement les configurations")
    scope.add_argument("--purge-tools", action="store_true",
                       help="restaurer les configurations et désinstaller les outils suivis")
    scope.add_argument("--files-only", action="store_true",
                       help="choisir seulement des fichiers locaux (historiques, SSH, AWS…)")
    parser.add_argument("--no-vscode", action="store_true", help="conserver VS Code et ses réglages")
    parser.add_argument("--target-home", type=Path, help="dossier de test, uniquement avec --configs-only")
    args = parser.parse_args(argv)
    if args.target_home is not None and not args.configs_only:
        parser.error("--target-home exige --configs-only.")
    if args.files_only and args.no_vscode:
        parser.error("--files-only exclut déjà VS Code.")
    if os.geteuid() == 0 or os.getuid() != os.geteuid():
        parser.error("Lancer avec le compte utilisateur, sans sudo.")
    base = Path(pwd.getpwuid(os.getuid()).pw_dir)
    if args.target_home is not None:
        base = args.target_home.absolute()
    elif not base.samefile(Path.home()):
        parser.error("Le dossier utilisateur ne correspond pas au compte courant.")
    if (not base.is_absolute() or base == Path("/") or base.is_symlink() or not base.is_dir()
            or base.stat().st_uid != os.getuid()):
        parser.error("Dossier utilisateur non pris en charge.")
    repo = Path(__file__).resolve().parents[1]
    # The current working directory may itself be part of the selection.
    os.chdir(base)
    try:
        return run(base, repo, args.dry_run, sys.stdin.isatty() and sys.stdout.isatty(),
                   files_only=args.files_only, configs_only=args.configs_only,
                   purge_tools=args.purge_tools, no_vscode=args.no_vscode)
    except (KeyboardInterrupt, EOFError):
        print("\nInterrompu. Les opérations déjà effectuées restent appliquées.", file=sys.stderr)
        return 1
    except (OSError, RuntimeError, ValueError, subprocess.CalledProcessError) as error:
        print(f"Nettoyage interrompu. {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
