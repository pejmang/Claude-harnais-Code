#!/usr/bin/env python3
"""Suivi d'un run du harnais Code : état, portes par script, demandes de validation, réglages.

Le script est le seul à écrire `suivi/etat.json`, `suivi/journal.jsonl` et `suivi/demandes/`.
Le site (`serveur.py`) n'écrit que `suivi/reponses/`, `suivi/reglages.json` et `suivi/messages.jsonl`.

    suivi.py outils                                   outils présents sur la machine
    suivi.py init RUN --titre T [--autonomie totale|validee]
    suivi.py phase RUN NOM
    suivi.py note RUN TEXTE
    suivi.py charger RUN                              valide scenarios.json, ux.json et plan.json, les charge dans l'état
    suivi.py maquettes RUN structures|directions|prototype   contrôle les fichiers HTML du design
    suivi.py retenir RUN CLE VALEUR                   note une décision (structure, direction, prototype, architecture, validation)
    suivi.py lot RUN ID                               marque un lot « en cours »
    suivi.py verifier RUN ID                          lance la commande de vérification du lot
    suivi.py recette RUN                              lance la preuve de chaque scénario et la recette complète
    suivi.py demander RUN scenarios
    suivi.py demander RUN choix --titre T --question Q --option "Libellé::conséquence[::aperçu.html]" ...
                                  [--recommande N] [--contexte-fichier F]
    suivi.py attendre RUN ID [--delai-min N]
    suivi.py point RUN                                réglages, consignes à traiter ; attend pendant une pause
    suivi.py traitee RUN N                            les consignes jusqu'au numéro N sont traitées, `point` ne les rend plus
    suivi.py etat RUN                                 où reprendre
    suivi.py terminer RUN

Codes de sortie : 0 fait ou accepté ; 1 vérification en échec ; 2 fichier manquant ou invalide ;
3 à reprendre (scénarios refusés ou ajoutés, recette incomplète) ; 5 toujours en attente ; 6 plafond de tours atteint.
"""

import argparse
import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import garde  # noqa: E402

PHASES = ("cadrage", "challenge", "exigences", "ux", "structure", "direction", "prototype",
          "architecture", "construction", "recette", "validation", "terminé")
ROLES = ("cadreur", "challenger", "designer", "architecte", "developpeur", "relecteur")
MAQUETTES = {"structures": ["maquettes/structure-%s.html" % x for x in "abc"],
             "directions": ["maquettes/direction-%s.html" % x for x in "abc"],
             "prototype": ["prototype/index.html"]}
DECISIONS = ("structure", "direction", "prototype", "architecture", "validation")
MAX_MAQUETTE = 400 * 1024
EXTERNE = re.compile(r"""(?:src|href)\s*=\s*["']?\s*(?:https?:)?//|url\(\s*["']?\s*(?:https?:)?//|@import""", re.I)
MODELES = ("haiku", "sonnet", "opus", "fable")
AUTONOMIES = ("totale", "validee")
TYPES_LOT = ("code", "infra", "ci", "doc")
OUTILS = ("git", "python3", "node", "npm", "bun", "docker", "terraform", "tofu", "actionlint", "make", "go", "cargo")
MAX_SCENARIOS, MAX_LOTS, MAX_TOURS = 12, 8, 3
MAX_INDISPENSABLES = 4
DELAI_COMMANDE = 600
DELAI_DEFAUT = {"totale": 10, "validee": 720}
QUEUE = 3000


class Invalide(Exception):
    pass


# ---------- fichiers

def maintenant():
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def lire_json(chemin, defaut=None):
    try:
        return json.loads(Path(chemin).read_text(encoding="utf-8"))
    except FileNotFoundError:
        if defaut is not None:
            return defaut
        raise Invalide("fichier manquant : %s" % chemin)
    except ValueError as e:
        raise Invalide("JSON illisible dans %s : %s" % (chemin, e))


def ecrire_json(chemin, donnees):
    chemin = Path(chemin)
    chemin.parent.mkdir(parents=True, exist_ok=True)
    tmp = chemin.with_name(chemin.name + ".tmp%d" % os.getpid())
    tmp.write_text(json.dumps(donnees, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    os.replace(str(tmp), str(chemin))


class Etat:
    """Lecture, modification et écriture de l'état sous verrou."""

    def __init__(self, run):
        self.run = Path(run)
        self.suivi = self.run / "suivi"

    def __enter__(self):
        if not (self.suivi / "etat.json").exists():
            raise Invalide("run non initialisé : %s (lancer d'abord `init`)" % self.run)
        self.verrou = open(str(self.suivi / ".verrou"), "w")
        fcntl.flock(self.verrou, fcntl.LOCK_EX)
        self.d = lire_json(self.suivi / "etat.json")
        return self

    def __exit__(self, typ, *_):
        if typ is None:
            self.d["maj"] = maintenant()
            ecrire_json(self.suivi / "etat.json", self.d)
        self.verrou.close()

    def lot(self, ident):
        for lot in self.d["lots"]:
            if lot["id"] == ident:
                return lot
        raise Invalide("lot inconnu : %s" % ident)


def journal(run, typ, texte):
    ligne = json.dumps({"t": maintenant(), "type": typ, "texte": texte}, ensure_ascii=False)
    with open(str(Path(run) / "suivi" / "journal.jsonl"), "a", encoding="utf-8") as f:
        f.write(ligne + "\n")


def reglages(run):
    r = lire_json(Path(run) / "suivi" / "reglages.json", {})
    defaut = lire_json(Path(__file__).resolve().parent / "modeles.json")
    modeles = dict(defaut)
    modeles.update({k: v for k, v in (r.get("modeles") or {}).items() if k in ROLES and v in MODELES})
    return {"modeles": modeles,
            "autonomie": r.get("autonomie") if r.get("autonomie") in AUTONOMIES else "totale",
            "pause": bool(r.get("pause"))}


# ---------- validation des livrables

def texte(d, cle, ou, erreurs, maxi=600):
    v = d.get(cle)
    if not isinstance(v, str) or not v.strip():
        erreurs.append("%s : champ « %s » manquant ou vide" % (ou, cle))
        return ""
    if len(v) > maxi:
        erreurs.append("%s : champ « %s » trop long (%d caractères, %d au plus)" % (ou, cle, len(v), maxi))
    return v.strip()


def valider_scenarios(brut):
    erreurs, vus, sortie = [], set(), []
    liste = brut.get("scenarios") if isinstance(brut, dict) else None
    if not isinstance(liste, list) or not liste:
        raise Invalide("scenarios.json : liste « scenarios » manquante ou vide")
    if len(liste) > MAX_SCENARIOS:
        erreurs.append("scenarios.json : %d scénarios, %d au plus" % (len(liste), MAX_SCENARIOS))
    for i, s in enumerate(liste):
        ou = "scénario n°%d" % (i + 1)
        if not isinstance(s, dict):
            erreurs.append(ou + " : objet attendu")
            continue
        ident = s.get("id")
        if not isinstance(ident, str) or not re.match(r"^S\d+$", ident) or ident in vus:
            erreurs.append("%s : id invalide ou en double (%r), attendu S1, S2..." % (ou, ident))
            continue
        vus.add(ident)
        ou = ident
        item = {"id": ident}
        for cle in ("titre", "etant_donne", "quand", "alors"):
            item[cle] = texte(s, cle, ou, erreurs)
        item["priorite"] = s.get("priorite")
        if item["priorite"] not in ("indispensable", "souhaitable"):
            erreurs.append("%s : priorite doit valoir indispensable ou souhaitable" % ou)
        sortie.append(item)
    indispensables = [s["id"] for s in sortie if s["priorite"] == "indispensable"]
    if not indispensables:
        erreurs.append("scenarios.json : aucun scénario indispensable")
    if len(indispensables) > MAX_INDISPENSABLES:
        erreurs.append("scenarios.json : %d scénarios indispensables (%s), %d au plus : en passer en souhaitable ou en réunir"
                       % (len(indispensables), ", ".join(indispensables), MAX_INDISPENSABLES))
    if erreurs:
        raise Invalide("\n".join(erreurs))
    return sortie


def valider_ux(brut):
    erreurs, sortie = [], {}
    if not isinstance(brut, dict):
        raise Invalide("ux.json : objet attendu")
    ecrans = brut.get("ecrans")
    if not isinstance(ecrans, list) or not (2 <= len(ecrans) <= 6):
        raise Invalide("ux.json : « ecrans » doit lister 2 à 6 écrans clés")
    sortie["ecrans"] = []
    for i, e in enumerate(ecrans):
        ident = e.get("id") if isinstance(e, dict) else None
        if not isinstance(ident, str) or not re.match(r"^E\d+$", ident):
            erreurs.append("écran n°%d : id invalide, attendu E1, E2..." % (i + 1))
            continue
        sortie["ecrans"].append({"id": ident, "nom": texte(e, "nom", ident, erreurs, 80)})
    for cle, champ in (("structures", "principe"), ("directions", "ambiance")):
        liste = brut.get(cle)
        if not isinstance(liste, list) or [x.get("id") if isinstance(x, dict) else None for x in liste] != ["A", "B", "C"]:
            erreurs.append("ux.json : « %s » doit contenir exactement trois entrées d'id A, B, C" % cle)
            continue
        sortie[cle] = [{"id": x["id"], "nom": texte(x, "nom", "%s %s" % (cle, x["id"]), erreurs, 60),
                        champ: texte(x, champ, "%s %s" % (cle, x["id"]), erreurs, 300)} for x in liste]
    if erreurs:
        raise Invalide("\n".join(erreurs))
    return sortie


def commande(d, cle, ou, erreurs):
    c = texte(d, cle, ou, erreurs, 400)
    raison = garde.refus_commande(c) if c else None
    if raison:
        erreurs.append("%s : la commande « %s » est refusée (interdit de %s)" % (ou, cle, raison))
    return c


def valider_plan(brut, scenarios):
    erreurs, vus, lots = [], set(), []
    if not isinstance(brut, dict):
        raise Invalide("plan.json : objet attendu")
    connus = set(s["id"] for s in scenarios)
    pile = texte(brut, "pile", "plan.json", erreurs, 300)
    liste = brut.get("lots")
    if not isinstance(liste, list) or not liste:
        raise Invalide("plan.json : liste « lots » manquante ou vide")
    if len(liste) > MAX_LOTS:
        erreurs.append("plan.json : %d lots, %d au plus" % (len(liste), MAX_LOTS))
    for i, lot in enumerate(liste):
        ou = "lot n°%d" % (i + 1)
        if not isinstance(lot, dict):
            erreurs.append(ou + " : objet attendu")
            continue
        ident = lot.get("id")
        if not isinstance(ident, str) or not re.match(r"^L\d+$", ident) or ident in vus:
            erreurs.append("%s : id invalide ou en double (%r), attendu L1, L2..." % (ou, ident))
            continue
        vus.add(ident)
        item = {"id": ident, "titre": texte(lot, "titre", ident, erreurs, 200),
                "type": lot.get("type"), "risque": lot.get("risque"),
                "scenarios": lot.get("scenarios") or [], "verifier": commande(lot, "verifier", ident, erreurs)}
        if item["type"] not in TYPES_LOT:
            erreurs.append("%s : type doit valoir %s" % (ident, ", ".join(TYPES_LOT)))
        if item["risque"] not in ("haut", "bas"):
            erreurs.append("%s : risque doit valoir haut ou bas" % ident)
        inconnus = [s for s in item["scenarios"] if s not in connus] if isinstance(item["scenarios"], list) else ["?"]
        if inconnus:
            erreurs.append("%s : scénarios inconnus : %s" % (ident, ", ".join(map(str, inconnus))))
        lots.append(item)
    for typ in ("infra", "ci"):
        if not any(lot["type"] == typ for lot in lots):
            erreurs.append("plan.json : aucun lot de type « %s »" % typ)
    preuves = brut.get("preuves") if isinstance(brut.get("preuves"), dict) else {}
    for s in scenarios:
        if s["priorite"] == "indispensable" and s.get("statut") != "refusé":
            if s["id"] not in preuves:
                erreurs.append("plan.json : pas de preuve pour le scénario indispensable %s" % s["id"])
            elif not any(s["id"] in lot["scenarios"] for lot in lots):
                erreurs.append("plan.json : aucun lot ne porte le scénario indispensable %s" % s["id"])
    propres = {}
    for ident, _ in sorted(preuves.items()):
        if ident not in connus:
            erreurs.append("plan.json : preuve pour un scénario inconnu : %s" % ident)
        else:
            propres[ident] = commande(preuves, ident, "preuve " + ident, erreurs)
    recette = commande(brut, "recette", "plan.json", erreurs)
    if erreurs:
        raise Invalide("\n".join(erreurs))
    return {"pile": pile, "lots": lots, "preuves": propres, "recette": recette}


# ---------- commandes

def c_outils(_):
    for nom in OUTILS:
        print("%s : %s" % (nom, "présent" if shutil.which(nom) else "ABSENT"))
    return 0


def c_init(o):
    run = Path(o.run)
    if (run / "suivi" / "etat.json").exists():
        raise Invalide("run déjà initialisé : %s (utiliser `etat` pour le reprendre)" % run)
    (run / "suivi" / "demandes").mkdir(parents=True, exist_ok=True)
    (run / "suivi" / "reponses").mkdir(exist_ok=True)
    (run / "projet").mkdir(exist_ok=True)
    ecrire_json(run / "suivi" / "etat.json", {
        "titre": o.titre.strip()[:120], "slug": run.resolve().name, "phase": PHASES[0], "cree": maintenant(),
        "maj": maintenant(), "termine": False, "interface": None, "scenarios": [], "ecrans": [], "structures": [],
        "directions": [], "decisions": {}, "pile": "", "lots": [], "preuves": {},
        "recette_commande": "", "recette": None})
    ecrire_json(run / "suivi" / "reglages.json", {
        "modeles": lire_json(Path(__file__).resolve().parent / "modeles.json"),
        "autonomie": o.autonomie, "pause": False})
    journal(run, "phase", "Run créé : %s (autonomie %s)" % (o.titre.strip()[:120], o.autonomie))
    return 0


def c_phase(o):
    if o.nom not in PHASES:
        raise Invalide("phase inconnue : %s (attendu : %s)" % (o.nom, ", ".join(PHASES)))
    with Etat(o.run) as e:
        e.d["phase"] = o.nom
    journal(o.run, "phase", "Phase : %s" % o.nom)
    return 0


def c_note(o):
    Etat(o.run).__enter__().verrou.close()
    journal(o.run, "note", o.texte.strip()[:500])
    return 0


def c_charger(o):
    run = Path(o.run)
    with Etat(run) as e:
        anciens = dict((s["id"], s) for s in e.d["scenarios"])
        brut = lire_json(run / "scenarios.json")
        if not isinstance(brut, dict) or not isinstance(brut.get("interface"), bool):
            raise Invalide("scenarios.json : « interface » doit valoir true (le projet a des écrans) ou false")
        nouveaux = valider_scenarios(brut)
        e.d["interface"] = brut["interface"]
        for s in nouveaux:
            a = anciens.get(s["id"])
            meme = a is not None and all(a.get(k) == s[k] for k in ("titre", "etant_donne", "quand", "alors"))
            s["statut"] = a["statut"] if meme else "proposé"
            s["commentaire"] = a.get("commentaire", "") if meme else ""
            s["preuve"] = None
        e.d["scenarios"] = nouveaux
        message = "%d scénarios chargés" % len(nouveaux)
        if (run / "ux.json").exists():
            e.d.update(valider_ux(lire_json(run / "ux.json")))
            message += ", %d écrans clés chargés" % len(e.d["ecrans"])
        if (run / "plan.json").exists():
            plan = valider_plan(lire_json(run / "plan.json"), nouveaux)
            faits = dict((lot["id"], lot) for lot in e.d["lots"])
            for lot in plan["lots"]:
                a = faits.get(lot["id"])
                garder = a is not None and a.get("statut") == "vérifié" and a.get("verifier") == lot["verifier"]
                lot.update({"statut": "vérifié" if garder else "à faire", "tours": a.get("tours", 0) if garder else 0,
                            "sortie": a.get("sortie", "") if garder else "", "duree": a.get("duree") if garder else None})
            e.d.update({"pile": plan["pile"], "lots": plan["lots"], "preuves": plan["preuves"],
                        "recette_commande": plan["recette"]})
            message += ", plan de %d lots chargé" % len(plan["lots"])
    journal(run, "note", message)
    print(message)
    return 0


def c_lot(o):
    with Etat(o.run) as e:
        lot = e.lot(o.id)
        lot["statut"] = "en cours"
        titre = lot["titre"]
    journal(o.run, "lot", "%s en cours : %s" % (o.id, titre))
    return 0


def executer(cmd, dossier):
    """Lance une commande du plan dans le dossier du projet. Renvoie (code, fin de la sortie, durée en s)."""
    raison = garde.refus_commande(cmd)
    if raison:
        return 2, "Commande refusée par le garde : interdit de %s." % raison, 0
    debut = time.time()
    try:
        p = subprocess.run(cmd, shell=True, cwd=str(dossier), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           timeout=DELAI_COMMANDE, universal_newlines=True, errors="replace")
        code, sortie = p.returncode, p.stdout or ""
    except subprocess.TimeoutExpired as ex:
        brut = ex.stdout or ""
        sortie = (brut if isinstance(brut, str) else brut.decode("utf-8", "replace")) + "\n[délai de %d s dépassé]" % DELAI_COMMANDE
        code = 124
    return code, sortie[-QUEUE:], int(time.time() - debut)


def c_verifier(o):
    run = Path(o.run)
    with Etat(run) as e:
        lot = dict(e.lot(o.id))
    if lot["tours"] >= MAX_TOURS and lot["statut"] != "vérifié":
        print("%s : plafond de %d vérifications atteint. Ne pas relancer : marquer le défaut ouvert." % (o.id, MAX_TOURS))
        return 6
    code, sortie, duree = executer(lot["verifier"], run / "projet")
    with Etat(run) as e:
        lot = e.lot(o.id)
        lot.update({"statut": "vérifié" if code == 0 else "échec", "tours": lot["tours"] + 1,
                    "sortie": sortie, "duree": duree})
        tours = lot["tours"]
    journal(run, "lot", "%s %s (vérification %d/%d, %d s)" % (o.id, "vérifié" if code == 0 else "en échec",
                                                                tours, MAX_TOURS, duree))
    print("$ %s\n%s\n[code %d]" % (lot["verifier"], sortie, code))
    return 0 if code == 0 else 1


def c_recette(o):
    run = Path(o.run)
    with Etat(run) as e:
        d = json.loads(json.dumps(e.d))
    manquants = [lot["id"] for lot in d["lots"] if lot["statut"] != "vérifié"]
    resultats = {}
    for s in d["scenarios"]:
        cmd = d["preuves"].get(s["id"])
        if s["statut"] == "refusé" or not cmd:
            continue
        code, sortie, _ = executer(cmd, run / "projet")
        resultats[s["id"]] = {"code": code, "commande": cmd, "sortie": sortie}
    code, sortie, _ = executer(d["recette_commande"], run / "projet") if d["recette_commande"] else (2, "pas de recette", 0)
    ko = []
    with Etat(run) as e:
        for s in e.d["scenarios"]:
            r = resultats.get(s["id"])
            if r:
                s["preuve"] = r
                s["statut"] = "prouvé" if r["code"] == 0 else "non prouvé"
            if s["priorite"] == "indispensable" and s["statut"] not in ("prouvé", "refusé"):
                ko.append(s["id"])
        e.d["recette"] = {"ok": code == 0, "commande": d["recette_commande"], "sortie": sortie}
    bilan = "Recette %s ; scénarios indispensables non prouvés : %s ; lots non vérifiés : %s" % (
        "réussie" if code == 0 else "en échec", ", ".join(ko) or "aucun", ", ".join(manquants) or "aucun")
    journal(run, "recette", bilan)
    print(bilan)
    for ident, r in sorted(resultats.items()):
        if r["code"] != 0:
            print("--- %s : $ %s\n%s" % (ident, r["commande"], r["sortie"][-800:]))
    if code != 0:
        print("--- recette : $ %s\n%s" % (d["recette_commande"], sortie[-1200:]))
    return 0 if code == 0 and not ko and not manquants else 3


def c_demander(o):
    run = Path(o.run)
    with Etat(run) as e:
        dossier = e.suivi / "demandes"
        ident = "D%d" % (len(list(dossier.glob("D*.json"))) + 1)
        d = {"id": ident, "type": o.type, "cree": maintenant()}
        if o.type == "scenarios":
            d.update({"titre": "Scénarios à valider",
                      "question": "Ces scénarios décrivent-ils ce que le projet doit faire ?",
                      "scenarios": [s for s in e.d["scenarios"] if s["statut"] != "refusé"]})
            if not d["scenarios"]:
                raise Invalide("aucun scénario à valider")
        else:
            options = []
            for brut in o.option or []:
                morceaux = [m.strip() for m in brut.split("::")] + ["", ""]
                if not morceaux[0]:
                    continue
                opt = {"libelle": morceaux[0][:80], "description": morceaux[1][:300]}
                if morceaux[2]:
                    if morceaux[2] not in sum(MAQUETTES.values(), []) or not (run / morceaux[2]).is_file():
                        raise Invalide("aperçu introuvable ou hors des maquettes : %s" % morceaux[2])
                    opt["apercu"] = morceaux[2]
                options.append(opt)
            if not (2 <= len(options) <= 4) or not o.titre or not o.question:
                raise Invalide("un choix demande --titre, --question et 2 à 4 --option \"Libellé::conséquence\"")
            if not (1 <= o.recommande <= len(options)):
                raise Invalide("--recommande doit désigner une option (1 à %d)" % len(options))
            d.update({"titre": o.titre[:120], "question": o.question[:400], "options": options,
                      "recommande": o.recommande - 1})
        if o.contexte_fichier:
            source = (run / o.contexte_fichier).resolve()
            if not garde.dedans(str(source), str(run.resolve())) or not source.is_file():
                raise Invalide("fichier de contexte introuvable dans le run : %s" % o.contexte_fichier)
            d["contexte"] = source.read_text(encoding="utf-8", errors="replace")[:4000]
        ecrire_json(dossier / (ident + ".json"), d)
    journal(run, "demande", "%s en attente de validation : %s" % (ident, d["titre"]))
    print(ident)
    return 0


def c_maquettes(o):
    run = Path(o.run)
    with Etat(run) as e:
        ecrans = [x["id"] for x in e.d["ecrans"]]
    if not ecrans:
        raise Invalide("aucun écran clé chargé : écrire ux.json puis lancer `charger`")
    erreurs = []
    for rel in MAQUETTES[o.lot]:
        p = run / rel
        if not p.is_file():
            erreurs.append("%s : fichier manquant" % rel)
            continue
        if p.stat().st_size > MAX_MAQUETTE:
            erreurs.append("%s : plus de %d Ko" % (rel, MAX_MAQUETTE // 1024))
            continue
        html = p.read_text(encoding="utf-8", errors="replace")
        if EXTERNE.search(html):
            erreurs.append("%s : ressource externe interdite, le fichier doit tout contenir (styles et scripts en ligne)" % rel)
        if o.lot != "prototype" and re.search(r"<script\b", html, re.I):
            erreurs.append("%s : pas de script dans une maquette" % rel)
        absents = [x for x in ecrans if not re.search(r"""data-ecran\s*=\s*["']%s["']""" % x, html)]
        if absents:
            erreurs.append("%s : écrans absents (attribut data-ecran) : %s" % (rel, ", ".join(absents)))
    if erreurs:
        raise Invalide("\n".join(erreurs))
    journal(run, "note", "Maquettes contrôlées : %s" % o.lot)
    print("%s : %d fichier(s) conformes" % (o.lot, len(MAQUETTES[o.lot])))
    return 0


def c_retenir(o):
    with Etat(o.run) as e:
        e.d["decisions"][o.cle] = o.valeur.strip()[:120]
    journal(o.run, "reponse", "Décision retenue, %s : %s" % (o.cle, o.valeur.strip()[:120]))
    return 0


def appliquer(run, demande, reponse):
    """Reporte une réponse dans l'état. Renvoie (résumé imprimable, code de sortie)."""
    par = reponse.get("par", "humain")
    if demande["type"] == "choix":
        i = reponse.get("choix")
        if not isinstance(i, int) or not (0 <= i < len(demande["options"])):
            i = demande["recommande"]
        resume = {"par": par, "choix": i + 1, "libelle": demande["options"][i]["libelle"],
                  "commentaire": str(reponse.get("commentaire") or "")[:1000]}
        journal(run, "reponse", "%s : « %s » (%s)" % (demande["id"], resume["libelle"], par))
        return resume, 0
    decisions = reponse.get("decisions") if isinstance(reponse.get("decisions"), dict) else {}
    valides, refuses = [], []
    with Etat(run) as e:
        for s in e.d["scenarios"]:
            if not any(x["id"] == s["id"] for x in demande["scenarios"]):
                continue
            dec = decisions.get(s["id"]) if isinstance(decisions.get(s["id"]), dict) else {}
            s["commentaire"] = str(dec.get("commentaire") or "")[:500]
            if dec.get("decision") == "refuse":
                s["statut"] = "refusé"
                refuses.append({"id": s["id"], "commentaire": s["commentaire"]})
            else:
                s["statut"] = "validé"
                valides.append(s["id"])
    ajouts = [str(a)[:500] for a in (reponse.get("ajouts") or []) if str(a).strip()][:6]
    retouches = [{"id": s["id"], "commentaire": s["commentaire"]} for s in lire_json(Path(run) / "suivi" / "etat.json")["scenarios"]
                 if s["id"] in valides and s["commentaire"]]
    resume = {"par": par, "valides": valides, "refuses": refuses, "a_retoucher": retouches, "ajouts": ajouts,
              "commentaire": str(reponse.get("commentaire") or "")[:1000]}
    journal(run, "reponse", "%s : %d validés, %d refusés, %d ajoutés (%s)" % (
        demande["id"], len(valides), len(refuses), len(ajouts), par))
    return resume, 3 if (refuses or ajouts or retouches) else 0


def c_attendre(o):
    run = Path(o.run)
    demande = lire_json(run / "suivi" / "demandes" / (o.id + ".json"))
    chemin = run / "suivi" / "reponses" / (o.id + ".json")
    debut = time.time()
    while True:
        if chemin.exists():
            resume, code = appliquer(run, demande, lire_json(chemin))
            print(json.dumps(resume, ensure_ascii=False, indent=1))
            return code
        r = reglages(run)
        delai = (o.delai_min if o.delai_min is not None else DELAI_DEFAUT[r["autonomie"]]) * 60
        if time.time() - debut >= delai:
            if r["autonomie"] == "totale":
                ecrire_json(chemin, {"id": o.id, "par": "défaut", "date": maintenant()})
                continue
            print("%s : toujours en attente d'une réponse sur le site." % o.id)
            return 5
        time.sleep(o.pas)


def consignes(run):
    """Les lignes reçues du site et le nombre de celles déjà traitées."""
    p, lus = Path(run) / "suivi" / "messages.jsonl", Path(run) / "suivi" / "messages.lus"
    lignes = [x for x in p.read_text(encoding="utf-8").splitlines() if x.strip()] if p.exists() else []
    return lignes, int(lus.read_text()) if lus.exists() else 0


def c_traitee(o):
    Etat(o.run).__enter__().verrou.close()
    lignes, traitees = consignes(o.run)
    if not traitees < o.n <= len(lignes):
        raise Invalide("consigne n°%d : %d reçue(s), %d déjà traitée(s)" % (o.n, len(lignes), traitees))
    (Path(o.run) / "suivi" / "messages.lus").write_text(str(o.n))
    journal(o.run, "consigne", "Consignes traitées jusqu'au n°%d" % o.n)
    return 0


def c_point(o):
    run = Path(o.run)
    Etat(run).__enter__().verrou.close()
    debut = time.time()
    while reglages(run)["pause"]:
        if time.time() - debut > o.attente:
            print("Run en pause depuis le site. Relancer `point` pour attendre la reprise.")
            return 5
        time.sleep(o.pas)
    lignes, traitees = consignes(run)
    nouveaux = []
    for n, x in enumerate(lignes[traitees:], traitees + 1):
        try:
            nouveaux.append(dict(json.loads(x), n=n))
        except (ValueError, TypeError):
            pass
    r = reglages(run)
    print(json.dumps({"modeles": r["modeles"], "autonomie": r["autonomie"], "consignes": nouveaux},
                     ensure_ascii=False, indent=1))
    return 0


def c_etat(o):
    run = Path(o.run)
    with Etat(run) as e:
        d = e.d
        ouvertes = [p.stem for p in sorted((e.suivi / "demandes").glob("D*.json"))
                    if not (e.suivi / "reponses" / p.name).exists()]
    if d["termine"]:
        print("Run terminé. Rien à reprendre.")
        return 0
    print("Phase : %s" % d["phase"])
    if ouvertes:
        print("Demandes sans réponse : %s (reprendre par `attendre`)" % ", ".join(ouvertes))
    dec = d["decisions"]
    if not d["scenarios"]:
        print("Reprendre à l'étape 1 (cadrage) : pas de scénarios chargés.")
    elif not (run / "01-challenge.md").exists():
        print("Reprendre à l'étape 2 (challenge produit).")
    elif any(s["statut"] == "proposé" for s in d["scenarios"]):
        print("Reprendre à l'étape 3 (validation des exigences).")
    elif d["interface"] and not d["ecrans"]:
        print("Reprendre à l'étape 4 (UX) : pas d'écrans clés chargés.")
    elif d["interface"] and "structure" not in dec:
        print("Reprendre à l'étape 5 (choix de la structure).")
    elif d["interface"] and "direction" not in dec:
        print("Reprendre à l'étape 6 (choix de la direction visuelle).")
    elif d["interface"] and "prototype" not in dec:
        print("Reprendre à l'étape 7 (prototype).")
    elif not d["lots"]:
        print("Reprendre à l'étape 8 (architecture) : pas de plan chargé.")
    else:
        reste = [lot["id"] for lot in d["lots"] if lot["statut"] != "vérifié"]
        if reste:
            print("Reprendre à l'étape 9 (construction), lots restants : %s" % ", ".join(reste))
        elif not d["recette"]:
            print("Reprendre à l'étape 10 (recette).")
        else:
            print("Reprendre à l'étape 11 (validation finale).")
    return 0


def c_terminer(o):
    with Etat(o.run) as e:
        e.d["termine"] = True
        e.d["phase"] = PHASES[-1]
    journal(o.run, "phase", "Run terminé")
    return 0


def analyser(argv):
    a = argparse.ArgumentParser(description="Suivi d'un run du harnais Code.")
    s = a.add_subparsers(dest="commande")
    s.required = True
    s.add_parser("outils").set_defaults(f=c_outils)
    p = s.add_parser("init"); p.add_argument("run"); p.add_argument("--titre", required=True)
    p.add_argument("--autonomie", choices=AUTONOMIES, default="totale"); p.set_defaults(f=c_init)
    p = s.add_parser("phase"); p.add_argument("run"); p.add_argument("nom"); p.set_defaults(f=c_phase)
    p = s.add_parser("note"); p.add_argument("run"); p.add_argument("texte"); p.set_defaults(f=c_note)
    for nom, f in (("charger", c_charger), ("recette", c_recette), ("etat", c_etat), ("terminer", c_terminer)):
        p = s.add_parser(nom); p.add_argument("run"); p.set_defaults(f=f)
    for nom, f in (("lot", c_lot), ("verifier", c_verifier)):
        p = s.add_parser(nom); p.add_argument("run"); p.add_argument("id"); p.set_defaults(f=f)
    p = s.add_parser("demander"); p.add_argument("run"); p.add_argument("type", choices=("scenarios", "choix"))
    p.add_argument("--titre"); p.add_argument("--question"); p.add_argument("--option", action="append")
    p.add_argument("--recommande", type=int, default=1); p.add_argument("--contexte-fichier")
    p.set_defaults(f=c_demander)
    p = s.add_parser("maquettes"); p.add_argument("run"); p.add_argument("lot", choices=sorted(MAQUETTES))
    p.set_defaults(f=c_maquettes)
    p = s.add_parser("retenir"); p.add_argument("run"); p.add_argument("cle", choices=DECISIONS)
    p.add_argument("valeur"); p.set_defaults(f=c_retenir)
    p = s.add_parser("attendre"); p.add_argument("run"); p.add_argument("id")
    p.add_argument("--delai-min", type=float, default=None); p.add_argument("--pas", type=float, default=2.0)
    p.set_defaults(f=c_attendre)
    p = s.add_parser("traitee"); p.add_argument("run"); p.add_argument("n", type=int); p.set_defaults(f=c_traitee)
    p = s.add_parser("point"); p.add_argument("run"); p.add_argument("--attente", type=float, default=540.0)
    p.add_argument("--pas", type=float, default=2.0); p.set_defaults(f=c_point)
    return a.parse_args(argv)


def main(argv=None):
    o = analyser(argv)
    try:
        return o.f(o)
    except Invalide as e:
        print("invalide :\n%s" % e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
