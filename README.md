# Harnais Code

Un besoin traverse le cycle complet d'un projet : produit et challenge, UX et design, architecture, développement, recette. Il en sort un projet « as code » dans un dépôt git local : application, tests, infrastructure et intégration continue en fichiers. Le harnais avance seul, et chaque décision (exigences, structure, style, prototype, architecture, validation finale) se prend sur un site de suivi, où l'on choisit aussi le modèle de chaque agent.

![Fonctionnement du harnais Code : trois équipes, onze étapes et les portes validées sur le site de suivi](schema.svg)

## Installer

Il faut Claude Code, l'accès aux modèles Claude, git et Python 3.9 ou plus (aucun paquet à installer). Un navigateur de la famille Chrome est nécessaire pour relever les sites cités en modèle.

```bash
git clone https://github.com/pejmang/Claude-harnais-Code.git
cd Claude-harnais-Code
python3 outils/installer_global.py
```

Ouvrir ensuite une nouvelle session Claude Code dans le dossier voulu et taper `/harnais-code <besoin>`. Aperçu sans rien écrire : `--dry-run`. Retrait : `--uninstall`.

## Lancer

Dans ce dossier, session Claude Code neuve :

```
/lancer un carnet d'adresses en ligne de commande avec export CSV
/lancer <besoin> validee        # le harnais attend vos réponses sur le site
/lancer reprendre <slug>
```

Après `python3 outils/installer_global.py`, la commande `/harnais-code` fait la même chose depuis n'importe quel dossier, et écrit dans `harnais-code-runs/` du dossier courant.

## Déroulé

Trois équipes se passent le relais. Une **porte** est une décision que vous prenez sur le site ; en autonomie `totale`, une porte sans réponse au bout de 10 minutes prend l'option recommandée et le note « par défaut ».

| Étape | Qui | Sortie | Contrôle |
|---|---|---|---|
| **Produit** | | | |
| 0. Références, si le besoin cite un site | `outils/reference.py`, puis l'orchestrateur dans un navigateur | `00-reference-visuelle.md`, captures `references/*.png` | relevé dans un vrai navigateur ; ce qui n'a pas été manipulé est marqué `[NON VÉRIFIÉ]` |
| 1. Cadrage | `cadreur` | `01-cadrage.md`, `scenarios.json` | format validé par script |
| 2. Challenge | `challenger`, contexte neuf | `01-challenge.md` : objections, ce qu'on retire | une révision du cadrage si « À REVOIR » |
| 3. Exigences (porte) | vous | scénarios validés, refusés, ajoutés | 2 passes au plus |
| **Design**, si le projet a des écrans | | | |
| 4. UX | `designer` | `03-ux.md`, `ux.json` : écrans clés, 3 structures, 3 directions | format validé par script |
| 5. Structure (porte) | 3 `designer` en parallèle, puis vous | 3 maquettes filaires en noir et blanc | fichiers autonomes, tous les écrans présents |
| 6. Direction visuelle (porte) | 3 `designer` en parallèle, puis vous | 3 planches de style sur la structure retenue | idem |
| 7. Prototype (porte) | `designer`, puis vous | `prototype/index.html` cliquable, `04-design.md` | une passe de correction |
| **Ingénierie** | | | |
| 8. Architecture (porte s'il y a une alternative) | `architecte`, puis vous | `02-architecture.md`, `plan.json` (3 à 8 lots, dont infra et CI) | plan validé par script |
| 9. Construction | `developpeur`, un lot à la fois | `projet/`, un commit local par lot | commande `verifier` du lot, 3 essais au plus ; `relecteur` sur les lots à risque haut |
| 10. Recette | script puis `relecteur` | preuve de chaque scénario, `03-revue.md` | une seule passe de correction |
| 11. Validation finale (porte) | vous | `99-rapport.md`, produit accepté ou corrigé | une passe de correction |

Un projet sans écran (API, outil en ligne de commande, traitement) saute les étapes 4 à 7. Les maquettes et le prototype s'affichent dans le site, dans un cadre isolé qui n'a accès ni au site ni à votre session.

## Sites cités en modèle
Quand le besoin cite une adresse web, le harnais la regarde dans un navigateur avant de cadrer, au lieu d'en lire le texte :
```bash
python3 outils/reference.py runs/<slug> https://exemple.test/
```
Le script ouvre la page sans fenêtre dans Chrome, Chromium, Edge ou Brave, prend trois captures (ordinateur, page entière, téléphone) et mesure ce qui s'y voit : thème, caractères, couleurs, composants reconnus (graphe, carte, éditeur, mini-carte), panneaux, commandes. Il ne clique sur rien. L'orchestrateur complète avec les interactions qu'il constate en manipulant la page, s'il dispose d'un navigateur. Le cadreur, le challenger, le designer et l'architecte reçoivent le relevé et les images. On reprend les principes et les comportements du site, pas son nom, son logo, ses textes ni ses images. Sans navigateur sur la machine, le relevé est marqué `[NON VÉRIFIÉ : outil absent]`.

## Site de suivi

```
python3 outils/serveur.py --runs runs
```

Adresse : `http://localhost:8787`. Le code d'accès est dans `runs/.acces` (créé au premier lancement, lisible par vous seul). Le site ne lance aucune commande : il lit l'état et n'écrit que vos réponses, vos réglages et vos consignes.

Sur le site : avancement par phase et par lot avec la sortie des vérifications, exigences à valider avec l'avis du challenger, maquettes et prototype à choisir, choix d'architecture, validation finale, modèle par rôle (haiku, sonnet, opus, fable), pause, bascule d'autonomie, consigne libre lue entre deux lots.

### Accès à distance

Par défaut le site n'écoute que sur ce Mac. Deux façons de l'ouvrir, à mettre en place vous-même :

- **Tunnel chiffré** (téléphone, autre réseau) : un outil comme Tailscale ou Cloudflare Tunnel pointé sur `localhost:8787`. Le site reste lancé sans option.
- **Réseau local** : `python3 outils/serveur.py --runs runs --distant`, puis `http://<adresse du Mac>:8787`. La connexion n'est pas chiffrée : à réserver à un réseau de confiance.

Dans les deux cas le code d'accès est demandé, et cinq erreurs bloquent les essais une minute. Pour changer le code : supprimer `runs/.acces` et relancer le site.

## Limites

- Rien n'est poussé, déployé ni appliqué. Le garde (`outils/garde.py`) refuse ces commandes aux agents et dans le plan ; c'est un filet, pas un bac à sable.
- L'infrastructure et la CI sont vérifiées avec les outils présents. Sans Docker, Terraform ou actionlint, le contrôle est structurel et le rapport l'écrit `[NON VÉRIFIÉ : outil absent]`.
- Une consigne envoyée par le site ne peut lever aucune limite.
- Un seul site par port : lancé depuis un autre dossier, le harnais global réutilise le site déjà ouvert, qui ne montre que les runs de son propre dossier.

### État des essais

- Deux projets ont été menés jusqu'au bout avec de vrais agents : une réservation de salles et un éditeur d'ontologie. L'étape Références a été ajoutée après eux : son script est testé, mais elle n'a pas encore servi dans un run complet.
- Trois défauts trouvés pendant ces essais ont été corrigés ensuite, avec un test chacun : plafond de quatre scénarios indispensables contrôlé par script, consignes du site conservées tant qu'elles ne sont pas traitées, commandes git qui modifient le dépôt refusées aux agents.

## Harnais voisin

[Claude-harnais-Maker](https://github.com/pejmang/Claude-harnais-Maker) (`/harnais`) aide à décider si une idée mérite d'être lancée : marché, business model, critique. Son rapport peut servir de besoin à celui-ci. Les deux s'installent côte à côte.

## Tests

```
python3 -m unittest discover -s outils -p "test_*.py"
```
