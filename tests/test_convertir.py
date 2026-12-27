"""python3 -m unittest discover tests   (le test CD demande 7z, gcab et chmcmd)"""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE))
import convertir as c  # noqa: E402
from depanneurs import Reseau  # noqa: E402

CHMCMD = shutil.which("chmcmd") or shutil.which("chmcmd-3.2.2")


class Liens(unittest.TestCase):
    def test_formes(self):
        for url, attendu in {
            "b.htm#x": ("aide/dir/b.htm", "x"),
            "../B%20c.htm": ("aide/b_c.htm", ""),
            "/r.htm": ("aide/r.htm", ""),
            "#ici": ("aide/dir/a.htm", "ici"),
            r"mk:@MSITStore:C:\WINDOWS\Help\Autre.chm::\p\q.htm": ("autre/p/q.htm", ""),
            "ms-its:%windir%\\help\\autre.chm::/q.htm#z": ("autre/q.htm", "z"),
            "hcp://services/layout/contentonly?topic=ms-its%3Aautre.chm%3A%3A/q.htm": ("autre/q.htm", ""),
            "hcp://system/home.htm": ("helpctr/system/home.htm", ""),
            "javascript:x()": None,
            "../../../../etc/passwd": ("aide/etc/passwd", ""),
        }.items():
            self.assertEqual(c.resoudre(url, "aide/dir/a.htm"), attendu, url)

    def test_nettoyage(self):
        doc, titre, texte = c.convertir_page(
            "a/b.htm", '<title>T</title><script>1<2</script><p onclick="x()" style="behavior:url(#d)">&#146;&lt;b'
            '<img src="http://x/y.gif"><xml><z>non</z></xml>', c.Contexte({"a/b.htm"}))
        for absent in ("<script", "onclick", "behavior", "http://x", "non<"):
            self.assertNotIn(absent, doc)
        self.assertIn("’&lt;b", doc)
        self.assertEqual((titre, texte), ("T", "’<b"))

    def test_liens_scriptes(self):
        ctx = c.Contexte({"a/b.htm", "a/c.htm", "d/e.htm"}, {"a/c.htm": "Titre C", "d/e.htm": "Titre E"},
                         {"id_c": ["a/c.htm"], "id_e": ["d/e.htm"]}, {"gls_x": 'Une "définition"'})
        doc = c.convertir_page(
            "a/b.htm", '<a id="relTopics" href="CHM=a.chm;d.chm META=id_c;id_e;absent">Connexes</a>'
            '<a id="wPopup" href="HELP=glossary.hlp TOPIC=gls_x">x</a>'
            '<a id="shortcut" href="EXEC=,cmd.exe,, CHM=ntshared.chm FILE=alt.htm">cmd</a>'
            '<a id="expand" href="#">Voir</a><div class="expand">Texte</div>', ctx)[0]
        self.assertIn('Connexes</span><ul><li><a href="c.htm">Titre C</a></li>'
                      '<li><a href="../d/e.htm">Titre E</a></li></ul>', doc)
        self.assertIn('title="Une &quot;définition&quot;">x</a>', doc)
        self.assertIn('class="indisponible"', doc)
        self.assertIn('<a class="deplier" href="#">Voir</a><div class="expand">Texte</div>', doc)


DSC = '''network
{
  HXTITLETxt: "Dépanneur d\\'essai\\r";
}

node Cable
{
  type: discrete[2] = {"a", "b"};
  MS_label: fixobs;
  MS_cost_fix: 1.0;
}
node Carte
{
  type: discrete[2] = {"a", "b"};
  MS_label: fixobs;
  MS_cost_fix: 10.0;
}
node Panne
{
  type: discrete[2] = {"a", "b"};
  MS_label: problem;
}
probability(Cable)
{
  0.9, 0.1;
}
probability(Carte)
{
  0.9, 0.1;
}
probability(Panne | Cable, Carte)
{
  function: max;
  (0, 0): 1.0, 0.0;
  (0, 1): 0.0, 1.0;
  (1, 0): 0.0, 1.0;
}
'''


class Depanneurs(unittest.TestCase):
    def test_sequences(self):
        r = Reseau(DSC)
        # La séquence de Microsoft est reprise telle quelle
        self.assertEqual(r.sequences("MAPFROM 2:1\nMAPTO 1,0\n"), ({"2:1": [1, 0]}, False))
        # Un cache périmé (nœud 9 inexistant) est recalculé : à chances égales, le moins coûteux d'abord
        cache, recalcule = r.sequences("MAPFROM 2:1\nMAPTO 9,0\n")
        self.assertTrue(recalcule)
        self.assertEqual(cache["2:1"], [0, 1])
        self.assertEqual(cache["0:0,2:1"], [1])
        self.assertEqual(r.exporter("", lambda x: x)["titre"], "Dépanneur d'essai")

    def test_textes_communs(self):
        textes = {"os": "Windows XP", "menu_smsimple": 'Menu de <span class="reuse" id="os">X</span>'}
        self.assertEqual(c.inserer_textes('<span class="smart" id="Menu">XOX</span>', textes),
                         '<span class="smart" id="Menu">Menu de <span class="reuse" id="os">Windows XP</span></span>')


@unittest.skipUnless(CHMCMD and shutil.which("gcab") and shutil.which("7z"), "outils absents")
class CommeSurLeCD(unittest.TestCase):
    def test_archives(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            src, cd, out = t / "src", t / "I386", t / "docs"
            shutil.copytree(RACINE / "exemple/exemple", src)
            cd.mkdir()
            pages = [p.relative_to(src).as_posix() for p in src.rglob("*") if p.is_file()]
            (src / "p.hhp").write_text("[OPTIONS]\nCompiled file=exemple.chm\nContents file=exemple.hhc\n"
                                       "Index file=exemple.hhk\nDefault topic=Bienvenue.htm\n[FILES]\n"
                                       + "\n".join(pages), "cp1252")
            subprocess.run([CHMCMD, "p.hhp"], cwd=src, check=True, capture_output=True)
            subprocess.run(["gcab", "-c", "-z", "-n", cd / "EXEMPLE.CH_", src / "exemple.chm"], check=True)
            (t / "t.hht").write_text(
                '<?xml version="1.0"?><METADATA><TAXONOMY_ENTRIES>'
                '<TAXONOMY_ENTRY CATEGORY="" ENTRY="Net" TITLE="Mise en réseau" ACTION="ADD"/>'
                '<TAXONOMY_ENTRY CATEGORY="Net" TITLE="Partager" ACTION="ADD" '
                'URI="ms-its:%windir%\\help\\exemple.chm::/reseau/partager une connexion.htm"/>'
                '</TAXONOMY_ENTRIES></METADATA>', "utf-8")
            subprocess.run(["gcab", "-c", "-z", "-n", cd / "PCHDT_P3.CAB", t / "t.hht"], check=True)
            c.convertir(cd, out)
            self.assertEqual(json.loads((out / "donnees/sommaire.json").read_text("utf-8")),
                             [{"t": "Mise en réseau", "n": "mise_en_reseau", "e": [
                                 {"t": "Partager", "p": "exemple/reseau/partager_une_connexion.htm"}]}])
            self.assertEqual(len(json.loads((out / "donnees/articles.json").read_text("utf-8"))), 3)
            self.assertTrue((out / "contenu/exemple/images/carre.gif").exists())


if __name__ == "__main__":
    unittest.main()
