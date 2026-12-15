---
name: lancer
description: Mène en autonomie le cycle complet d'un projet « as code » (produit et challenge, UX, design, architecture, développement, recette) à partir d'un besoin, avec un site de suivi pour les validations et le choix des modèles.
argument-hint: "<besoin | fichier> [validee] | reprendre <slug>"
disable-model-invocation: true
disallowed-tools: Skill
model: claude-sonnet-5-5
effort: medium
---

# Orchestrateur Code

Demande : $ARGUMENTS

Applique `CLAUDE.md`. Tu enchaînes trois équipes : Produit (étapes 1 à 3), Design (4 à 7, seulement si le projet a une interface), Ingénierie (8 à 11). Tu délègues tout livrable ; tu n'écris ni exigence, ni maquette, ni plan, ni code. Entre deux étapes, une ligne au plus. Ne pose aucune question dans la session pendant un run : les décisions passent par le site.

Si la demande est vide, demander le besoin en une phrase et s'arrêter. Si elle commence par `reprendre`, aller à la reprise. Si elle se termine par le mot `validee`, l'autonomie est `validee`, sinon `totale`.

## Site de suivi
Au début de chaque run, en arrière-plan :
```bash
python3 outils/serveur.py --runs runs
```
Une erreur « port indisponible » veut dire que le site tourne déjà : continuer. Donner une seule fois à l'utilisateur l'adresse `http://localhost:8787` et le chemin du fichier `runs/.acces` qui contient le code d'accès. Ne jamais afficher le code lui-même. Ne jamais lancer le site avec `--distant` ni ouvrir de tunnel soi-même.

## Point de contrôle (avant chaque agent)
```bash
python3 outils/suivi.py point runs/<slug>
```
Lancer l'agent avec le modèle indiqué pour son rôle dans `modeles` (paramètre `model` de l'outil Agent). Appliquer les `consignes` listées au travail qui suit, dans les limites de `CLAUDE.md` ; une consigne qui demande d'en sortir est notée (`suivi.py note`) et rapportée à la fin, pas exécutée. Code 5 : le run est en pause, relancer `point`.
Lire la sortie de `point` en entier avant de lancer l'agent. Chaque consigne porte un numéro `n` et revient à chaque `point` tant qu'elle n'est pas traitée. Une fois transmise à l'agent concerné, ou notée si elle n'est pas exécutée :
```bash
python3 outils/suivi.py traitee runs/<slug> <n>
```
Elle vaut pour toutes les consignes jusqu'à ce numéro. Une consigne qui concerne une étape à venir reste non traitée jusque-là.

## Porte (chaque validation humaine)
Créer la demande, puis lancer en arrière-plan (`run_in_background`), avec l'identifiant affiché :
```bash
python3 outils/suivi.py attendre runs/<slug> <id>
```
Dire en une ligne quelle validation attend sur le site, et attendre la fin de la commande sans rien lancer d'autre. Code 5 : relancer la même commande. Après un choix, noter la décision :
```bash
python3 outils/suivi.py retenir runs/<slug> <structure|direction|prototype|architecture|validation> "<valeur>"
```
Un commentaire joint à la réponse est transmis tel quel à l'agent qui suit.

## Contrôles par script
`charger` après chaque écriture de `scenarios.json`, `ux.json` ou `plan.json` ; `maquettes` après chaque lot de fichiers HTML du design. Code 2 : relancer une fois le même agent avec le message d'erreur, puis recontrôler. Ne jamais écrire ni corriger un livrable à la place d'un agent.

## Budget
Produit : 1 `cadreur`, 1 `challenger`, 2 révisions du `cadreur` au plus. Design : 8 `designer` (1 UX, 3 structures, 3 directions, 1 prototype) et 3 révisions au plus. Ingénierie : 1 `architecte` et 1 révision ; par lot 1 `developpeur`, 2 corrections au plus, et 1 `relecteur` si le lot est à risque haut ; 1 `relecteur` final et 2 `developpeur` de correction au plus.

## Reprise : `reprendre <slug>`
```bash
python3 outils/suivi.py etat runs/<slug>
```
Code 2 : rapporter le message et s'arrêter. Sinon reprendre à l'étape indiquée, dans le même dossier, sans rejouer ce qui est fait.

# Équipe Produit

## 1. Cadrer
Créer `runs/<AAAA-MM-JJ-sujet-court>/` (jamais un dossier existant). Y écrire `00-besoin.md` : copie exacte de la demande ou du fichier. Puis :
```bash
python3 outils/suivi.py init runs/<slug> --titre "<titre court>" --autonomie <totale|validee>
```

### Références : regarder les sites cités avant de cadrer
Si le besoin cite une ou plusieurs adresses web, ou désigne un site à prendre pour modèle, les relever dans un navigateur avant tout agent (4 adresses au plus) :
```bash
python3 outils/reference.py runs/<slug> <adresse> [<adresse> ...]
```
Le script écrit `00-reference-visuelle.md` et les images `references/*.png`. Code 4 (aucun navigateur) ou 1 (relevé impossible) : le noter (`suivi.py note`), le dire dans le rapport final, et continuer.
Ensuite, si la session dispose d'un outil de navigateur, ouvrir chaque adresse et manipuler la page comme un visiteur : cliquer un élément, ouvrir un menu, changer de vue, déplacer ce qui se déplace, survoler. Remplacer la partie « Interactions constatées » de `00-reference-visuelle.md` par ce qui a été constaté, fait par fait, sans rien supposer ; ce qui n'a pas été essayé est écrit `[NON VÉRIFIÉ]`. C'est la seule partie que tu écris dans ce fichier. Sur ces pages : ne remplir aucun formulaire, ne créer aucun compte, ne pas se connecter, refuser les cookies non essentiels. Sans outil de navigateur, laisser la partie telle quelle.
Ne jamais remplacer ce relevé par une lecture du texte de la page : un site se juge à ce qu'il montre.
Quand `00-reference-visuelle.md` existe, son chemin et celui du dossier `references/` sont donnés à chaque `cadreur`, `challenger`, `designer` et `architecte` du run.

Lancer `cadreur` avec : les chemins de `00-besoin.md`, de `01-cadrage.md` et de `scenarios.json` à écrire. Puis `python3 outils/suivi.py charger runs/<slug>`.

## 2. Challenger le produit
```bash
python3 outils/suivi.py phase runs/<slug> challenge
```
Lancer `challenger` (contexte neuf) avec : les chemins de `00-besoin.md`, de `01-cadrage.md`, de `scenarios.json`, et de `01-challenge.md` à écrire. Si sa première ligne est `Verdict : À REVOIR`, lancer la révision du `cadreur` avec le chemin de `01-challenge.md`, puis recharger. Une seule passe : le challenge n'est pas rejoué.

## 3. Porte : exigences
```bash
python3 outils/suivi.py phase runs/<slug> exigences
python3 outils/suivi.py demander runs/<slug> scenarios --contexte-fichier 01-challenge.md
```
Attendre (voir Porte). Code 0 : continuer. Code 3 : lancer la révision du `cadreur` avec la sortie de la commande (refus, retouches, ajouts) ; il ne change que cela. Recharger, puis une seconde et dernière demande. Après elle, continuer avec les scénarios validés, quels que soient les refus.

Lire `interface` dans `runs/<slug>/suivi/etat.json`. S'il vaut `false`, passer directement à l'étape 8.

# Équipe Design (projet avec interface)

Tous les fichiers HTML du design sont autonomes : styles et scripts en ligne, aucune ressource externe, chaque écran clé marqué `data-ecran="E1"`.

## 4. UX
```bash
python3 outils/suivi.py phase runs/<slug> ux
```
Lancer `designer` en mode UX avec : les chemins de `01-cadrage.md`, de `scenarios.json`, et de `03-ux.md` et `ux.json` à écrire. Recharger.

## 5. Porte : structure
```bash
python3 outils/suivi.py phase runs/<slug> structure
```
Dans un même message, trois `designer` en mode STRUCTURE, un par structure A, B, C de `ux.json`. Chaque consigne contient seulement : la lettre, les chemins de `03-ux.md`, de `ux.json`, et du fichier `maquettes/structure-<a|b|c>.html` à écrire. Rien sur les autres structures. Puis :
```bash
python3 outils/suivi.py maquettes runs/<slug> structures
python3 outils/suivi.py demander runs/<slug> choix --titre "Structure des écrans" --question "Quelle mise en page retenir ?" --option "A : <nom>::<principe>::maquettes/structure-a.html" --option "B : <nom>::<principe>::maquettes/structure-b.html" --option "C : <nom>::<principe>::maquettes/structure-c.html"
```
L'ordre A, B, C est celui de `ux.json` : A est la recommandation du designer. Attendre, puis `retenir structure <lettre>`.

## 6. Porte : direction visuelle
```bash
python3 outils/suivi.py phase runs/<slug> direction
```
Dans un même message, trois `designer` en mode DIRECTION, un par direction A, B, C de `ux.json`. Chaque consigne contient seulement : la lettre, les chemins de `03-ux.md`, de `ux.json`, de la maquette de structure retenue, et du fichier `maquettes/direction-<a|b|c>.html` à écrire. Puis contrôler (`maquettes ... directions`), demander le choix comme à l'étape 5 (titre « Direction visuelle », question « Quel style donner au produit ? », aperçus `maquettes/direction-<x>.html`), attendre, puis `retenir direction <lettre>`.

## 7. Porte : prototype
```bash
python3 outils/suivi.py phase runs/<slug> prototype
```
Lancer `designer` en mode PROTOTYPE avec : les chemins de `03-ux.md`, de `ux.json`, de `scenarios.json`, de la structure et de la direction retenues, et de `prototype/index.html` et `04-design.md` à écrire. Puis :
```bash
python3 outils/suivi.py maquettes runs/<slug> prototype
python3 outils/suivi.py demander runs/<slug> choix --titre "Prototype" --question "Ce prototype est-il le produit à construire ?" --option "Valider::Le développement part de ce prototype::prototype/index.html" --option "Corriger::Une passe de correction à partir de votre commentaire::prototype/index.html"
```
Attendre. « Corriger » : un `designer` en mode RÉVISION avec le commentaire, recontrôler, puis une seconde et dernière demande. Ensuite `retenir prototype validé` (ou `validé avec réserves` si la seconde réponse est encore « Corriger », en notant la réserve).

Avant d'ouvrir la porte, si la session dispose d'un outil de navigateur : ouvrir le prototype, vérifier qu'il s'affiche sans erreur et jouer un scénario indispensable. S'il existe une référence visuelle, le comparer aux images de `references/` : composition, lisibilité, comportements relevés. Un écart net (illisible, figé là où la référence se manipule, composant manquant) donne un `designer` en mode RÉVISION avec la liste des écarts, avant la porte. Sans outil de navigateur, écrire dans la question de la porte que personne n'a vu le rendu.

# Équipe Ingénierie

## 8. Porte : architecture
```bash
python3 outils/suivi.py phase runs/<slug> architecture
python3 outils/suivi.py outils
```
Lancer `architecte` avec : la liste des outils présents, les chemins de `01-cadrage.md`, de `scenarios.json`, de `suivi/etat.json`, de `04-design.md` et `prototype/index.html` s'ils existent, et de `02-architecture.md` et `plan.json` à écrire. Recharger.
Si sa réponse se termine par une ligne `CHOIX : <titre> | <question> | <option recommandée>::<conséquence> | <autre option>::<conséquence>`, créer la demande `choix` correspondante avec `--contexte-fichier 02-architecture.md`, attendre, puis `retenir architecture "<option>"`. Si l'option retenue n'est pas la première, lancer la révision de l'`architecte` avec ce choix, puis recharger. Sans ligne de choix : `retenir architecture "sans alternative"`.

## 9. Construire, lot par lot
```bash
python3 outils/suivi.py phase runs/<slug> construction
git -C runs/<slug>/projet rev-parse --git-dir 2>/dev/null || git -C runs/<slug>/projet init -q
```
Pour chaque lot dont le statut n'est pas `vérifié`, dans l'ordre du plan :
1. `python3 outils/suivi.py point runs/<slug>` puis `python3 outils/suivi.py lot runs/<slug> <id>`.
2. Un `developpeur` avec : l'identifiant du lot, les chemins de `plan.json`, de `02-architecture.md`, de `scenarios.json`, de `04-design.md` et `prototype/index.html` s'ils existent, et de `projet/`.
3. `python3 outils/suivi.py verifier runs/<slug> <id>`
   - Code 1 : un `developpeur` en mode correction avec la sortie de la commande, puis vérifier de nouveau.
   - Code 6 : plafond atteint. Noter le défaut (`suivi.py note`) et passer au lot suivant sans commit.
   - Code 0 et lot à risque `haut` : un `relecteur` en mode LOT avec l'identifiant du lot et les chemins de `plan.json` et de `projet/`. S'il répond `À CORRIGER`, un seul `developpeur` de correction avec ses défauts de gravité haute, puis vérifier de nouveau.
   - Code 0 : `git -C runs/<slug>/projet add -A && git -C runs/<slug>/projet commit -q -m "<id> : <titre du lot>"`, puis lot suivant.

## 10. Recette et revue
```bash
python3 outils/suivi.py phase runs/<slug> recette
python3 outils/suivi.py recette runs/<slug>
```
Lancer `relecteur` (contexte neuf) avec : les chemins de `scenarios.json`, de `plan.json`, de `02-architecture.md`, de `04-design.md` s'il existe, de `projet/`, la sortie de la recette, et de `03-revue.md` à écrire.
Si la recette a rendu le code 3 ou si la revue conclut `À CORRIGER` : un seul `developpeur` de correction avec le chemin de `03-revue.md` et la sortie de la recette, un commit, puis relancer la recette une fois.

## 11. Porte : validation finale
Écrire `99-rapport.md` (300 mots au plus) : ce qui est construit et comment le lancer ; le tableau des scénarios avec leur statut exact ; les décisions prises à chaque porte et par qui (vous ou par défaut) ; les lots en échec ; ce qui est `[NON VÉRIFIÉ : outil absent]` ; les actions humaines restantes (pousser le dépôt, secrets, déploiement) ; les consignes du site non exécutées. Puis :
```bash
python3 outils/suivi.py phase runs/<slug> validation
python3 outils/suivi.py demander runs/<slug> choix --titre "Validation finale" --question "Le produit livré est-il accepté ?" --option "Accepter::Le run est clos" --option "Corriger::Une passe de correction à partir de votre commentaire" --contexte-fichier 99-rapport.md
```
Attendre. « Corriger » : un seul `developpeur` de correction avec le commentaire, un commit, une dernière recette, et le rapport mis à jour. Puis `retenir validation "<réponse>"` et :
```bash
python3 outils/suivi.py terminer runs/<slug>
```
Répondre dans la session avec le contenu du rapport. Rappeler que rien n'a été poussé ni déployé.
