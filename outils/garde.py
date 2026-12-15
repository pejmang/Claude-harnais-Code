#!/usr/bin/env python3
"""Garde du harnais Code : refuse les appels d'outil qui sortent des limites de `CLAUDE.md`.

Branché en hook PreToolUse sur Bash, Write, Edit et NotebookEdit. Lit l'appel en JSON sur l'entrée
standard ; code 0 pour laisser passer, code 2 et une raison sur la sortie d'erreur pour refuser.

    garde.py --racine DOSSIER [--racine ...] [--protege CHEMIN ...]

Écriture : autorisée seulement sous une racine, jamais sous un chemin protégé. Les chemins relatifs
sont résolus depuis le dossier de travail de l'appel.
Commandes : refus des envois, déploiements, appels à un cloud, installations globales et commandes git qui modifient
le dépôt les plus courants. Lire le dépôt (status, diff, log, show) reste permis.
C'est un filet, pas un bac à sable : une commande déguisée peut passer.
"""

import argparse
import json
import os
import re
import sys

ECRITURE = ("Write", "Edit", "NotebookEdit")
VENV = re.compile(r"(^|[\s/])\.?venv/")
GIT = r"\bgit(?:\s+(?:-[Cc]\s+(?:\"[^\"]*\"|'[^']*'|\S+)|--?[\w-]+(?:=\S+)?))*\s+"
INTERDITS = (
    (GIT + r"(push|remote\s+(add|set-url))\b", "pousser du code"),
    (GIT + r"(commit|reset|checkout|switch|restore|clean|rebase|merge|cherry-pick|revert|am|rm|mv|update-ref|filter-branch"
     r"|stash(?!\s+(list|show)\b)|branch\s+(-[dDmMfcC]|--(delete|move|force|copy))|worktree\s+(add|remove|move|prune))(?![\w-])",
     "modifier le dépôt git (les commits sont faits par l'orchestrateur)"),
    (r"\bgh\s+(pr|release|repo|issue|api|workflow|gist|secret)\b", "agir sur GitHub"),
    (r"\b(ssh|scp|sftp|rsync|ftp|nc|telnet)\s", "se connecter à une autre machine"),
    (r"\b(mail|sendmail|mutt|msmtp)\s", "envoyer un message"),
    (r"\bcurl\b.*(\s-X\s*(POST|PUT|PATCH|DELETE)|\s--request\s+(POST|PUT|PATCH|DELETE)|\s(-d|--data\S*|-F|--form\S*|-T|--upload-file)\s)",
     "envoyer des données sur le réseau"),
    (r"\bwget\b.*--(post|method)", "envoyer des données sur le réseau"),
    (r"\b(terraform|tofu|pulumi)\s+(apply|up|destroy|import)\b", "déployer"),
    (r"\bkubectl\s+(apply|create|delete|replace|patch|rollout|scale|set)\b", "déployer"),
    (r"\bhelm\s+(install|upgrade|uninstall|rollback)\b", "déployer"),
    (r"\bdocker\s+(push|login)\b", "publier une image"),
    (r"(^|[\s;&|(])(gcloud|gsutil|bq|aws|az|snowsql|databricks|vercel|netlify|heroku|flyctl|firebase)\s",
     "appeler un cloud ou un système de l'entreprise"),
    (r"\b(npm|pnpm|yarn|twine|poetry|cargo|gem)\s+publish\b|\btwine\s+upload\b", "publier un paquet"),
    (r"\bsudo\s", "agir en administrateur"),
    (r"\b(npm|pnpm)\s+(install|i|add)\b.*\s(-g|--global)\b|\byarn\s+global\b|\bbrew\s+install\b|\bpipx\s+install\b",
     "installer globalement"),
)
PIP = re.compile(r"\bpip3?\s+install\b|\bpython3?\s+-m\s+pip\s+install\b")


def absolu(chemin, cwd):
    return os.path.realpath(os.path.join(cwd, os.path.expanduser(chemin)))


def dedans(chemin, dossier):
    return chemin == dossier or chemin.startswith(dossier.rstrip(os.sep) + os.sep)


def refus_commande(commande):
    for motif, raison in INTERDITS:
        if re.search(motif, commande, flags=re.S):
            return raison
    if PIP.search(commande) and not VENV.search(commande):
        return "installer un paquet Python hors d'un environnement virtuel du projet"
    return None


def refus_ecriture(chemin, cwd, racines, proteges):
    cible = absolu(chemin, cwd)
    for p in proteges:
        if dedans(cible, absolu(p, cwd)):
            return "écrire dans %s, protégé pendant un run" % p
    if not any(dedans(cible, absolu(r, cwd)) for r in racines):
        return "écrire hors des dossiers du harnais (%s)" % cible
    return None


def juger(appel, racines, proteges):
    outil, entree = appel.get("tool_name"), appel.get("tool_input") or {}
    cwd = appel.get("cwd") or os.getcwd()
    if outil == "Bash":
        return refus_commande(str(entree.get("command", "")))
    if outil in ECRITURE:
        chemin = entree.get("file_path") or entree.get("notebook_path")
        if not chemin:
            return "écrire sans chemin de fichier"
        return refus_ecriture(str(chemin), cwd, racines, proteges)
    return None


def main(argv=None):
    a = argparse.ArgumentParser(description="Garde PreToolUse du harnais Code.")
    a.add_argument("--racine", action="append", required=True)
    a.add_argument("--protege", action="append", default=[])
    o = a.parse_args(argv)
    try:
        appel = json.load(sys.stdin)
        if not isinstance(appel, dict):
            raise ValueError("objet attendu")
    except ValueError as e:
        print("Garde du harnais : appel illisible (%s), refusé par prudence." % e, file=sys.stderr)
        return 2
    raison = juger(appel, o.racine, o.protege)
    if raison:
        print("Refusé par le garde du harnais Code : interdit de %s sans demande explicite de l'utilisateur. "
              "Ne pas contourner : le signaler à la restitution." % raison, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
