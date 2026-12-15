#!/usr/bin/env python3
"""Site de suivi du harnais Code : avancement en direct, validations, choix des modèles, consignes.

    serveur.py --runs DOSSIER [--port 8787] [--distant]

Par défaut le site n'écoute que sur cette machine (127.0.0.1). Avec --distant il écoute sur toutes
les interfaces : à n'utiliser que derrière un tunnel ou un réseau privé qui chiffre la connexion.
L'accès demande toujours le code écrit dans DOSSIER/.acces (créé au premier lancement, lisible par
vous seul). Supprimer ce fichier et relancer change le code et déconnecte tout le monde.

Le site ne lance aucune commande. Il lit l'état des runs et n'écrit que trois fichiers par run :
`suivi/reponses/<id>.json`, `suivi/reglages.json` et `suivi/messages.jsonl`.
"""

import argparse
import hashlib
import hmac
import json
import os
import re
import secrets
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ICI = Path(__file__).resolve().parent
SLUG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}$")
IDENT = re.compile(r"^D\d{1,4}$")
ROLES = ("cadreur", "challenger", "designer", "architecte", "developpeur", "relecteur")
FICHIER = re.compile(r"^/fichier/([A-Za-z0-9][A-Za-z0-9._-]{0,80})/((maquettes|prototype)/[A-Za-z0-9._-]{1,60}\.html)$")
CSP_SITE = ("default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; "
            "img-src data:; frame-src 'self'; base-uri 'none'; form-action 'none'")
# Une maquette est écrite par un agent : elle s'affiche dans un bac à sable, sans accès au site ni à son cookie.
CSP_MAQUETTE = "sandbox%s; default-src 'unsafe-inline' data:; frame-ancestors 'self'; base-uri 'none'; form-action 'none'"
MODELES = ("haiku", "sonnet", "opus", "fable")
AUTONOMIES = ("totale", "validee")
ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"
MAX_CORPS = 64 * 1024
MAX_ECHECS, BLOCAGE = 5, 60
VERROU = threading.Lock()


class Refus(Exception):
    def __init__(self, code, message):
        Exception.__init__(self, message)
        self.code = code


def code_acces(runs):
    p = runs / ".acces"
    if not p.exists():
        runs.mkdir(parents=True, exist_ok=True)
        fd = os.open(str(p), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write("-".join("".join(secrets.choice(ALPHABET) for _ in range(4)) for _ in range(4)) + "\n")
    return p.read_text(encoding="utf-8").strip()


def lire_json(chemin, defaut):
    try:
        return json.loads(Path(chemin).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return defaut


def ecrire_json(chemin, donnees):
    chemin = Path(chemin)
    tmp = chemin.with_name(chemin.name + ".tmp%d" % threading.get_ident())
    tmp.write_text(json.dumps(donnees, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    os.replace(str(tmp), str(chemin))


def dossier_run(runs, slug):
    if not isinstance(slug, str) or not SLUG.match(slug):
        raise Refus(400, "run invalide")
    d = runs / slug / "suivi"
    if not (d / "etat.json").is_file():
        raise Refus(404, "run inconnu")
    return d


def liste_runs(runs):
    sortie = []
    for p in sorted(runs.glob("*/suivi/etat.json"), reverse=True):
        e = lire_json(p, None)
        if not isinstance(e, dict):
            continue
        d = p.parent
        attente = sum(1 for x in d.glob("demandes/D*.json") if not (d / "reponses" / x.name).exists())
        sortie.append({"slug": p.parent.parent.name, "titre": e.get("titre", ""), "phase": e.get("phase", ""),
                       "termine": bool(e.get("termine")), "attente": attente, "maj": e.get("maj", "")})
    return sortie


def detail_run(runs, slug):
    d = dossier_run(runs, slug)
    demandes = []
    for p in sorted(d.glob("demandes/D*.json"), key=lambda x: int(x.stem[1:])):
        dem = lire_json(p, None)
        if isinstance(dem, dict):
            dem["reponse"] = lire_json(d / "reponses" / p.name, None)
            demandes.append(dem)
    lignes = []
    try:
        for x in (d / "journal.jsonl").read_text(encoding="utf-8").splitlines()[-120:]:
            try:
                lignes.append(json.loads(x))
            except ValueError:
                pass
    except OSError:
        pass
    r = lire_json(d / "reglages.json", {})
    return {"etat": lire_json(d / "etat.json", {}), "demandes": demandes, "journal": lignes,
            "reglages": {"modeles": r.get("modeles") or {}, "autonomie": r.get("autonomie", "totale"),
                         "pause": bool(r.get("pause"))},
            "choix_modeles": MODELES, "roles": ROLES}


def repondre(runs, corps):
    d = dossier_run(runs, corps.get("slug"))
    ident = corps.get("id")
    if not isinstance(ident, str) or not IDENT.match(ident):
        raise Refus(400, "demande invalide")
    dem = lire_json(d / "demandes" / (ident + ".json"), None)
    if not isinstance(dem, dict):
        raise Refus(404, "demande inconnue")
    cible = d / "reponses" / (ident + ".json")
    rep = {"id": ident, "par": "humain", "date": time.strftime("%Y-%m-%dT%H:%M:%S"),
           "commentaire": str(corps.get("commentaire") or "")[:1000]}
    if dem.get("type") == "choix":
        i = corps.get("choix")
        if not isinstance(i, int) or isinstance(i, bool) or not (0 <= i < len(dem.get("options", []))):
            raise Refus(400, "option invalide")
        rep["choix"] = i
    else:
        connus = set(s["id"] for s in dem.get("scenarios", []))
        brut = corps.get("decisions") if isinstance(corps.get("decisions"), dict) else {}
        rep["decisions"] = {}
        for sid in connus:
            dec = brut.get(sid) if isinstance(brut.get(sid), dict) else {}
            rep["decisions"][sid] = {"decision": "refuse" if dec.get("decision") == "refuse" else "valide",
                                     "commentaire": str(dec.get("commentaire") or "")[:500]}
        ajouts = corps.get("ajouts") if isinstance(corps.get("ajouts"), list) else []
        rep["ajouts"] = [str(a)[:500] for a in ajouts if str(a).strip()][:6]
    with VERROU:
        if cible.exists():
            raise Refus(409, "cette demande a déjà une réponse")
        ecrire_json(cible, rep)
    return {"ok": True}


def regler(runs, corps):
    d = dossier_run(runs, corps.get("slug"))
    with VERROU:
        r = lire_json(d / "reglages.json", {})
        if not isinstance(r, dict):
            r = {}
        if isinstance(corps.get("modeles"), dict):
            modeles = dict(r.get("modeles") or {})
            for role, modele in corps["modeles"].items():
                if role not in ROLES or modele not in MODELES:
                    raise Refus(400, "modèle ou rôle invalide")
                modeles[role] = modele
            r["modeles"] = modeles
        if "autonomie" in corps:
            if corps["autonomie"] not in AUTONOMIES:
                raise Refus(400, "autonomie invalide")
            r["autonomie"] = corps["autonomie"]
        if "pause" in corps:
            if not isinstance(corps["pause"], bool):
                raise Refus(400, "pause invalide")
            r["pause"] = corps["pause"]
        ecrire_json(d / "reglages.json", r)
    return {"ok": True}


def consigne(runs, corps):
    d = dossier_run(runs, corps.get("slug"))
    texte = str(corps.get("texte") or "").strip()
    if not texte:
        raise Refus(400, "consigne vide")
    ligne = json.dumps({"t": time.strftime("%Y-%m-%dT%H:%M:%S"), "texte": texte[:1500]}, ensure_ascii=False)
    with VERROU:
        with open(str(d / "messages.jsonl"), "a", encoding="utf-8") as f:
            f.write(ligne + "\n")
    return {"ok": True}


class Site(BaseHTTPRequestHandler):
    server_version = "HarnaisCode"
    sys_version = ""

    def log_message(self, *_):
        pass

    def envoyer(self, code, corps, typ="application/json; charset=utf-8", entetes=(), csp=CSP_SITE):
        if not isinstance(corps, bytes):
            corps = json.dumps(corps, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", typ)
        self.send_header("Content-Length", str(len(corps)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if csp == CSP_SITE:
            self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", csp)
        for nom, valeur in entetes:
            self.send_header(nom, valeur)
        self.end_headers()
        self.wfile.write(corps)

    def connecte(self):
        brut = self.headers.get("Cookie") or ""
        for morceau in brut.split(";"):
            nom, _, valeur = morceau.strip().partition("=")
            if nom == "harnais" and hmac.compare_digest(valeur, self.server.jeton):
                return True
        return False

    def corps(self):
        if self.headers.get("X-Harnais") != "1":
            raise Refus(403, "requête refusée")
        try:
            taille = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise Refus(400, "requête invalide")
        if taille <= 0 or taille > MAX_CORPS:
            raise Refus(413, "requête vide ou trop longue")
        try:
            d = json.loads(self.rfile.read(taille).decode("utf-8"))
        except ValueError:
            raise Refus(400, "JSON illisible")
        if not isinstance(d, dict):
            raise Refus(400, "objet attendu")
        return d

    def connexion(self):
        srv = self.server
        with VERROU:
            if time.time() < srv.bloque_jusqu:
                raise Refus(429, "trop d'essais, réessayez dans une minute")
        code = str(self.corps().get("code") or "").strip().lower()
        if not hmac.compare_digest(code.encode("utf-8"), srv.code.encode("utf-8")):
            with VERROU:
                srv.echecs += 1
                if srv.echecs >= MAX_ECHECS:
                    srv.echecs, srv.bloque_jusqu = 0, time.time() + BLOCAGE
            raise Refus(401, "code d'accès incorrect")
        with VERROU:
            srv.echecs = 0
        cookie = "harnais=%s; Path=/; HttpOnly; SameSite=Strict; Max-Age=2592000" % srv.jeton
        if self.headers.get("X-Forwarded-Proto") == "https":
            cookie += "; Secure"
        self.envoyer(200, {"ok": True}, entetes=(("Set-Cookie", cookie),))

    def traiter(self, methode):
        url = urlparse(self.path)
        runs = self.server.runs
        try:
            if methode == "GET" and url.path == "/":
                return self.envoyer(200, (ICI / "site.html").read_bytes(), "text/html; charset=utf-8")
            if methode == "POST" and url.path == "/api/connexion":
                return self.connexion()
            fichier = FICHIER.match(url.path) if methode == "GET" else None
            if not fichier and not url.path.startswith("/api/"):
                raise Refus(404, "introuvable")
            if not self.connecte():
                raise Refus(401, "connexion requise")
            if fichier:
                cible = dossier_run(runs, fichier.group(1)).parent / fichier.group(2)
                if cible.is_symlink() or not cible.is_file():
                    raise Refus(404, "fichier inconnu")
                bac = " allow-scripts" if fichier.group(3) == "prototype" else ""
                return self.envoyer(200, cible.read_bytes(), "text/html; charset=utf-8", csp=CSP_MAQUETTE % bac)
            if methode == "GET" and url.path == "/api/runs":
                return self.envoyer(200, {"runs": liste_runs(runs)})
            if methode == "GET" and url.path == "/api/run":
                return self.envoyer(200, detail_run(runs, (parse_qs(url.query).get("slug") or [""])[0]))
            actions = {"/api/reponse": repondre, "/api/reglages": regler, "/api/consigne": consigne}
            if methode == "POST" and url.path in actions:
                return self.envoyer(200, actions[url.path](runs, self.corps()))
            raise Refus(404, "introuvable")
        except Refus as e:
            self.envoyer(e.code, {"erreur": str(e)})
        except Exception:  # ne jamais renvoyer de détail interne
            self.envoyer(500, {"erreur": "erreur du serveur"})

    def do_GET(self):
        self.traiter("GET")

    def do_POST(self):
        self.traiter("POST")


def creer(runs, port, distant=False):
    runs = Path(runs).resolve()
    srv = ThreadingHTTPServer(("0.0.0.0" if distant else "127.0.0.1", port), Site)
    srv.daemon_threads = True
    srv.runs, srv.code = runs, code_acces(runs)
    srv.jeton = hashlib.sha256(("session:" + srv.code).encode("utf-8")).hexdigest()
    srv.echecs, srv.bloque_jusqu = 0, 0.0
    return srv


def main(argv=None):
    a = argparse.ArgumentParser(description="Site de suivi du harnais Code.")
    a.add_argument("--runs", required=True, help="dossier qui contient les runs")
    a.add_argument("--port", type=int, default=8787)
    a.add_argument("--distant", action="store_true", help="écouter sur toutes les interfaces")
    o = a.parse_args(argv)
    try:
        srv = creer(o.runs, o.port, o.distant)
    except OSError as e:
        print("erreur : port %d indisponible (%s). Le site tourne peut-être déjà." % (o.port, e), file=sys.stderr)
        return 1
    print("Site de suivi : http://localhost:%d" % o.port)
    print("Code d'accès : dans le fichier %s" % (srv.runs / ".acces"))
    if o.distant:
        print("Écoute sur toutes les interfaces : à garder derrière un tunnel ou un réseau privé chiffré.")
    sys.stdout.flush()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
