#!/usr/bin/env python3
"""Convertit les fichiers d'aide de Windows XP ou ME en site statique.

    python3 convertir.py sources/xp docs/xp
    python3 convertir.py sources/me docs/me

Accepte les dossiers Windows/Help et Windows/PCHealth d'une installation, ou en
vrac des .CAB, .CH_, .chm et dossiers déjà extraits (un dossier qui contient un
.hhc est traité comme un .chm). Nécessite 7z et, pour lire le sommaire officiel,
esedbexport (libesedb-utils, HCdata.edb de XP) ou mdb-export (mdbtools,
hcdata.mdb de ME).
"""
import argparse
import csv
import html
import json
import posixpath
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote_to_bytes

from depanneurs import Reseau

PAGES = {".htm", ".html"}
MEDIAS = {".gif", ".jpg", ".jpeg", ".png", ".bmp", ".ico", ".css"}
ARCHIVES = {b"MSCF": "cab", b"ITSF": "chm", b"SZDD": "szdd", b"KWAJ": "kwaj"}
CSP = "script-src 'none'; object-src 'none'; form-action 'none'"


# ---------- Noms et encodages ----------

def sans_accent(s):
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


def adresse(chemin):
    """Adresse stable : minuscules, sans accent ni espace (Windows ignore la casse)."""
    s = sans_accent(chemin.replace("\\", "/")).lower().replace(" ", "_")
    s = re.sub(r"[^a-z0-9._/-]", "-", s)
    return "/".join(p for p in s.split("/") if p not in ("", ".", ".."))


def decoder_url(s):
    brut = unquote_to_bytes(s)
    try:
        return brut.decode("utf-8")
    except UnicodeDecodeError:
        return brut.decode("cp1252", "replace")


def lire_texte(chemin):
    brut = chemin.read_bytes()
    if brut.startswith((b"\xff\xfe", b"\xfe\xff")):
        return brut.decode("utf-16", "replace")
    if brut.startswith(b"\xef\xbb\xbf"):
        return brut.decode("utf-8-sig", "replace")
    m = re.search(rb"charset\s*=\s*[\"']?([\w-]+)", brut[:4096], re.I)
    nom = m.group(1).decode().lower() if m else "cp1252"
    if nom in ("iso-8859-1", "us-ascii", "latin1"):
        nom = "cp1252"  # comme Internet Explorer
    try:
        return brut.decode(nom, "replace")
    except LookupError:
        return brut.decode("cp1252", "replace")


# ---------- Extraction ----------

def type_archive(chemin):
    with chemin.open("rb") as f:
        return ARCHIVES.get(f.read(4))


def extraire(archive, dest):
    if not shutil.which("7z"):
        sys.exit("7z est introuvable : installez 7-Zip (paquet p7zip-full).")
    dest.mkdir(parents=True)
    r = subprocess.run(["7z", "x", "-y", "-bd", f"-o{dest}", str(archive.resolve())],
                       stdin=subprocess.DEVNULL, capture_output=True, text=True)
    return r.returncode == 0


class Collecte:
    """Recense tous les fichiers utiles, sous leur adresse définitive."""

    def __init__(self, travail):
        self.travail, self.n = travail, 0
        self.fichiers = {}
        self.sommaires, self.index, self.taxonomies = [], [], []
        self.alertes, self.ignores = [], Counter()
        self.base, self.index_officiel, self.glossaires = None, None, []
        self.imbriques, self.depanneurs = [], {}
        self.reutilisables, self.textes_depanneurs = None, {}

    def tout(self, dossier):
        self.ajouter(dossier)
        # Un .chm rangé dans un autre peut être une vieille copie : il passe en dernier
        while self.imbriques:
            f = self.imbriques.pop(0)
            self.archive(f, "chm", "")

    def ajouter(self, dossier, prefixe="helpctr", vrac=True, dans_chm=False):
        for f in sorted(dossier.rglob("*")):
            if f.is_symlink() or not f.is_file():
                continue
            rel = f.relative_to(dossier)
            genre = type_archive(f)
            if genre == "chm" and dans_chm:
                self.imbriques.append(f)
                continue
            if genre:
                self.archive(f, genre, prefixe)
                continue
            nom = f.name.lower()
            parties = [p.lower() for p in rel.parts]
            if nom in ("hcdata.edb", "hcdata.mdb"):
                self.base = f
                continue
            if nom == "merged.hhk":
                self.index_officiel = ("helpctr/x", f)
                continue
            if nom == "reusable.xml":
                self.reutilisables = f
            if nom in ("tshoottext.xml", "tshoottext.js"):
                if nom.endswith(".xml") or prefixe not in self.textes_depanneurs:
                    self.textes_depanneurs[prefixe] = f
            if nom == "glossary.xml":
                self.glossaires.append((prefixe, f))
            espace, interne = prefixe, rel
            if prefixe == "helpctr":
                if "helpctr" in parties:
                    # Interface d'origine : scripts IE et ActiveX, refaite dans docs/commun/
                    self.ignores["interface HelpCtr"] += 1
                    continue
                i = parties.index("help") + 1 if "help" in parties else len(parties)
                if len(parties) > i + 1:   # Windows/Help/Tours, Windows/Help/KB…
                    espace, interne = adresse(parties[i]), Path(*rel.parts[i + 1:])
                # Dossier déjà extrait d'un .chm : reconnu à son .hhc
                for parent in list(f.parents)[:len(rel.parts) - 1][::-1]:
                    if any(x.suffix.lower() == ".hhc" for x in parent.iterdir()):
                        espace, interne = adresse(parent.name), f.relative_to(parent)
                        vrac = True
                        break
            if vrac or f.suffix.lower() == ".hht":
                self.fichier(f, espace, interne.as_posix())
            else:
                self.ignores["interface HelpCtr"] += 1

    def archive(self, f, genre, prefixe):
        self.n += 1
        dest = self.travail / str(self.n)
        if not extraire(f, dest):
            self.alertes.append(f"extraction incomplète ou impossible : {f.name}")
        # Dans les .CAB, les pages hors .chm sont celles de l'interface
        self.ajouter(dest, adresse(f.stem) if genre == "chm" else prefixe,
                     genre == "chm", genre == "chm")

    def fichier(self, f, espace, rel):
        ext = f.suffix.lower()
        ident = f"{espace}/{adresse(rel)}"
        if ext == ".dsc":   # réseau de décision d'un dépanneur interactif
            self.depanneurs[ident.removesuffix(".dsc")] = f
        if ext == ".hhc":
            self.sommaires.append((espace, ident, f))
        elif ext == ".hhk":
            self.index.append((ident, f))
        elif ext == ".hht":
            self.taxonomies.append(f)
        elif ext in PAGES | MEDIAS:
            if ident in self.fichiers and self.fichiers[ident].read_bytes() != f.read_bytes():
                self.alertes.append(f"deux versions différentes de {ident} : la première est gardée")
            self.fichiers.setdefault(ident, f)
        elif not f.name.startswith(("#", "$")):
            self.ignores[ext or "(sans extension)"] += 1


# ---------- Liens ----------

EXTERNE = re.compile(r"(https?|ftp|mailto):", re.I)
DANS_CHM = re.compile(r"([^/\\:@]+)\.chm::[/\\]*(.*)", re.I | re.S)


def resoudre(url, page):
    """Renvoie (adresse, ancre), ou None si le lien n'existe que dans Windows."""
    url = url.strip()
    if url.lower().endswith("tourstart.exe"):
        return "tours/htmltour/default.htm", ""
    # hcp://help/x/y.htm désigne y.htm dans x.chm, ou dans Windows/Help/x
    aide = r"hcp:/*help/|(file|app):%windir%[\\/]+help[\\/]+(?!.*::)"
    if re.match(aide, url, re.I):
        url, _, ancre = re.sub(aide, "", url, flags=re.I).partition("#")
        return adresse(decoder_url(url.partition("?")[0])), ancre
    if url.lower().startswith("hcp:"):
        m = re.search(r"[?&]topic=([^&]+)", url, re.I)
        if m:
            return resoudre(decoder_url(m.group(1)), page)
        url, _, ancre = url[4:].partition("#")
        return "helpctr/" + adresse(decoder_url(url.partition("?")[0])), ancre
    if re.match(r"(exec|help|chm)=", url, re.I):
        return None
    # Certaines pages d'origine oublient le « : » de ms-its:
    m = DANS_CHM.search(re.sub(r"^ms-its:?", "", decoder_url(url), flags=re.I))
    if m:
        chemin, _, ancre = m.group(2).partition("#")
        return f"{adresse(m.group(1))}/{adresse(chemin.partition('?')[0])}", ancre
    if re.match(r"[a-z][a-z0-9+.@-]+:", url, re.I):
        return None
    chemin, _, ancre = url.partition("#")
    chemin = decoder_url(chemin.partition("?")[0]).replace("\\", "/")
    if not chemin:
        return page, ancre
    espace, _, reste = page.partition("/")
    base = "" if chemin.startswith("/") else posixpath.dirname(reste)
    complet = posixpath.normpath(posixpath.join("/", base, chemin.lstrip("/")))
    return f"{espace}/{adresse(complet)}", ancre


def adresse_web(url):
    """app:http://… et app:iexplore.exe?arg=http://… ouvraient le navigateur."""
    m = re.match(r"(?:app:(?:iexplore\.exe\?arg=)?)?(https?://.+)", url.strip(), re.I)
    return m.group(1) if m else None


def adresse_rubrique(url):
    """hcp://services/subsite?node=…&select=… → nom stable d'une rubrique."""
    m = re.match(r"hcp:/*services/subsite\?(.*)", url.strip(), re.I)
    d = dict(x.split("=", 1) for x in m.group(1).split("&") if "=" in x) if m else {}
    nom = decoder_url(d.get("select") or d.get("node") or "")
    return adresse(re.sub(r"^TopLevelBucket_\d+/", "", nom))


def relatif(cible, page):
    return posixpath.relpath(cible, posixpath.dirname(page))


# ---------- Nettoyage des pages ----------

LIENS = {"href", "src", "background", "lowsrc"}
SUPPRIMER = {"script", "xml", "applet"}   # avec leur contenu
VIDES = {"area", "base", "br", "col", "frame", "hr", "img", "input", "link", "meta", "param",
         "embed", "bgsound", "basefont", "wbr"}


class Contexte:
    """Ce qu'une page doit savoir des autres : adresses, titres, identifiants, glossaire."""

    def __init__(self, connus, titres=None, hdids=None, glossaire=None):
        self.connus, self.titres = connus, titres or {}
        self.hdids, self.glossaire = hdids or {}, glossaire or {}
        self.rubriques = set()
        self.morts = Counter()

    def connexes(self, url):
        """CHM=a.chm;b.chm META=id1;id2 → pages portant ces identifiants."""
        m = re.match(r"\s*CHM=(.*?)\s+META=(.*)", url, re.I | re.S)
        if not m:
            return None
        chms = [adresse(re.sub(r"\.chm$", "", x.strip(), flags=re.I)) for x in m.group(1).split(";")]
        pages = []
        for ident in m.group(2).split(";"):
            candidats = self.hdids.get(ident.strip().lower(), [])
            choix = next((p for c in chms for p in candidats if p.startswith(c + "/")),
                         candidats[0] if candidats else None)
            if choix and choix not in pages:
                pages.append(choix)
        return pages

    def definition(self, url):
        m = re.match(r"\s*HELP=\S*\s+TOPIC=(\S+)", url, re.I)
        if not m:
            return None
        cle = m.group(1).lower()
        return self.glossaire.get(cle) or self.glossaire.get("gls_" + cle)


class Nettoyeur(HTMLParser):
    def __init__(self, page, ctx):
        super().__init__(convert_charrefs=False)
        self.page, self.ctx, self.connus, self.morts = page, ctx, ctx.connus, ctx.morts
        self.apres_lien = None
        self.sortie, self.texte, self.titre = [], [], ""
        self.saute, self.objet, self.dans = None, None, None

    def lien(self, url, compter=True):
        rubrique = adresse_rubrique(url)
        if rubrique in self.ctx.rubriques:
            return "../" * self.page.count("/") + "../index.html#rubrique/" + rubrique, "interne"
        if EXTERNE.match(url.strip()):
            return url.strip(), "externe"
        r = resoudre(url, self.page)
        if not r or r[0] not in self.connus:
            if compter:
                self.morts[url.strip()[:200]] += 1
            return None, "mort"
        ancre = "#" + r[1] if r[1] else ""
        return ("" if r[0] == self.page and ancre else relatif(r[0], self.page)) + ancre, "interne"

    def css(self, texte):
        def f(m):
            u, genre = self.lien(m.group(1).strip("\"' "))
            return f'url("{u}")' if genre == "interne" else "none"
        texte = re.sub(r"(behavior|-moz-binding)\s*:[^;}]*;?", "", texte, flags=re.I)
        return re.sub(r"url\(([^)]*)\)", f, texte, flags=re.I)

    def handle_starttag(self, tag, attrs):
        if self.saute:
            return
        if self.objet is not None:
            if tag == "param":
                d = dict(attrs)
                self.objet[(d.get("name") or "").lower()] = d.get("value") or ""
            return
        if tag in SUPPRIMER:
            self.saute = tag
            return
        if tag == "object":
            self.objet = {}
            return
        if tag in ("base", "meta", "embed", "bgsound") or ":" in tag:
            return
        if tag in ("title", "style"):
            self.dans = tag
        if tag in ("a", "area") and self.lien_special(tag, attrs):
            return
        if tag == "link":
            d = dict(attrs)
            url = d.get("href") or ""
            # coUA.css absent du .chm : la version commune est dans ntshared.chm
            if self.lien(url, False)[1] == "mort" and re.search(r"coua(print)?\.css$", url, re.I):
                partage = "ntshared/" if "ntshared/coua.css" in self.connus else "shared/"   # XP, ME
                commun = partage + posixpath.basename(url.replace("\\", "/").split(":")[-1]).lower()
                attrs = [(n, f"ms-its:{commun.replace('/', '.chm::/')}" if n == "href" else v)
                         for n, v in attrs]
        sortie, mort, externe = [], False, False
        for nom, val in attrs:
            val = val or ""
            if nom.startswith("on") or not re.fullmatch(r"[a-z][a-z0-9-]*", nom) \
                    or nom in ("target", "action", "datasrc", "datafld", "dynsrc", "srcset", "srcdoc"):
                continue
            if nom in LIENS:
                val, genre = self.lien(val)
                if genre == "mort" or (genre == "externe" and tag not in ("a", "area")):
                    mort = True
                    continue
                externe |= genre == "externe"
            elif nom == "style":
                val = self.css(val)
            sortie.append((nom, val))
        if mort and tag in ("link", "img", "iframe", "frame"):
            return
        if mort and tag in ("a", "area"):
            sortie = [a for a in sortie if a[0] not in ("class", "title")]
            sortie += [("class", "indisponible"),
                       ("title", "Cette fonction n'est disponible que dans Windows")]
        if externe:
            sortie += [("target", "_blank"), ("rel", "noopener")]
        self.sortie.append("<" + tag + "".join(f' {n}="{html.escape(v)}"' for n, v in sortie) + ">")

    def lien_special(self, tag, attrs):
        """Liens que Windows traitait par script : glossaire, rubriques connexes, blocs dépliables."""
        d = dict(attrs)
        url = d.get("href") or ""
        if (d.get("id") or "").lower() == "expand":
            # Le bloc qui suit est replié par docs/commun/app.js, et visible sans lui
            self.sortie.append('<a class="deplier" href="#">')
            return True
        texte = self.ctx.definition(url)
        if texte:
            self.sortie.append(f'<a class="glossaire" role="button" tabindex="0" title="{html.escape(texte)}">')
            return True
        pages = self.ctx.connexes(url)
        if not pages:
            return False
        if len(pages) == 1:
            self.sortie.append(f'<a href="{html.escape(relatif(pages[0], self.page))}">')
        else:
            self.sortie.append('<span class="connexes">')
            self.apres_lien = "</span><ul>" + "".join(
                f'<li><a href="{html.escape(relatif(p, self.page))}">'
                f'{html.escape(self.ctx.titres.get(p) or p)}</a></li>' for p in pages) + "</ul>"
        return True

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VIDES:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if self.saute:
            if tag == self.saute:
                self.saute = None
            return
        if self.objet is not None:
            if tag == "object":
                o, self.objet = self.objet, None
                self.rubriques_connexes(o)
            return
        if tag == self.dans:
            self.dans = None
        if tag == "a" and self.apres_lien:
            self.sortie.append(self.apres_lien)
            self.apres_lien = None
        elif tag not in VIDES and ":" not in tag:
            self.sortie.append(f"</{tag}>")

    def rubriques_connexes(self, params):
        """Bouton « Rubriques connexes » (contrôle HHCtrl) → liste de liens."""
        liens = []
        for nom, val in params.items():
            if re.fullmatch(r"item\d+", nom) and ";" in val:
                titre, _, url = val.partition(";")
                cible, genre = self.lien(url)
                if titre and genre == "interne":
                    liens.append(f'<li><a href="{html.escape(cible)}">{html.escape(titre)}</a></li>')
        if liens:
            self.sortie.append('<div class="connexes"><b>Rubriques connexes</b><ul>'
                               + "".join(liens) + "</ul></div>")

    def donnee(self, brut, texte):
        if self.saute or self.objet is not None:
            return
        if self.dans == "style":
            brut = self.css(brut)
        elif self.dans == "title":
            self.titre += texte
        else:
            self.texte.append(texte)
        self.sortie.append(brut)

    def handle_data(self, d):
        self.donnee(d if self.dans == "style" else d.replace("<", "&lt;"), d)

    def handle_entityref(self, n):
        self.donnee(f"&{n};", html.unescape(f"&{n};"))

    def handle_charref(self, n):
        # Passe par unescape : corrige les &#146; hérités de Windows-1252
        c = html.unescape(f"&#{n};")
        self.donnee(html.escape(c), c)

    def handle_decl(self, d):
        if d.lower().startswith("doctype"):
            self.sortie.append(f"<!{d}>")


def convertir_page(page, source, ctx):
    n = Nettoyeur(page, ctx)
    n.feed(source)
    n.close()
    corps = "".join(n.sortie) + (n.apres_lien or "")
    style = "../" * page.count("/") + "../../commun/article.css"
    tete = (f'<meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="{CSP}">'
            f'<link rel="stylesheet" href="{style}">')
    m = re.search(r"<head[^>]*>", corps, re.I) or re.search(r"<html[^>]*>", corps, re.I) \
        or re.match(r"<!doctype[^>]*>", corps, re.I)
    i = m.end() if m else 0
    return corps[:i] + tete + corps[i:], " ".join(n.titre.split()), " ".join("".join(n.texte).split())


def lire_glossaire(chemin):
    """glossary.xml → [(identifiant, terme, définition)]."""
    racine = ET.fromstring(re.sub(r"<!DOCTYPE[^\[>]*(\[.*?\]\s*)?>|<\?xml[^>]*>", "", lire_texte(chemin), flags=re.S))
    entrees = []
    for e in racine.iter("entry"):
        terme = " ".join("".join(t.itertext()) for t in e.findall("term")[:1]).strip()
        paras = [" ".join("".join(p.itertext()).split())
                 for d in e.findall("scopeDef/def")[:1] for p in d.iter("para")]
        texte = "\n".join(p for p in paras if p)
        if terme and texte:
            entrees.append((e.get("entryID", ""), terme, texte))
    return entrees


REUTILISABLE = re.compile(
    r"""(<(span|div)\b(?=[^>]*\bclass\s*=\s*["']?(?:reuse2?|smart)\b)[^>]*\bid\s*=\s*["']?([\w-]+)[^>]*>)[^<]*(</\2>)""", re.I)


def inserer_textes(source, textes):
    """Phrases communes que Windows insérait par script (class reuse, reuse2 et smart).

    Les textes « smart » dépendent du menu Démarrer : on prend celui de XP par défaut.
    """
    def f(m):
        cle = m.group(3).lower()
        for suffixe in ("", "_smsimple_cpsimple", "_smsimple"):
            if cle + suffixe in textes:
                return m.group(1) + textes[cle + suffixe] + m.group(4)
        return m.group(1) + m.group(4)
    for _ in range(3):   # un texte inséré peut en contenir d'autres
        nouveau = REUTILISABLE.sub(f, source)
        if nouveau == source:
            break
        source = nouveau
    return source


def lire_textes_depanneur(chemin):
    """TshootText : tshoot1, tshoot2… en XML (XP) ou en affectations JavaScript (ME)."""
    if chemin.suffix.lower() == ".xml":
        racine = ET.fromstring(chemin.read_bytes())
        return {e.tag.lower(): "".join(e.itertext()) for e in racine}
    brut = chemin.read_bytes()
    try:
        source = brut.decode("utf-8-sig")
    except UnicodeDecodeError:
        source = brut.decode("cp1252", "replace")
    chaine = r"(?:\"(?:[^\"\\]|\\.)*\"|'(?:[^'\\]|\\.)*')"
    return {m.group(1).lower(): "".join(re.sub(r"\\(.)", r"\1", x[1:-1]) for x in re.findall(chaine, m.group(2)))
            for m in re.finditer(rf"var\s+(tshoot\d+)\s*=\s*({chaine}(?:\s*\+\s*{chaine})*)", source)}


def page_glossaire(entrees):
    corps = "".join(f'<dt><a name="{html.escape(i)}">{html.escape(t)}</a></dt><dd>'
                    + "".join(f"<p>{html.escape(p)}</p>" for p in d.split("\n")) + "</dd>"
                    for i, t, d in sorted(entrees, key=lambda x: sans_accent(x[1]).lower()))
    return ('<html><head><title>Glossaire Windows</title><link rel="stylesheet" '
            f'href="ms-its:ntshared.chm::/coUA.css"></head><body><h1>Glossaire</h1><dl>{corps}</dl></body></html>')


# ---------- Sommaire et index ----------

class PlanDeSite(HTMLParser):
    """Lit les .hhc et .hhk : des listes imbriquées d'objets « text/sitemap »."""

    def __init__(self):
        super().__init__()
        self.racine = []
        self.pile, self.params = [self.racine], None

    def handle_starttag(self, tag, attrs):
        d = dict(attrs)
        if tag == "ul":
            parent = self.pile[-1]
            self.pile.append(parent[-1]["enfants"] if parent else parent)
        elif tag == "object" and (d.get("type") or "").lower() == "text/sitemap":
            self.params = []
        elif tag == "param" and self.params is not None:
            self.params.append(((d.get("name") or "").lower(), d.get("value") or ""))

    def handle_endtag(self, tag):
        if tag == "ul" and len(self.pile) > 1:
            self.pile.pop()
        elif tag == "object" and self.params is not None:
            noms = [v for k, v in self.params if k == "name"]
            locaux = [v for k, v in self.params if k == "local"]
            if noms:
                self.pile[-1].append({"noms": noms, "locaux": locaux, "enfants": []})
            self.params = None


def lire_plan(chemin):
    p = PlanDeSite()
    p.feed(lire_texte(chemin))
    return p.racine


def cible(url, base, connus):
    r = resoudre(url, base)
    return r[0] + ("#" + r[1] if r[1] else "") if r and r[0] in connus else None


def feuille(titre, url, connus, genre):
    """Article du sommaire : p page, u adresse web, ou ni l'un ni l'autre si propre à Windows."""
    n = noeud(titre, cible(url, "helpctr/x", connus))
    if "p" not in n and adresse_web(url):
        n["u"] = adresse_web(url)
    n["k"] = int(genre or 0)
    return n


def noeud(titre, page=None, enfants=()):
    n = {"t": titre}
    if page:
        n["p"] = page
    if enfants:
        n["e"] = list(enfants)
    return n


def sommaire_hhc(plan, base, connus):
    out = []
    for x in plan:
        page = next((c for u in x["locaux"] if (c := cible(u, base, connus))), None)
        enfants = sommaire_hhc(x["enfants"], base, connus)
        if page or enfants:
            out.append(noeud(x["noms"][0], page, enfants))
    return out


def sommaire_hht(fichiers, connus, alertes):
    """Taxonomie du Centre d'aide : entrées rangées par CATEGORY/ENTRY."""
    entrees = defaultdict(list)
    for f in fichiers:
        try:
            racine = ET.fromstring(f.read_bytes())
        except (ET.ParseError, ValueError, LookupError) as e:
            alertes.append(f"taxonomie illisible : {f.name} ({e})")
            continue
        for e in racine.iter():
            if e.tag.upper().endswith("TAXONOMY_ENTRY"):
                a = {k.upper(): v for k, v in e.attrib.items()}
                if a.get("ACTION", "ADD").upper() == "ADD" and a.get("TITLE"):
                    entrees[a.get("CATEGORY", "").strip("/").lower()].append(a)

    def branche(cat, vus):
        out = []
        for a in entrees.get(cat, []):
            page = cible(a["URI"], "helpctr/x", connus) if a.get("URI") else None
            enfants = []
            if a.get("ENTRY"):
                sous = f"{cat}/{a['ENTRY'].lower()}".strip("/")
                if sous not in vus:
                    enfants = branche(sous, vus | {sous})
            if page or enfants:
                out.append(noeud(a["TITLE"], page, enfants))
        return out
    return branche("", {""})


def lire_table(dossier, nom):
    chemin = next(dossier.glob(nom + ".*"))
    # esedbexport écrit \\ et \t en toutes lettres
    decode = {"\\\\": "\\", "\\t": " ", "\\n": " ", "\\r": ""}
    with chemin.open(encoding="utf-8", newline="") as f:
        return [{k: re.sub(r"\\[\\tnr]", lambda m: decode[m.group()], v or "").strip() for k, v in x.items()}
                for x in csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE)]


def sommaire_edb(base, travail, connus, alertes):
    """Sommaire officiel. Chaque nœud : t titre, p page, e enfants, n nom stable
    (nœuds), k genre (articles : 7 dépannage, 8 tâche, 9 vue d'ensemble), g groupe d'accueil."""
    if not shutil.which("esedbexport"):
        alertes.append("esedbexport absent : le sommaire officiel (HCdata.edb) n'a pas été lu")
        return []
    r = subprocess.run(["esedbexport", "-t", str(travail / "edb"), str(base.resolve())],
                       capture_output=True, text=True)
    if r.returncode:
        alertes.append("HCdata.edb illisible : " + r.stderr.strip()[:200])
        return []
    enfants, articles = defaultdict(list), defaultdict(list)
    for cle, table, dest in (("ID_parent", "Taxonomy", enfants), ("ID_node", "Topics", articles)):
        for x in lire_table(travail / "edb.export", table):
            if x["Visible"] == "true":
                dest[x[cle]].append(x)
        for liste in dest.values():
            liste.sort(key=lambda x: int(x["Pos"] or 0))

    def branche(ident, chemin):
        out, noms = [], Counter()
        for x in enfants[ident]:
            nom = adresse(x["Entry"]) or x["ID_node"]
            noms[nom] += 1
            nom = f"{chemin}/{nom}{noms[nom] if noms[nom] > 1 else ''}".strip("/")
            n = noeud(x["Title"], cible(x["DescriptionURI"], "helpctr/x", connus) if x["DescriptionURI"] else None,
                      branche(x["ID_node"], nom))
            for a in articles[x["ID_node"]]:
                n.setdefault("e", []).append(feuille(a["Title"], a["URI"], connus, a["Type"]))
            if "p" in n or "e" in n:
                n["n"] = nom
                out.append(n)
        return out

    plan = []
    for i, groupe in enumerate((x for x in enfants["1"] if x["Entry"].startswith("TopLevelBucket")), 1):
        plan += [dict(n, g=i) for n in branche(groupe["ID_node"], "")]
    return plan


def sommaire_mdb(base, travail, connus, alertes):
    """Sommaire de Windows ME : une table Topics rangée par Category/Entry."""
    if not shutil.which("mdb-export"):
        alertes.append("mdb-export absent : le sommaire officiel (hcdata.mdb) n'a pas été lu")
        return []
    r = subprocess.run(["mdb-export", str(base.resolve()), "Topics"], capture_output=True, text=True)
    if r.returncode:
        alertes.append("hcdata.mdb illisible : " + r.stderr.strip()[:200])
        return []
    entrees = defaultdict(list)
    for x in csv.DictReader(r.stdout.splitlines()):
        entrees[x["Category"].strip("/").lower()].append(x)

    def branche(cat, chemin):
        out = []
        for x in entrees.pop(cat, []):   # pop : une catégorie ne sert qu'une fois
            page = cible(x["URI"], "helpctr/x", connus) if x["URI"] else None
            if x["Entry"]:
                nom = f"{chemin}/{adresse(x['Entry'])}".strip("/")
                n = noeud(x["Title"], page, branche(f"{cat}/{x['Entry'].lower()}".strip("/"), nom))
                if "e" in n:
                    n["n"] = nom
                    out.append(n)
            elif x["Title"] and x["URI"]:   # sans URI : simple fil d'Ariane
                out.append(feuille(x["Title"], x["URI"], connus, x["Type"]))
        return out
    return branche("", "")


def nommer(plan, chemin=""):
    """Donne un nom stable aux nœuds des sommaires .hhc et .hht."""
    vus = Counter()
    for n in plan:
        if "e" in n and "n" not in n:
            nom = adresse(n["t"].replace("/", "-")) or "rubrique"
            vus[nom] += 1
            n["n"] = f"{chemin}/{nom}{vus[nom] if vus[nom] > 1 else ''}".strip("/")
            nommer(n["e"], n["n"])


def noms(plan):
    for n in plan:
        if "n" in n:
            yield n["n"]
            yield from noms(n.get("e", []))


def index_hhk(fichiers, connus):
    mots = defaultdict(list)

    def visiter(plan, base, prefixe):
        for x in plan:
            nom = prefixe + x["noms"][0]
            for u in x["locaux"]:
                c = cible(u, base, connus)
                if c and c not in mots[nom]:
                    mots[nom].append(c)
            visiter(x["enfants"], base, nom + ", ")
    for base, f in fichiers:
        visiter(lire_plan(f), base, "")
    return sorted(([m, p] for m, p in mots.items() if p), key=lambda x: sans_accent(x[0]).lower())


# ---------- Programme principal ----------


def page_technique(ident, depanneurs):
    """Pages de service des dépanneurs : pilotage de l'ActiveX et détection du matériel."""
    return any(ident.startswith(d.split("/")[0] + "/") for d in depanneurs) and \
        bool(re.search(r"/tsctl\w*\.htm$|_sniff\.htm$", ident))


class Depanneur:
    def __init__(self, reseau, tsc, textes):
        self.reseau, self.tsc, self.textes = reseau, tsc, textes

    def exporter(self, page, ctx):
        def nettoyer(source):
            n = Nettoyeur(page, ctx)
            n.feed(inserer_textes(source, self.textes))
            n.close()
            return "".join(n.sortie) + (n.apres_lien or "")
        return self.reseau.exporter(self.tsc, nettoyer)


def charger_depanneurs(c, sources):
    """Lit les .dsc et remplace leurs pages, faites de cadres vides, par un point d'entrée."""
    out = {}
    textes = {espace: lire_textes_depanneur(f) for espace, f in c.textes_depanneurs.items()}
    for ident, f in sorted(c.depanneurs.items()):
        tsc = next((x for x in f.parent.iterdir() if x.name.lower() == f.stem.lower() + ".tsc"), None)
        out[ident] = Depanneur(Reseau(f.read_bytes().decode("cp1252", "replace")),
                               tsc.read_text("cp1252") if tsc else "", textes.get(ident.split("/")[0], {}))
    problemes = {}   # nom d'un problème → (dépanneur, nœud), pour les raccourcis vers un problème précis
    for ident, d in out.items():
        for i, nom in enumerate(d.reseau.noms):
            if d.reseau.genre[i] == "problem":
                problemes.setdefault((ident.split("/")[0], nom.lower()), []).append((ident, i))
    for page in list(sources):
        espace, base = page.split("/")[0], re.sub(r"(_result)?\.html?$", "", page)
        if base in out:
            sources[page] = page_depanneur(base, out[base].reseau)
            continue
        if not page.endswith("_result.htm") or not any(d.startswith(espace + "/") for d in out):
            continue
        paires = dict((a.lower(), b) for a, b in re.findall(r'SetPair\("(\w+)"\s*,\s*"(\w+)"', sources[page]))
        choix = problemes.get((espace, paires.get("tshootproblem", "").lower()), [])
        choix = [x for x in choix if x[0] == f"{espace}/{paires.get('topic', '').lower()}"] or choix
        if choix:
            for p in (page, base + ".htm"):
                if p in sources:
                    sources[p] = page_depanneur(choix[0][0], out[choix[0][0]].reseau, choix[0][1])
    return out


def page_depanneur(ident, reseau, probleme=None):
    d = reseau.exporter(None, lambda x: x)
    titre = d["titre"] or "Utilitaire de résolution des problèmes"
    choix = [t for i, t, cache in d["problemes"] if i == probleme or probleme is None and not cache]
    if probleme is not None:
        titre += " : " + choix[0]
    attr = "" if probleme is None else f' data-probleme="{probleme}"'
    return (f'<html><head><title>{titre}</title><link rel="stylesheet" href="tshoot.css"></head>'
            f'<body data-depanneur="{ident}"{attr}><h1>{d["titre"]}</h1><h4>{d["question"]}</h4><ul>'
            + "".join(f"<li>{t}</li>" for t in choix) + "</ul></body></html>")


def mots(texte):
    # Même découpage que dans docs/commun/app.js
    texte = sans_accent(texte.replace("œ", "oe").replace("Œ", "oe").replace("æ", "ae")).lower()
    return {m for m in re.findall(r"[a-z0-9]+", texte) if len(m) > 1}


def ecrire_json(chemin, objet):
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_text(json.dumps(objet, ensure_ascii=False, separators=(",", ":")), "utf-8")


def convertir(source, sortie):
    alertes = []
    with tempfile.TemporaryDirectory() as tmp:
        c = Collecte(Path(tmp))
        c.tout(source)
        alertes = c.alertes
        connus = {i for i in c.fichiers if not page_technique(i, c.depanneurs)}
        pages = sorted(i for i in connus if Path(i).suffix in PAGES)
        if not pages:
            sys.exit("Aucune page trouvée : rien n'a été modifié.\n" + "\n".join(alertes))

        # Premier passage : titres, identifiants et glossaire, dont dépendent les liens
        sources = {i: lire_texte(c.fichiers[i]) for i in pages}
        if c.reutilisables:
            communs = {i.lower(): t for i, _, t in lire_glossaire(c.reutilisables)}
            sources = {i: inserer_textes(t, communs) for i, t in sources.items()}
        depanneurs = charger_depanneurs(c, sources)
        glossaire = {}
        # Le glossaire commun (ntshared) l'emporte sur ceux propres à un .chm
        for espace, f in sorted(c.glossaires, key=lambda x: x[0] != "ntshared"):
            try:
                for i, terme, texte in lire_glossaire(f):
                    glossaire.setdefault(i.lower(), (i, terme, texte))
            except ET.ParseError as e:
                alertes.append(f"glossaire illisible : {espace} ({e})")
        if glossaire:
            connus.add("glossary/glossary_pro.htm")
            sources["glossary/glossary_pro.htm"] = page_glossaire(glossaire.values())
            pages = sorted(sources)
        titres, hdids = {}, defaultdict(list)
        for i in pages:
            m = re.search(r"<title[^>]*>(.*?)</title>", sources[i], re.I | re.S)
            titres[i] = " ".join(html.unescape(re.sub(r"<[^>]+>", "", m.group(1))).split()) if m else ""
            for m in re.finditer(r"""<meta\s+name=["']?MS-HAID["']?\s+content=["']?([^"'>\s]+)""", sources[i], re.I):
                hdids[m.group(1).lower()].append(i)
        ctx = Contexte(connus, titres, hdids, {i: x[2] for i, x in glossaire.items()})

        plan = []
        if c.base:
            lire = sommaire_mdb if c.base.suffix.lower() == ".mdb" else sommaire_edb
            plan = lire(c.base, Path(tmp), connus, alertes)
        plan = plan or sommaire_hht(c.taxonomies, connus, alertes)
        if not plan:
            for espace, base, f in c.sommaires:
                e = sommaire_hhc(lire_plan(f), base, connus)
                # Un .chm à racine unique devient directement une rubrique
                plan += e if len(e) == 1 else [noeud(espace, None, e)] if e else []
        nommer(plan)
        ctx.rubriques = set(noms(plan))

        contenu, donnees = sortie / "contenu", sortie / "donnees"
        for d in (contenu, donnees):
            shutil.rmtree(d, ignore_errors=True)

        sans_texte = 0
        morts, articles, inverse = ctx.morts, [], defaultdict(list)
        for ident in sorted(connus | set(sources)):
            dest = contenu / ident
            dest.parent.mkdir(parents=True, exist_ok=True)
            ext = Path(ident).suffix
            if ext in PAGES:
                doc, titre, texte = convertir_page(ident, sources[ident], ctx)
                if not texte:   # cadres, image seule ou page entièrement scriptée
                    sans_texte += 1
                    articles.append([ident, titre or Path(ident).stem])
                    dest.write_text(doc, "utf-8")
                    continue
                dest.write_text(doc, "utf-8")
                # La page « _result » d'un dépanneur double sa page principale
                if not (ident.endswith("_result.htm") and ident[:-11] + ".htm" in connus):
                    for m in mots(titre + " " + texte):
                        inverse[m].append(len(articles))
                if not titre:   # à défaut : le premier intertitre, ou le début du texte
                    m = re.search(r"<h[1-3][^>]*>(.*?)</h[1-3]>", doc, re.I | re.S)
                    titre = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", m.group(1))).split()) if m else ""
                    titre = titre or (texte if len(texte) <= 80 else texte[:80].rsplit(" ", 1)[0] + "…")
                articles.append([ident, titre])
            elif ext == ".css":
                n = Nettoyeur(ident, ctx)
                dest.write_text(n.css(lire_texte(c.fichiers[ident])), "utf-8")
            else:
                shutil.copyfile(c.fichiers[ident], dest)

        recalcules = []
        for ident, d in depanneurs.items():
            donnee = d.exporter(ident + ".htm", ctx)
            recalcules += [ident] if donnee.pop("recalcule") else []
            ecrire_json(donnees / "depanneurs" / f"{ident}.json", donnee)
        index = index_hhk([c.index_officiel] if c.index_officiel else c.index, connus)

    ecrire_json(donnees / "sommaire.json", plan)
    ecrire_json(donnees / "index.json", index)
    ecrire_json(donnees / "articles.json", articles)
    tranches = defaultdict(dict)
    for m, ids in sorted(inverse.items()):
        tranches[m[:2]][m] = ids
    for t, contenu_t in tranches.items():
        ecrire_json(donnees / "recherche" / f"{t}.json", contenu_t)

    print(f"{len(articles) - sans_texte} articles, {len(plan)} rubriques, {len(index)} entrées d'index")
    print(f"{sans_texte} pages sans texte (cadres ou scripts)")
    print(f"{sum(morts.values())} liens désactivés ({len(morts)} différents), les plus fréquents :")
    for u, n in morts.most_common(15):
        print(f"  {n:5} × {u}")
    print(f"{len(depanneurs)} dépanneurs", f"(ordre recalculé : {', '.join(recalcules)})" if recalcules else "")
    if c.ignores:
        print("Fichiers ignorés :", ", ".join(f"{n} {e}" for e, n in c.ignores.most_common(15)))
    for a in alertes:
        print("ATTENTION :", a)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="Convertit l'aide de Windows XP ou ME en site statique.")
    p.add_argument("source", type=Path, help="dossier des fichiers d'origine")
    p.add_argument("sortie", type=Path, help="dossier du site, par exemple docs/xp")
    a = p.parse_args()
    if not a.source.is_dir():
        p.error(f"dossier introuvable : {a.source}")
    convertir(a.source, a.sortie)
