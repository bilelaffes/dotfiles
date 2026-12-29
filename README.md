# Environnement personnel — macOS et Linux

Ce dépôt permet de retrouver son environnement Bash, Git et VS Code et ses outils de développement sur une nouvelle machine. Les réglages propres à une organisation restent dans des fichiers locaux. Les assistants IA sont exclus de l'installation.

## Quelle commande lancer ?

Lancer les commandes depuis le dossier du dépôt, avec son compte utilisateur et sans `sudo`.

| Besoin | Commande | Effet |
| --- | --- | --- |
| [Préparer une nouvelle machine](#installer-sur-une-nouvelle-machine) | `./bootstrap.sh` | Installe les prérequis manquants puis lance l'installation complète. |
| [Prévoir les changements](#lire-la-simulation) | `./install.sh --dry-run` | Affiche les outils détectés, les installations et les liens prévus. |
| Installer ou compléter l'environnement | `./install.sh` | Ajoute les outils manquants et applique les configurations. |
| Appliquer uniquement les réglages | `./install.sh --configs-only` | Sauvegarde les fichiers existants, crée les liens et configure Git. |
| [Préparer le départ](#nettoyer-le-poste-avec-cleansh) | `./clean.sh --dry-run` | Permet de simuler la sélection sans rien supprimer. |
| Nettoyer le poste | `./clean.sh` | Demande quoi retirer puis exige une confirmation avant d'agir. |

Pour consulter les options, utiliser `./install.sh --help` ou `./clean.sh --help`.

## Ce qui est installé

- Bash 5 ou plus récent, `bash-completion`, fzf, historique en ajout (`histappend`) et prompt personnel sur trois lignes.
- Git et GitHub CLI (`gh`), jq, yq (Mike Farah), tree et wget.
- Go, gopls et golangci-lint. Rust stable avec Cargo, Clippy, rustfmt et rust-analyzer si aucune installation Rust n'existe déjà.
- Terraform, Terragrunt, kubectl, Helm 3, Helmfile, k9s, Kustomize, kubeconform et kops.
- AWS CLI, authentification IAM Kubernetes, Cilium/Hubble, SOPS et Gitleaks.
- Client Docker, Compose et assistant d'authentification ECR. Le moteur Docker se configure séparément.
- VS Code avec le thème Flatland Monokai, les icônes Material et les extensions de [`packages.json`](packages.json). Le terminal intégré conserve 100 000 lignes de sortie, avec la sensibilité de la molette à 3 et l'accélération graphique désactivée. Dans ce terminal, `Maj+Entrée` envoie la séquence Échap puis Entrée.

### Docker en local

Quand on lance `docker run`, le client `docker` envoie la demande au moteur Docker, le service qui crée et exécute les conteneurs. Le dépôt n'installe ni ne démarre ce service. Sur macOS, [Docker Desktop](https://docs.docker.com/desktop/) fournit un moteur local.

Pour vérifier la connexion au moteur du contexte actif, lancer `docker version`. Une section `Server` avec un numéro de version indique que le moteur répond. Si seul le client répond, vérifier que le moteur est démarré et que `docker context show` désigne le contexte voulu. La commande `docker --version` vérifie uniquement le client.

## Installer sur une nouvelle machine

Le socle CLI utilise [Homebrew sur macOS et Linux](https://docs.brew.sh/Homebrew-on-Linux). Linux doit être une distribution compatible avec Homebrew, avec Bash, curl, Git et ses outils de compilation installés. Sur Debian/Ubuntu, les prérequis usuels sont `build-essential procps curl file git`. Sur macOS, installer les outils de ligne de commande Apple si nécessaire (`xcode-select --install`).

```bash
git clone https://github.com/bilelaffes/dotfiles.git "$HOME/dotfiles" &&
  cd "$HOME/dotfiles"
```

Si les prérequis manquent, exécuter `./bootstrap.sh`. Le script installe Homebrew depuis son installateur officiel s'il manque, puis Python 3.9+ si nécessaire, et lance immédiatement l'installation complète. Ces prérequis peuvent demander des droits administrateur. Homebrew et Python sont conservés à la désinstallation.

Si Homebrew et Python 3.9+ sont déjà disponibles, commencer par la simulation.

```bash
./install.sh --dry-run
```

Après avoir [lu la simulation](#lire-la-simulation), lancer `./install.sh` pour appliquer les changements.

Sur **macOS**, le script installe VS Code sauf s'il trouve déjà l'application ou la commande `code`. Sur **Linux**, installer [VS Code](https://code.visualstudio.com/docs/setup/linux) avec le gestionnaire de la distribution avant l'installation complète et rendre la commande `code` accessible. Si le script ne trouve pas la commande, il applique les autres réglages et signale que les extensions ont été ignorées. Rendre `code` accessible puis relancer l'installation.

Pour installer uniquement les fichiers de configuration, utiliser la commande suivante. Python 3.9+ suffit pour créer les liens. Git doit aussi être disponible pour configurer `~/.gitconfig`. Ce mode ne requiert pas Homebrew.

```bash
./install.sh --configs-only
```

Ajouter `--no-vscode` pour ignorer l'application, les extensions et les réglages VS Code. Les options `--dry-run` et `--configs-only` peuvent se combiner. Avec l'une ou l'autre, `bootstrap.sh` passe directement à `install.sh` sans installer les prérequis.

### Lire la simulation

L'installateur parcourt [`packages.json`](packages.json). Il vérifie d'abord les paquets Homebrew, puis cherche les commandes dans les chemins absolus du `PATH` et dans les répertoires ajoutés par le profil Bash (`~/.local/bin`, `~/go/bin`, `~/.docker/bin` et `~/.cargo/bin` ou `$CARGO_HOME/bin`). Les liens valides vers des exécutables comptent. Les alias, les liens cassés et les fichiers non exécutables sont ignorés.

| Message de `./install.sh --dry-run` | Interprétation |
| --- | --- |
| `Already installed` | Homebrew ou VS Code signale que le paquet ou l'extension existe déjà. |
| `Keep existing … (not managed)` | Le script conserve l'outil trouvé et ne l'ajoute pas à la liste des outils à désinstaller. |
| `Rust preserved` | Le script a détecté un environnement Rust existant et le laisse intact. |
| `Install formulae`, `Install casks`, `Install extensions` | Le script prévoit d'installer un outil, une application macOS ou une extension VS Code. |
| `Link … (back up existing target)` | L'installation sauvegardera la destination existante avant de créer le lien. |

Le script reconnaît par exemple `kubectl` pour `kubernetes-cli`, `aws` pour `awscli` et `docker compose` ou `docker-compose` pour Compose. Pour Bash, Helm et yq installés hors Homebrew, il vérifie aussi la compatibilité avec Bash 5 ou plus récent, Helm 3 et yq 4 de Mike Farah. Homebrew peut encore installer ses propres dépendances.

Lors de la première installation, la présence de `~/.cargo`, de `~/.rustup`, d'une variable `CARGO_HOME` ou `RUSTUP_HOME` renseignée ou d'une commande `cargo`, `rustc` ou `rustup` suffit pour conserver Rust tel quel. Si l'installation dédiée est nécessaire, le script utilise `rustup` via Homebrew et place Rust dans `~/.local/share/dotfiles/rust/`.

**Même si aucun paquet ne manque**, l'installation applique les configurations. Vérifier les lignes `Link` et `Add personal Git include` avant de continuer. Les réglages et raccourcis VS Code existants seront sauvegardés puis remplacés en entier, sans fusion.

### Vérifier Bash et Git après installation

Fermer puis rouvrir le terminal. Dans un terminal Bash, `printf '%s\n' "$BASH_VERSION"` doit afficher une version 5 ou plus récente. Le shell enregistré du compte reste inchangé. Si Bash est trop ancien, le profil tente de lancer un Bash compatible. Sur un compte macOS utilisant Zsh, choisir `/bin/bash -l` comme commande du terminal. Le profil intégré VS Code est configuré pour cela.

| Fonction | Utilisation |
| --- | --- |
| Historique | `histappend` ajoute les commandes au fichier d'historique à la fermeture de Bash. Les terminaux ouverts ne se synchronisent pas en continu. Vérifier avec `shopt histappend`. |
| Recherche avec fzf | `Ctrl+R` recherche une commande dans l'historique disponible, `Ctrl+T` insère un chemin et `Alt+C` change de dossier. |
| Complétion | Utiliser `Tab` après une commande comme `git`, `kubectl`, `terraform` ou `go`. L'alias `k` lance `kubectl` quand il est disponible. |
| Branche et dépôt distant | Le prompt affiche la branche dans un dépôt Git. `git branch -vv` montre les branches suivies et `git remote -v` les adresses des dépôts distants. |

Le [profil Bash portable](shell/bashrc) charge [les complétions](shell/config/completions.bash) et [le prompt](shell/config/prompt.bash). Ces deux fichiers recherchent `git-completion.bash` et `git-prompt.sh` ou leurs équivalents fournis par Git, Homebrew, les outils de développement Apple ou la distribution Linux. Le dépôt ne copie pas les scripts personnels de `~/.config/shell/`.

Si le script de prompt manque, Bash interroge directement Git pour afficher la branche. La complétion Git dépend des fichiers présents sur la machine. Pour la tester, saisir `git che` puis appuyer sur `Tab`. La commande `complete -p git` permet ensuite de vérifier son enregistrement.

## Fichiers personnels et réglages locaux

| Source dans le dépôt | Destination |
| --- | --- |
| `shell/bashrc` | `~/.bashrc` |
| `shell/bash_profile` | `~/.bash_profile` |
| `shell/inputrc` | `~/.inputrc` |
| `shell/config/` | `~/.config/personal-shell` |
| `git/config` et `git/ignore` | `~/.config/personal-git/` |
| `vscode/settings.json` et `vscode/keybindings.json` | Réglages et raccourcis dans `~/Library/Application Support/Code/User/` sur macOS ou `~/.config/Code/User/` sous Linux |

Les destinations sont des liens vers le dépôt. Conserver le dossier cloné tant que l'environnement est installé. Modifier un fichier lié modifie donc le fichier versionné. Relire `git diff` avant de publier les changements.

Les anciens fichiers sont sauvegardés dans `~/.local/state/dotfiles/backups/`. Ils ne sont pas chargés automatiquement. Pour conserver une intégration propre au poste, reporter les lignes utiles dans le fichier local correspondant.

Les modèles de [`examples/`](examples/) sont à copier et à personnaliser uniquement si nécessaire. L'installateur ne crée pas ces fichiers locaux. Les modes de nettoyage `--configs-only` et `--purge-tools` les conservent. Le menu principal et `--files-only` permettent de les supprimer individuellement.

| Fichier local | Usage |
| --- | --- |
| `~/.bashrc.local` | Alias, fonctions et intégrations de l'entreprise dans le terminal interactif. |
| `~/.bash_profile.local` | Variables propres à la machine, chargées à l'ouverture d'un shell de connexion. |
| `~/.gitconfig.local` | Nom, adresse e-mail et éventuelles règles `includeIf` pour choisir une identité par dossier. |

L'installateur ajoute un bloc `include` à `~/.gitconfig` si nécessaire et crée le fichier s'il manque. Si un autre outil gère ce fichier par un lien symbolique, ajouter manuellement l'inclusion de `~/.config/personal-git/config` dans la configuration gérée par cet outil. Le [fichier Git du dépôt](git/config) active une liste globale de fichiers ignorés et charge `~/.gitconfig.local` s'il existe.

Les configurations SSH, AWS, Kubernetes et Docker, les comptes, jetons, clés et historiques restent hors du dépôt. Les extensions VS Code sont réinstallées depuis leurs identifiants, sans copier leurs connexions, caches ou comptes.

## Nettoyer le poste avec clean.sh

Depuis le dépôt, commencer par la simulation. Les choix ne sont pas enregistrés. Pour appliquer le nettoyage, relancer sans `--dry-run`, refaire la sélection et la confirmer.

```bash
./clean.sh --dry-run
```

Sans option, `clean.sh` affiche un seul menu pour les configurations, les outils, les fichiers locaux et les dossiers. **Rien n'est sélectionné par défaut.** Même si le dépôt a seulement été cloné, les fichiers et dossiers personnels restent disponibles dans le menu.

> **Avant de confirmer**, sauvegarder les fichiers à garder et vérifier les dossiers synchronisés. Une suppression est définitive, sans passage par la corbeille, et peut se propager aux autres appareils et au cloud. Le script ne remet pas la machine à son état d'usine.

| Pour limiter le nettoyage | Commande |
| --- | --- |
| Restaurer les configurations précédentes et garder les outils | `./clean.sh --configs-only` |
| Restaurer les configurations et désinstaller les outils ajoutés par le dépôt | `./clean.sh --purge-tools` |
| Choisir uniquement des fichiers locaux (historiques, SSH, AWS, etc.) | `./clean.sh --files-only` |

Ces trois options sont exclusives. Chacune accepte `--dry-run`. Les deux premières ignorent les dossiers et fichiers personnels. Pour voir précisément quels outils seraient désinstallés, lancer `./clean.sh --purge-tools --dry-run`.

Avec le menu principal, `--configs-only` ou `--purge-tools`, ajouter `--no-vscode` pour conserver les liens, l'application et les extensions VS Code. Le mode `--files-only` ignore déjà les dossiers et l'installation. Il refuse donc `--no-vscode`.

### Choisir les éléments à retirer dans le menu

1. Saisir les numéros à retirer, par exemple `1 3,5-7`. Entrée sans sélection garde tout. Si une installation est enregistrée, choisir au plus une des deux options de désinstallation.
2. Pour chaque dossier choisi, taper `TOUT` pour retirer son contenu affiché, saisir seulement certains numéros ou appuyer sur Entrée pour le garder. Chaque sous-dossier choisi est supprimé avec son contenu, y compris les fichiers cachés, les dépôts Git et les modifications non publiées.
3. Vérifier le récapitulatif. La simulation s'arrête ici. En mode réel, seule la saisie exacte de **`SUPPRIMER`** confirme l'ensemble des opérations. Entrée annule.

Hors terminal interactif, seule la simulation est disponible. Elle affiche un inventaire sans demander de sélection. Le script traite d'abord la désinstallation, puis les fichiers locaux et enfin les dossiers. Un conflit de désinstallation préserve les fichiers personnels et les dossiers. Si le retrait des fichiers locaux échoue, les dossiers sont conservés. Les opérations déjà effectuées ne sont pas annulées.

### Configurations et outils

La désinstallation utilise l'inventaire local `~/.local/state/dotfiles/state.json`. Sans cet inventaire, les modes `--configs-only` et `--purge-tools` ne retirent rien. Le menu principal permet toujours de sélectionner des fichiers et des dossiers personnels. Le fichier `packages.json` sert à l'installation et ne suffit jamais à déclencher une suppression.

| Éléments | `--configs-only` | `--purge-tools` |
| --- | --- | --- |
| Fichiers Bash, Readline, Git, réglages et raccourcis VS Code | Retire les liens créés et remet les originaux sauvegardés | Idem |
| `~/.gitconfig` | Retire seulement le bloc ajouté. Supprime le fichier uniquement si le script l'avait créé et qu'il est désormais vide | Idem |
| Paquets Homebrew, extensions et application VS Code sur macOS | Conservés | Retire uniquement les éléments ajoutés et suivis par l'installateur |
| Rust installé par le dépôt | Conservé | Retire tout le dossier Rust dédié, y compris les outils ajoutés ensuite avec Cargo |
| Homebrew, Python, inventaire et sauvegardes restantes | Conservés | Conservés |

Les commandes externes détectées et les extensions déjà installées ne sont pas ajoutées à l'inventaire de suppression. Un paquet Homebrew ajouté par le dépôt reste identifié par son nom, même s'il est mis à jour ou réinstallé manuellement. La purge est refusée si le préfixe Homebrew a changé. Elle ne lance aucun nettoyage global des dépendances. Un paquet nécessaire à un autre peut rester installé. Le script le signale et conserve son suivi pour une prochaine tentative.

Rust préexistant est conservé. Seul l'environnement créé dans `~/.local/share/dotfiles/rust/` avec son marqueur de propriété peut être retiré.

Si un lien a été remplacé manuellement, la désinstallation conserve le nouveau fichier et sa sauvegarde. Après avoir mis ses modifications de côté, déplacer le fichier en conflit puis relancer `./clean.sh --configs-only` pour restaurer l'original. Ne pas effacer l'inventaire avant d'avoir terminé.

Les sauvegardes restaurées reprennent leur emplacement initial. L'inventaire, la copie éventuelle de l'ancien `.gitconfig` et les sauvegardes en conflit restent hors Git. La restauration peut réactiver les anciens réglages professionnels.

### Fichiers locaux

Le menu principal et `./clean.sh --files-only` affichent les chemins existants sans lire leur contenu. Chaque fichier est sélectionnable séparément.

| Fichiers proposés séparément | Portée |
| --- | --- |
| Historique | `~/.bash_history`, `~/.zsh_history` |
| Réglages locaux | `~/.bashrc.local`, `~/.bash_profile.local`, `~/.gitconfig.local` |
| Git et GitHub CLI | `~/.git-credentials`, `~/.config/git/credentials`, `~/.config/gh/hosts.yml`, `~/.config/gh/config.yml` |
| AWS | `~/.aws/credentials`, `~/.aws/config` et les fichiers JSON nommés par 40 caractères hexadécimaux minuscules dans `~/.aws/cli/cache/` et `~/.aws/sso/cache/` |
| Kubernetes, Docker et Terraform | `~/.kube/config`, `~/.docker/config.json`, `~/.terraform.d/credentials.tfrc.json` |
| SSH | `~/.ssh/config`, `known_hosts`, `known_hosts.old`, clés standard `id_ed25519`, `id_rsa`, `id_ecdsa`, `id_ed25519_sk`, `id_ecdsa_sk`, `id_dsa` et leurs fichiers `.pub` dans `~/.ssh/` |

Pour ces fichiers, le script exclut les liens symboliques, les chemins qui en traversent, les fichiers avec plusieurs liens physiques et ceux d'un autre propriétaire. Il vérifie chaque fichier juste avant sa suppression. Si un volume est monté sous l'un de ces chemins, ses fichiers peuvent être proposés. La vérification des points de montage concerne le nettoyage des dossiers décrit ci-dessous.

Un fichier peut regrouper plusieurs comptes ou profils. Ne sélectionner une clé privée SSH que si elle n'est plus nécessaire sur cette machine et qu'une copie existe si besoin. La suppression des fichiers ne révoque aucun accès et ne vide ni les trousseaux ni les sessions des applications. Les terminaux ouverts peuvent réécrire leur historique à la fermeture. Pour Bash, fermer les autres sessions puis exécuter `unset HISTFILE` dans la dernière avant le nettoyage si l'historique doit être retiré.

### Dossiers et projets

Seul le menu principal propose de vider les dossiers suivants. Le script reconnaît les noms directement sous le répertoire utilisateur, sans distinction de casse. Il conserve les dossiers racines.

| Choix | Dossiers reconnus |
| --- | --- |
| Documents, Téléchargements et Bureau | `Documents`, `Downloads`, `Download`, `Téléchargements`, `Desktop`, `Bureau` |
| Images, Musique, Vidéos et Public | `Pictures`, `Images`, `Music`, `Musique`, `Movies`, `Videos`, `Vidéos`, `Public`. Cela peut inclure une photothèque complète. |
| Projets | `Projects`, `Projets`, `Dev`, `Development`, `Developer`, `Workspace`, `Workspaces`, `Code`, `src`, `Repos`, `Repositories`, `Git`, `GitHub`, `GitLab` |

**Le sort du dépôt dépend de son emplacement.**

| Emplacement du clone actif | Effet du nettoyage |
| --- | --- |
| `~/dotfiles` (emplacement conseillé) | Hors des dossiers reconnus, il reste en place. |
| `~/Documents/dotfiles` | `TOUT` dans Documents l'exclut. Le menu principal propose le clone séparément. |
| `~/Documents/Projets/dotfiles` | L'entrée séparée est **tout le dossier `~/Documents/Projets`**, y compris les autres projets. Omettre ce numéro pour les conserver. |

L'entrée contenant le dépôt actif est supprimée en dernier, uniquement si son numéro a été sélectionné. Si une installation est enregistrée, il faut aussi sélectionner la restauration des configurations, VS Code compris.

Une racine qui est un lien symbolique est exclue. Dans une sélection, les liens sont retirés sans suivre leur cible. Le script ne parcourt pas les autres volumes. Il arrête la suppression des dossiers en cas d'erreur ou de modification détectée.

Le script ne distingue pas les fichiers présents à la livraison des fichiers ajoutés ensuite dans les dossiers choisis. Le compte utilisateur, les applications non suivies, les trousseaux, les sessions, les sauvegardes restantes de l'installateur et les autres données hors sélection restent sur la machine.

## Faire évoluer le dépôt

1. Modifier les fichiers personnels dans `shell/`, `git/` ou `vscode/`.
2. Ajouter ou retirer les outils dans [`packages.json`](packages.json). Si le nom de la commande diffère de celui de la formule, compléter aussi `COMMANDS` dans [`scripts/manage.py`](scripts/manage.py) pour reconnaître les installations externes.
3. Lancer les vérifications ci-dessous et examiner `git status --short` et `git diff`.
4. Enregistrer et pousser les changements une fois relus.
5. Sur une autre machine, lancer `git pull --ff-only`, puis `./install.sh --dry-run` et enfin `./install.sh`.

Une nouvelle installation ajoute les outils manquants et conserve les liens déjà en place, sans recréer les sauvegardes. Retirer un outil de `packages.json` laisse son installation et son suivi local en place jusqu'à la purge. Les composants Rust sont choisis à la première installation de l'environnement dédié. Après avoir déplacé un clone, relancer `./install.sh` depuis son nouveau chemin pour actualiser les liens.

## Vérifier sans toucher à son environnement

```bash
python3 -B -m unittest discover -s tests -v
```

Les tests utilisent des dossiers temporaires explicites et des faux gestionnaires de paquets. Ils couvrent notamment la restauration, les réinstallations, les conflits et la propriété des outils. Ils ne téléchargent rien et ne contactent aucun cluster.

Pour essayer les liens dans un dossier temporaire, exécuter ces commandes dans le même terminal. La dernière simule leur retrait.

```bash
essai="$(mktemp -d)" &&
  ./install.sh --configs-only --target-home "$essai" &&
  ./clean.sh --configs-only --target-home "$essai" --dry-run
```

Pour restaurer le dossier de test, relancer la dernière commande sans `--dry-run` et confirmer. Seul `--configs-only` accepte un dossier alternatif. Pendant les simulations, les outils interrogés peuvent écrire dans leurs caches ou journaux.
