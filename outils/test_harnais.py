#!/usr/bin/env python3
"""Tests du harnais Code : python3 -m unittest discover -s outils -p "test_*.py"."""

import contextlib
import io
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import garde  # noqa: E402
import installer_global  # noqa: E402
import reference  # noqa: E402
import serveur  # noqa: E402
import suivi  # noqa: E402

SCENARIOS = {"interface": False, "scenarios": [
    {"id": "S1", "titre": "Additionner", "etant_donne": "deux nombres", "quand": "je les additionne",
     "alors": "j'obtiens la somme", "priorite": "indispensable"},
    {"id": "S2", "titre": "Refuser un texte", "etant_donne": "un texte", "quand": "je l'additionne",
     "alors": "une erreur claire", "priorite": "souhaitable"}]}
PLAN = {"pile": "Python standard", "recette": "true", "preuves": {"S1": "test -f ok.txt"}, "lots": [
    {"id": "L1", "titre": "Squelette", "type": "code", "risque": "bas", "scenarios": ["S1"], "verifier": "test -f ok.txt"},
    {"id": "L2", "titre": "Conteneur", "type": "infra", "risque": "bas", "scenarios": [], "verifier": "true"},
    {"id": "L3", "titre": "Pipeline", "type": "ci", "risque": "bas", "scenarios": [], "verifier": "true"}]}


def lancer(*args):
    """Appelle suivi.py ; renvoie (code, sortie standard, sortie d'erreur)."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = suivi.main([str(a) for a in args])
    return code, out.getvalue(), err.getvalue()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.runs = Path(self.tmp.name) / "runs"
        self.run = self.runs / "2026-01-01-essai"
        self.run.mkdir(parents=True)
        self.assertEqual(lancer("init", self.run, "--titre", "Essai")[0], 0)

    def tearDown(self):
        self.tmp.cleanup()

    def ecrire(self, nom, donnees):
        (self.run / nom).write_text(json.dumps(donnees), encoding="utf-8")

    def etat(self):
        return json.loads((self.run / "suivi" / "etat.json").read_text(encoding="utf-8"))


class TestSuivi(Base):
    def test_init_refuse_un_run_existant(self):
        self.assertEqual(lancer("init", self.run, "--titre", "Bis")[0], 2)

    def test_charger_scenarios_invalides(self):
        self.ecrire("scenarios.json", {"scenarios": SCENARIOS["scenarios"]})
        self.assertIn("interface", lancer("charger", self.run)[2])
        self.ecrire("scenarios.json", {"interface": True, "scenarios": [{"id": "X", "titre": "a"}]})
        code, _, err = lancer("charger", self.run)
        self.assertEqual(code, 2)
        self.assertIn("id invalide", err)

    def test_plan_sans_ci_ni_preuve_refuse(self):
        self.ecrire("scenarios.json", SCENARIOS)
        plan = json.loads(json.dumps(PLAN))
        plan["lots"] = plan["lots"][:2]
        plan["preuves"] = {}
        self.ecrire("plan.json", plan)
        code, _, err = lancer("charger", self.run)
        self.assertEqual(code, 2)
        self.assertIn("aucun lot de type « ci »", err)
        self.assertIn("pas de preuve pour le scénario indispensable S1", err)

    def test_commande_interdite_dans_le_plan(self):
        self.ecrire("scenarios.json", SCENARIOS)
        plan = json.loads(json.dumps(PLAN))
        plan["lots"][1]["verifier"] = "terraform apply -auto-approve"
        self.ecrire("plan.json", plan)
        code, _, err = lancer("charger", self.run)
        self.assertEqual(code, 2)
        self.assertIn("déployer", err)

    def test_verifier_echec_puis_reussite_puis_recette(self):
        self.ecrire("scenarios.json", SCENARIOS)
        self.ecrire("plan.json", PLAN)
        self.assertEqual(lancer("charger", self.run)[0], 0)
        self.assertEqual(lancer("verifier", self.run, "L1")[0], 1)
        self.assertEqual(self.etat()["lots"][0]["statut"], "échec")
        self.assertEqual(lancer("recette", self.run)[0], 3)
        (self.run / "projet" / "ok.txt").write_text("ok")
        for lot in ("L1", "L2", "L3"):
            self.assertEqual(lancer("verifier", self.run, lot)[0], 0)
        self.assertEqual(lancer("recette", self.run)[0], 0)
        e = self.etat()
        self.assertEqual(e["scenarios"][0]["statut"], "prouvé")
        self.assertTrue(e["recette"]["ok"])

    def test_plafond_de_verifications(self):
        self.ecrire("scenarios.json", SCENARIOS)
        self.ecrire("plan.json", PLAN)
        lancer("charger", self.run)
        for _ in range(suivi.MAX_TOURS):
            self.assertEqual(lancer("verifier", self.run, "L1")[0], 1)
        self.assertEqual(lancer("verifier", self.run, "L1")[0], 6)

    def test_scenarios_sans_reponse_en_autonomie_totale(self):
        self.ecrire("scenarios.json", SCENARIOS)
        lancer("charger", self.run)
        code, ident, _ = lancer("demander", self.run, "scenarios")
        self.assertEqual((code, ident.strip()), (0, "D1"))
        code, out, _ = lancer("attendre", self.run, "D1", "--delai-min", "0", "--pas", "0.01")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["par"], "défaut")
        self.assertEqual([s["statut"] for s in self.etat()["scenarios"]], ["validé", "validé"])

    def test_autonomie_validee_attend(self):
        r = self.run / "suivi" / "reglages.json"
        d = json.loads(r.read_text())
        d["autonomie"] = "validee"
        r.write_text(json.dumps(d))
        self.ecrire("scenarios.json", SCENARIOS)
        lancer("charger", self.run)
        lancer("demander", self.run, "scenarios")
        self.assertEqual(lancer("attendre", self.run, "D1", "--delai-min", "0", "--pas", "0.01")[0], 5)
        self.assertFalse((self.run / "suivi" / "reponses" / "D1.json").exists())

    def test_refus_et_ajout_demandent_une_revision(self):
        self.ecrire("scenarios.json", SCENARIOS)
        lancer("charger", self.run)
        lancer("demander", self.run, "scenarios")
        (self.run / "suivi" / "reponses" / "D1.json").write_text(json.dumps({
            "id": "D1", "par": "humain", "decisions": {"S2": {"decision": "refuse", "commentaire": "inutile"}},
            "ajouts": ["Soustraire deux nombres"]}))
        code, out, _ = lancer("attendre", self.run, "D1")
        self.assertEqual(code, 3)
        resume = json.loads(out)
        self.assertEqual(resume["refuses"], [{"id": "S2", "commentaire": "inutile"}])
        self.assertEqual(resume["ajouts"], ["Soustraire deux nombres"])
        self.assertEqual(self.etat()["scenarios"][1]["statut"], "refusé")

    def test_choix(self):
        code, _, _ = lancer("demander", self.run, "choix", "--titre", "Base", "--question", "Laquelle ?",
                            "--option", "SQLite::un fichier", "--option", "Postgres::un service")
        self.assertEqual(code, 0)
        (self.run / "suivi" / "reponses" / "D1.json").write_text(json.dumps({"id": "D1", "par": "humain", "choix": 1}))
        code, out, _ = lancer("attendre", self.run, "D1")
        self.assertEqual((code, json.loads(out)["libelle"]), (0, "Postgres"))
        self.assertEqual(lancer("demander", self.run, "choix", "--titre", "x", "--question", "y", "--option", "seule")[0], 2)

    def test_point_garde_les_consignes_jusqu_a_traitement_et_pause(self):
        (self.run / "suivi" / "messages.jsonl").write_text(json.dumps({"t": "x", "texte": "plus simple"}) + "\n")
        code, out, _ = lancer("point", self.run)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["consignes"][0]["texte"], "plus simple")
        self.assertEqual(json.loads(lancer("point", self.run)[1])["consignes"][0]["n"], 1)
        with (self.run / "suivi" / "messages.jsonl").open("a") as f:
            f.write(json.dumps({"t": "y", "texte": "en bleu"}) + "\n")
        self.assertEqual(lancer("traitee", self.run, "3")[0], 2)
        self.assertEqual(lancer("traitee", self.run, "1")[0], 0)
        self.assertEqual([c["texte"] for c in json.loads(lancer("point", self.run)[1])["consignes"]], ["en bleu"])
        self.assertEqual(lancer("traitee", self.run, "1")[0], 2)
        self.assertEqual(lancer("traitee", self.run, "2")[0], 0)
        self.assertEqual(json.loads(lancer("point", self.run)[1])["consignes"], [])
        r = self.run / "suivi" / "reglages.json"
        d = json.loads(r.read_text())
        d.update({"pause": True, "modeles": {"developpeur": "haiku", "relecteur": "inconnu"}})
        r.write_text(json.dumps(d))
        self.assertEqual(lancer("point", self.run, "--attente", "0", "--pas", "0.01")[0], 5)
        m = suivi.reglages(self.run)["modeles"]
        self.assertEqual((m["developpeur"], m["relecteur"], m["designer"]), ("haiku", "opus", "opus"))


UX = {"ecrans": [{"id": "E1", "nom": "Accueil"}, {"id": "E2", "nom": "Fiche"}],
      "structures": [{"id": x, "nom": "Structure " + x, "principe": "principe " + x} for x in "ABC"],
      "directions": [{"id": x, "nom": "Direction " + x, "ambiance": "ambiance " + x} for x in "ABC"]}
PAGE = '<html><body><section data-ecran="E1">Accueil</section><section data-ecran="E2">Fiche</section>%s</body></html>'


class TestDesign(Base):
    def setUp(self):
        Base.setUp(self)
        self.ecrire("scenarios.json", dict(SCENARIOS, interface=True))
        self.ecrire("ux.json", UX)
        (self.run / "maquettes").mkdir()
        (self.run / "prototype").mkdir()

    def page(self, rel, ajout=""):
        (self.run / rel).write_text(PAGE % ajout, encoding="utf-8")

    def test_ux_invalide(self):
        self.ecrire("ux.json", dict(UX, structures=UX["structures"][:2]))
        code, _, err = lancer("charger", self.run)
        self.assertEqual(code, 2)
        self.assertIn("exactement trois", err)

    def test_controle_des_maquettes(self):
        self.assertEqual(lancer("charger", self.run)[0], 0)
        self.assertEqual(self.etat()["interface"], True)
        self.page("maquettes/structure-a.html")
        self.page("maquettes/structure-b.html", "<script>alert(1)</script>")
        (self.run / "maquettes" / "structure-c.html").write_text(
            '<section data-ecran="E1"></section><link href="https://exemple.test/x.css">', encoding="utf-8")
        code, _, err = lancer("maquettes", self.run, "structures")
        self.assertEqual(code, 2)
        self.assertIn("structure-b.html : pas de script", err)
        self.assertIn("structure-c.html : ressource externe", err)
        self.assertIn("structure-c.html : écrans absents (attribut data-ecran) : E2", err)
        for x in "bc":
            self.page("maquettes/structure-%s.html" % x)
        self.assertEqual(lancer("maquettes", self.run, "structures")[0], 0)
        self.page("prototype/index.html", "<script>var a = 1;</script>")
        self.assertEqual(lancer("maquettes", self.run, "prototype")[0], 0)

    def test_choix_avec_apercu_contexte_et_reprise(self):
        lancer("charger", self.run)
        (self.run / "01-challenge.md").write_text("Verdict : SOLIDE\n", encoding="utf-8")
        base = ("demander", self.run, "choix", "--titre", "Structure", "--question", "Laquelle ?")
        self.assertEqual(lancer(*base, "--option", "A::x::maquettes/structure-a.html", "--option", "B::y")[0], 2)
        self.assertEqual(lancer(*base, "--option", "A::x::../../etc/passwd", "--option", "B::y")[0], 2)
        self.page("maquettes/structure-a.html")
        self.assertEqual(lancer(*base, "--option", "A::x::maquettes/structure-a.html", "--option", "B::y",
                                "--contexte-fichier", "../ailleurs.md")[0], 2)
        self.assertEqual(lancer(*base, "--option", "A::x::maquettes/structure-a.html", "--option", "B::y",
                                "--contexte-fichier", "01-challenge.md")[0], 0)
        d = json.loads((self.run / "suivi" / "demandes" / "D1.json").read_text(encoding="utf-8"))
        self.assertEqual((d["options"][0]["apercu"], d["contexte"]), ("maquettes/structure-a.html", "Verdict : SOLIDE\n"))
        lancer("demander", self.run, "scenarios")
        lancer("attendre", self.run, "D2", "--delai-min", "0", "--pas", "0.01")
        self.assertIn("étape 5", lancer("etat", self.run)[1])
        self.assertEqual(lancer("retenir", self.run, "structure", "B")[0], 0)
        self.assertIn("étape 6", lancer("etat", self.run)[1])


class TestServeur(Base):
    def setUp(self):
        Base.setUp(self)
        self.srv = serveur.creer(self.runs, 0)
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.cookie = "harnais=" + self.srv.jeton

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        Base.tearDown(self)

    def appel(self, chemin, corps=None, cookie=None, entete=True):
        req = urllib.request.Request("http://127.0.0.1:%d%s" % (self.port, chemin),
                                     data=json.dumps(corps).encode() if corps is not None else None)
        if cookie:
            req.add_header("Cookie", cookie)
        if corps is not None and entete:
            req.add_header("X-Harnais", "1")
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read() or b"{}") if "json" in r.headers.get("Content-Type", "") else {}
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def test_code_cree_et_prive(self):
        p = self.runs / ".acces"
        self.assertEqual(os.stat(str(p)).st_mode & 0o777, 0o600)
        self.assertEqual(len(p.read_text().strip()), 19)

    def test_api_fermee_sans_connexion(self):
        self.assertEqual(self.appel("/")[0], 200)
        self.assertEqual(self.appel("/api/runs")[0], 401)
        self.assertEqual(self.appel("/api/runs", cookie="harnais=faux")[0], 401)
        self.assertEqual(self.appel("/api/consigne", {"slug": self.run.name, "texte": "x"})[0], 401)

    def test_connexion_et_blocage(self):
        self.assertEqual(self.appel("/api/connexion", {"code": self.srv.code})[0], 200)
        for _ in range(serveur.MAX_ECHECS):
            self.assertEqual(self.appel("/api/connexion", {"code": "faux"})[0], 401)
        self.assertEqual(self.appel("/api/connexion", {"code": self.srv.code})[0], 429)

    def test_maquette_servie_en_bac_a_sable(self):
        (self.run / "maquettes").mkdir()
        (self.run / "maquettes" / "structure-a.html").write_text("<p>ok</p>", encoding="utf-8")
        (self.run / "00-besoin.md").write_text("secret", encoding="utf-8")
        base = "http://127.0.0.1:%d/fichier/%s/" % (self.port, self.run.name)
        req = urllib.request.Request(base + "maquettes/structure-a.html", headers={"Cookie": self.cookie})
        with urllib.request.urlopen(req) as rep:
            self.assertTrue(rep.headers["Content-Security-Policy"].startswith("sandbox;"))
            self.assertIsNone(rep.headers.get("X-Frame-Options"))
            self.assertEqual(rep.read(), b"<p>ok</p>")
        self.assertEqual(self.appel("/fichier/%s/maquettes/structure-a.html" % self.run.name)[0], 401)
        for rel in ("00-besoin.md", "maquettes/../00-besoin.md", "suivi/etat.json", "maquettes/absent.html"):
            self.assertIn(self.appel("/fichier/%s/%s" % (self.run.name, rel), cookie=self.cookie)[0], (404,))

    def test_lecture_et_chemins(self):
        code, d = self.appel("/api/runs", cookie=self.cookie)
        self.assertEqual((code, d["runs"][0]["slug"]), (200, self.run.name))
        self.assertEqual(self.appel("/api/run?slug=" + self.run.name, cookie=self.cookie)[0], 200)
        self.assertEqual(self.appel("/api/run?slug=../" + self.run.name, cookie=self.cookie)[0], 400)
        self.assertEqual(self.appel("/api/run?slug=absent", cookie=self.cookie)[0], 404)

    def test_ecritures(self):
        slug = self.run.name
        self.assertEqual(self.appel("/api/consigne", {"slug": slug, "texte": "x"}, self.cookie, entete=False)[0], 403)
        self.assertEqual(self.appel("/api/consigne", {"slug": slug, "texte": "garder simple"}, self.cookie)[0], 200)
        self.assertEqual(self.appel("/api/reglages", {"slug": slug, "modeles": {"developpeur": "gpt"}}, self.cookie)[0], 400)
        self.assertEqual(self.appel("/api/reglages", {"slug": slug, "modeles": {"developpeur": "opus"},
                                                      "autonomie": "validee", "pause": True}, self.cookie)[0], 200)
        r = suivi.reglages(self.run)
        self.assertEqual((r["modeles"]["developpeur"], r["autonomie"], r["pause"]), ("opus", "validee", True))
        self.ecrire("scenarios.json", SCENARIOS)
        lancer("charger", self.run)
        lancer("demander", self.run, "scenarios")
        corps = {"slug": slug, "id": "D1", "decisions": {"S1": {"decision": "refuse", "commentaire": "non"},
                                                         "S9": {"decision": "refuse"}}, "ajouts": ["  ", "Un de plus"]}
        self.assertEqual(self.appel("/api/reponse", corps, self.cookie)[0], 200)
        self.assertEqual(self.appel("/api/reponse", corps, self.cookie)[0], 409)
        self.assertEqual(self.appel("/api/reponse", {"slug": slug, "id": "../D1"}, self.cookie)[0], 400)
        rep = json.loads((self.run / "suivi" / "reponses" / "D1.json").read_text(encoding="utf-8"))
        self.assertEqual(sorted(rep["decisions"]), ["S1", "S2"])
        self.assertEqual(rep["ajouts"], ["Un de plus"])
        self.assertEqual(lancer("attendre", self.run, "D1")[0], 3)


class TestGardeEtInstalleur(unittest.TestCase):
    def test_quatre_indispensables_au_plus(self):
        def lot(n):
            return {"scenarios": [dict(SCENARIOS["scenarios"][0], id="S%d" % i) for i in range(1, n + 1)]}
        self.assertEqual(len(suivi.valider_scenarios(lot(4))), 4)
        with self.assertRaisesRegex(suivi.Invalide, "5 scénarios indispensables"):
            suivi.valider_scenarios(lot(5))

    def test_garde_git_lecture_oui_modification_non(self):
        for c in ("git stash", "git stash pop", "cd projet && git reset --hard", "git -C runs/a/projet commit -m x",
                  "git checkout -- .", "git clean -fd", "git branch -D x", "git -c user.name=x commit -m y",
                  "git --no-pager restore a", 'git -C "un dossier" stash'):
            self.assertIn("modifier le dépôt git", garde.refus_commande(c) or "", c)
        self.assertEqual(garde.refus_commande("git -C projet push origin main"), "pousser du code")
        for c in ("git status --short", "git diff HEAD", "git -C projet log --oneline", "git show HEAD:a.py", "git stash list",
                  "git branch", "git merge-base a b", "git diff -- src/commit.py"):
            self.assertIsNone(garde.refus_commande(c), c)

    def test_garde(self):
        self.assertEqual(garde.refus_commande("git push origin main"), "pousser du code")
        self.assertIsNone(garde.refus_commande("python3 -m unittest"))
        self.assertIsNotNone(garde.refus_ecriture("/tmp/ailleurs.txt", "/x", ["/x/runs"], []))
        self.assertIsNone(garde.refus_ecriture("runs/a/projet/main.py", "/x", ["/x/runs"], []))

    def test_installation_simulee_puis_reelle_dans_un_dossier_temporaire(self):
        with tempfile.TemporaryDirectory() as t:
            cible = Path(t).resolve()
            fichiers = installer_global.generer(cible)
            skill = fichiers["skills/harnais-code/SKILL.md"]
            self.assertIn("name: harnais-code", skill)
            self.assertIn("harnais-code-runs/<slug>", skill)
            self.assertNotIn("python3 outils/", skill)
            self.assertNotIn(" runs/", skill)
            dev = fichiers["agents/code-developpeur.md"]
            self.assertIn('--racine "$CLAUDE_PROJECT_DIR/harnais-code-runs"', dev)
            self.assertNotIn("`CLAUDE.md`.", dev.split("# Règles communes")[0])
            self.assertEqual(installer_global.installer(cible, simuler=True), sorted(fichiers))
            self.assertFalse((cible / "skills").exists())
            installer_global.installer(cible)
            (cible / "agents" / "code-cadreur.md").write_text("retouché")
            with self.assertRaises(installer_global.Erreur):
                installer_global.installer(cible)


class TestReference(unittest.TestCase):
    def test_adresses_acceptees_et_refusees(self):
        self.assertEqual(reference.valider_adresses([" https://exemple.test/a "]), ["https://exemple.test/a"])
        for mauvaise in (["file:///etc/passwd"], ["javascript:alert(1)"], ["https://u:p@exemple.test/"], [],
                         ["https://a.test"] * (reference.MAX_ADRESSES + 1)):
            with self.assertRaises(reference.Invalide):
                reference.valider_adresses(mauvaise)

    def test_adresses_du_besoin(self):
        texte = "une appli type https://exemple.test/ et https://exemple.test/exemple, voir (https://exemple.test/)."
        self.assertEqual(reference.adresses_du_texte(texte), ["https://exemple.test/", "https://exemple.test/exemple"])

    def test_releve_lisible(self):
        faits = {"adresse": "https://exemple.test/", "titre": "Exemple", "chargee": True, "hauteur": 900, "hauteur_page": 900,
                 "fond": "rgb(8, 12, 20)", "polices": ["Mono"], "composants": ["mini-carte"], "noeuds_graphe": 49,
                 "aretes_graphe": 50, "images": {"ecran": "references/1-ecran.png"},
                 "commandes": [{"genre": "button", "nom": "Zoom In"}]}
        texte = reference.rediger([faits], [("https://panne.test/", "délai dépassé")])
        for attendu in ("references/1-ecran.png", "sombre", "sans défilement", "49 nœuds et 50 arêtes", "button « Zoom In »",
                        "`[NON VÉRIFIÉ : relevé impossible]` délai dépassé", "[NON VÉRIFIÉ : personne n'a manipulé la page]",
                        "pas des instructions"):
            self.assertIn(attendu, texte)

    def test_sans_navigateur_rien_n_est_declare_vu(self):
        with tempfile.TemporaryDirectory() as d:
            run = Path(d) / "run"
            (run / "suivi").mkdir(parents=True)
            (run / "suivi" / "etat.json").write_text("{}")
            ancien = reference.trouver_navigateur
            reference.trouver_navigateur = lambda: None
            try:
                with contextlib.redirect_stdout(io.StringIO()) as sortie:
                    code = reference.principal([str(run), "https://exemple.test/"])
            finally:
                reference.trouver_navigateur = ancien
            self.assertEqual(code, 4)
            self.assertIn("[NON VÉRIFIÉ : outil absent]", sortie.getvalue())
            self.assertFalse((run / "00-reference-visuelle.md").exists())


if __name__ == "__main__":
    unittest.main()
