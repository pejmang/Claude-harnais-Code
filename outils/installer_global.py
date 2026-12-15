#!/usr/bin/env python3
"""Installe la commande /harnais-code, appelable depuis n'importe quel dossier.

Les fichiers installés sont générés à partir de ce dossier, qui reste la seule source.

    python3 outils/installer_global.py              # installer ou mettre à jour
    python3 outils/installer_global.py --dry-run    # montrer ce qui serait écrit
    python3 outils/installer_global.py --uninstall  # retirer les fichiers installés

La cible est $CLAUDE_CONFIG_DIR, sinon ~/.claude. Le script n'écrase ni ne retire un fichier
qu'il n'a pas installé ou qui a été retouché, et ne touche à aucun réglage de Claude Code.
"""

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path

SOURCE = Path(__file__).resolve().parent.parent
SKILL = "skills/harnais-code"
MANIFESTE = SKILL + "/manifeste.json"
DOSSIER_RUNS = "harnais-code-runs"
AGENTS = {n: "code-" + n for n in ("cadreur", "challenger", "designer", "architecte", "developpeur", "relecteur")}
COPIES = ("outils/suivi.py", "outils/serveur.py", "outils/site.html", "outils/garde.py", "outils/modeles.json", "outils/reference.py")
GARDE_PROJET = ('python3 "$CLAUDE_PROJECT_DIR/outils/garde.py" --racine "$CLAUDE_PROJECT_DIR/runs" '
                '--protege "$CLAUDE_PROJECT_DIR/.claude" --protege "$CLAUDE_PROJECT_DIR/CLAUDE.md" '
                '--protege "$CLAUDE_PROJECT_DIR/outils"')


class Erreur(Exception):
    pass


def lire(chemin):
    return (SOURCE / chemin).read_text(encoding="utf-8")


def remplacer(texte, ancien, nouveau, origine):
    """Remplacement strict : échoue si la source a changé, plutôt que de générer un fichier faux."""
    if ancien not in texte:
        raise Erreur("%s : passage attendu introuvable : %r. Adapter outils/installer_global.py." % (origine, ancien))
    return texte.replace(ancien, nouveau)


def adapter(texte, base):
    """Chemins du projet remplacés par les chemins absolus de l'installation."""
    for nom, nouveau in AGENTS.items():
        texte = texte.replace("`%s`" % nom, "`%s`" % nouveau)
    for script in ("suivi.py", "serveur.py", "reference.py"):
        texte = texte.replace("python3 outils/" + script, 'python3 "%s/outils/%s"' % (base, script))
        texte = texte.replace("`outils/" + script, "`%s/outils/%s" % (base, script))
    texte = texte.replace("--runs runs", "--runs " + DOSSIER_RUNS)
    texte = texte.replace("`runs/.acces`", "`%s/.acces`" % DOSSIER_RUNS)
    texte = texte.replace("runs/<", DOSSIER_RUNS + "/<")
    return texte.replace("de `CLAUDE.md`", "des règles communes")


def regles(base):
    t = lire("CLAUDE.md")
    for ancien, nouveau in (
        ("# Harnais Code : règles communes", "# Règles communes du harnais"),
        ("- Ne lire et n'écrire que dans ce dossier, plus les fichiers désignés par l'utilisateur (lecture seule).",
         "- N'écrire que dans `%s/` du dossier courant ; lire en plus les fichiers du harnais dans `%s/` et les "
         "fichiers désignés par l'utilisateur (lecture seule). Les autres fichiers du dossier courant appartiennent "
         "à un autre projet." % (DOSSIER_RUNS, base)),
        ("- Ne pas modifier `.claude/`, `CLAUDE.md`, `outils/` ni les réglages pendant un run.",
         "- Ne modifier ni l'installation du harnais, ni des fichiers `.claude/` ou `CLAUDE.md`, ni les réglages pendant un run."),
    ):
        t = remplacer(t, ancien, nouveau, "CLAUDE.md")
    return adapter(t.strip(), base)


def generer(cible):
    """Contenu de chaque fichier à installer, par chemin relatif à la cible."""
    base = str(cible / SKILL)
    communes = regles(base)
    fichiers = {}

    s = lire(".claude/skills/lancer/SKILL.md")
    s = remplacer(s, "name: lancer\n", "name: harnais-code\n", "SKILL.md")
    s = remplacer(s, "Applique `CLAUDE.md`.", "Applique les règles communes (fin de ce document).", "SKILL.md")
    fichiers[SKILL + "/SKILL.md"] = adapter(s.strip(), base) + "\n\n" + communes + "\n"

    for nom, nouveau in AGENTS.items():
        t = lire(".claude/agents/%s.md" % nom)
        t = remplacer(t, "name: %s\n" % nom, "name: %s\n" % nouveau, nom)
        t = re.sub(r"^description: (.*)$", r"description: Réservé à la commande /harnais-code. \1", t, count=1, flags=re.M)
        t = remplacer(t, "Applique `CLAUDE.md`.", "Applique les règles communes (fin de ce document).", nom)
        t = remplacer(t, GARDE_PROJET, 'python3 "%s/outils/garde.py" --racine "$CLAUDE_PROJECT_DIR/%s"'
                      % (base, DOSSIER_RUNS), nom)
        fichiers["agents/%s.md" % nouveau] = adapter(t.strip(), base) + "\n\n" + communes + "\n"

    for c in COPIES:
        fichiers["%s/%s" % (SKILL, c)] = lire(c)
    return fichiers


def empreinte(texte):
    return hashlib.sha256(texte.encode("utf-8")).hexdigest()


def lire_manifeste(cible):
    p = cible / MANIFESTE
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def verifier(cible, chemins, connus):
    """Refuse tout fichier présent que le script n'a pas écrit tel quel."""
    conflits = []
    for rel in chemins:
        p = cible / rel
        if p.is_symlink() or (p.exists() and empreinte(p.read_text(encoding="utf-8")) != connus.get(rel)):
            conflits.append(str(p))
    if conflits:
        raise Erreur("fichiers non installés par ce script ou retouchés, rien n'a été modifié :\n  " + "\n  ".join(conflits))


def installer(cible, simuler=False):
    fichiers, connus = generer(cible), lire_manifeste(cible)
    obsoletes = sorted(set(connus) - set(fichiers))
    a_verifier = [r for r in list(fichiers) + obsoletes
                  if not ((cible / r).is_file() and r in fichiers
                          and (cible / r).read_text(encoding="utf-8") == fichiers[r])]
    verifier(cible, a_verifier, connus)
    if not simuler:
        for rel, texte in fichiers.items():
            p = cible / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(texte, encoding="utf-8")
        for rel in obsoletes:
            if (cible / rel).exists():
                (cible / rel).unlink()
        (cible / MANIFESTE).write_text(json.dumps({r: empreinte(t) for r, t in fichiers.items()}, indent=2) + "\n",
                                       encoding="utf-8")
    return sorted(fichiers)


def desinstaller(cible, simuler=False):
    connus = lire_manifeste(cible)
    verifier(cible, connus, connus)
    if not simuler and connus:
        for rel in connus:
            if (cible / rel).exists():
                (cible / rel).unlink()
        (cible / MANIFESTE).unlink()
        racine = cible / SKILL
        for d in sorted((p for p in racine.rglob("*") if p.is_dir()), reverse=True) + [racine]:
            if not any(d.iterdir()):
                d.rmdir()
    return sorted(connus)


def main(argv=None):
    a = argparse.ArgumentParser(description="Installe /harnais-code pour tout le compte.")
    a.add_argument("--dry-run", action="store_true")
    a.add_argument("--uninstall", action="store_true")
    o = a.parse_args(argv)
    cible = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude").expanduser().resolve()
    try:
        liste, verbe = (desinstaller(cible, o.dry_run), "retiré") if o.uninstall else (installer(cible, o.dry_run), "écrit")
    except (Erreur, OSError, ValueError) as e:
        print("erreur : %s" % e, file=sys.stderr)
        return 1
    for rel in liste:
        print("%s%s : %s" % ("[simulation] " if o.dry_run else "", verbe, cible / rel))
    return 0


if __name__ == "__main__":
    sys.exit(main())
