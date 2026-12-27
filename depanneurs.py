"""Dépanneurs interactifs de Windows (.dsc et .tsc).

Un .dsc décrit un réseau bayésien : problèmes, étapes, questions et probabilités.
Le .tsc qui l'accompagne contient l'ordre des étapes calculé par Microsoft pour
chaque suite de réponses. Il fait foi ; s'il est périmé (il désigne des nœuds
qui n'existent pas ou sans rapport avec le problème), l'ordre est recalculé.
"""
import re
from collections import Counter

CHAINE = r'"((?:[^"\\]|\\.)*)"'
NOEUD = re.compile(r"^node\s+(\w+)\s*\{(.*?)^\}", re.M | re.S)


def _texte(s):
    return re.sub(r"\\(.)", lambda m: {"n": "\n", "r": "", "t": " "}.get(m.group(1), m.group(1)), s, flags=re.S)


def _propriete(bloc, nom):
    """Valeur d'une propriété : liste de chaînes, vide si elle est absente."""
    m = re.search(rf"^\s*{nom}\s*:\s*((?:\[\s*)?{CHAINE}(?:\s*,\s*{CHAINE})*)", bloc, re.M)
    return [_texte(x) for x in re.findall(CHAINE, m.group(1))] if m else []


def _nombres(s):
    return [float(x) for x in s.split(",")]


class Reseau:
    def __init__(self, source):
        blocs = [(m.group(1), m.group(2)) for m in NOEUD.finditer(source)]
        self.noms = [n for n, _ in blocs]
        rang = {n: i for i, n in enumerate(self.noms)}
        self.entete = source[:source.index("\nnode ")]
        self.blocs = [b for _, b in blocs]
        self.genre, self.cout = [], []
        for b in self.blocs:
            m = re.search(r"MS_label\s*[:=]\s*(\w+)", b)
            self.genre.append(m.group(1) if m else "")
            self.cout.append(sum(float(x) for x in re.findall(r"MS_cost_(?:fix|observe)\s*[:=]\s*([\d.]+)", b)))
        self.lois = {}
        for m in re.finditer(r"^probability\((\w+)\s*(?:\|\s*([^)]*))?\)\s*\{(.*?)^\}", source, re.M | re.S):
            table, defaut = {}, None
            for ligne in (x.strip() for x in m.group(3).split(";")):
                cas = re.match(r"\(([\d, ]*)\)\s*:\s*(.*)", ligne, re.S)
                if cas:
                    table[tuple(int(x) for x in cas.group(1).split(","))] = _nombres(cas.group(2))
                elif ligne.startswith("default"):
                    defaut = _nombres(ligne.split(":", 1)[1])
                elif ligne and not ligne.startswith("function"):
                    table[()] = _nombres(ligne)
            parents = [rang[x.strip()] for x in (m.group(2) or "").split(",") if x.strip()]
            self.lois[rang[m.group(1)]] = (parents, "function: max" in m.group(3), table, defaut)

    def etats(self, i):
        return int(re.search(r"discrete\s*\[\s*(\d+)", self.blocs[i]).group(1))

    def etape(self, i):
        return self.genre[i].startswith("fix") or self.genre[i] == "unfixable"

    def ancetres(self, departs):
        vus, pile = set(), list(departs)
        while pile:
            x = pile.pop()
            if x not in vus:
                vus.add(x)
                pile += self.lois[x][0]
        return vus

    # ---------- Calcul de secours ----------

    def _loi(self, x, monde):
        parents, maximum, table, defaut = self.lois[x]
        valeurs = tuple(monde[p] for p in parents)
        if not maximum or not parents:
            return table.get(valeurs, defaut)
        # « function: max » : chaque cause agit seule, on combine les répartitions cumulées
        def cumul(p):
            return [sum(p[:i + 1]) for i in range(len(p))]
        fuite = cumul(table[(0,) * len(parents)])
        f = list(fuite)
        for i, v in enumerate(valeurs):
            if v:
                seule = table.get(tuple(v if j == i else 0 for j in range(len(parents))))
                if seule is None:
                    return defaut
                f = [a * (b / z if z > 1e-12 else 0) for a, b, z in zip(f, cumul(seule), fuite)]
        return [f[0]] + [f[i] - f[i - 1] for i in range(1, len(f))]

    def _mondes(self, noeuds, constats, limite=60000):
        """Combinaisons d'états compatibles, avec leur poids ; les plus improbables sont élaguées."""
        ordre = []

        def placer(x):
            if x not in ordre:
                for p in self.lois[x][0]:
                    placer(p)
                ordre.append(x)
        for x in sorted(noeuds):
            placer(x)
        mondes = [({}, 1.0)]
        for x in ordre:
            suite = []
            for m, p in mondes:
                for etat, q in enumerate(self._loi(x, m)):
                    if q > 0 and constats.get(x, etat) == etat:
                        suite.append(({**m, x: etat}, p * q))
            mondes = sorted(suite, key=lambda e: -e[1])[:limite]
        return mondes

    def calculer(self, probleme):
        """{suite de réponses: étapes}, les plus rentables d'abord (probabilité / coût)."""
        causes = self.ancetres([probleme])
        infos = [i for i, g in enumerate(self.genre) if g == "informational" and self.ancetres([i]) & causes]
        noeuds = self.ancetres([probleme, *infos])
        mondes = self._mondes(noeuds, {probleme: 1})
        cache, pile = {}, [({}, mondes)]
        while pile:
            faits, mondes = pile.pop()
            total = sum(p for _, p in mondes)
            if not total:
                continue
            gain = {}
            for x in causes:
                if self.etape(x) and x not in faits:
                    p = sum(q for m, q in mondes if m[x]) / total
                    if p > 1e-4:
                        gain[x] = p / (self.cout[x] + 1e-6)
            etapes = sorted(gain, key=lambda x: (-gain[x], x))
            # Les questions passent d'abord, comme dans les séquences d'origine
            suite = ([x for x in infos if x not in faits] if etapes else []) + etapes
            cache[self.cle({probleme: 1, **faits})] = suite
            if suite:
                x = suite[0]
                for etat in range(1 if self.etape(x) else self.etats(x)):
                    pile.append(({**faits, x: etat}, [e for e in mondes if e[0][x] == etat]))
        return cache

    @staticmethod
    def cle(faits):
        return ",".join(f"{i}:{e}" for i, e in sorted(faits.items()))

    def sequences(self, tsc):
        """Séquences de Microsoft si elles correspondent au réseau, sinon recalculées."""
        cache, bons = {}, 0
        for depuis, vers in re.findall(r"MAPFROM\s+(\S+)\s+MAPTO[ \t]*(\S*)", tsc):
            faits = {int(a): int(b) for a, b in (x.split(":") for x in depuis.split(","))}
            suite = [int(x) for x in vers.split(",") if x]
            cache[self.cle(faits)] = suite
            if max([*faits, *suite]) < len(self.noms):
                portee = self.ancetres(faits)
                bons += (any(self.genre[i] == "problem" for i in faits)
                         and all(self.genre[x] in ("informational", "unfixable")
                                 or self.genre[x].startswith("fix") and x in portee for x in suite))
        if cache and bons == len(cache):
            return cache, False
        cache = {}
        for i, g in enumerate(self.genre):
            if g == "problem":
                cache.update(self.calculer(i))
        return cache, True

    # ---------- Textes ----------

    def exporter(self, tsc, nettoyer):
        """Données lues par docs/commun/app.js. nettoyer : HTML d'origine → HTML sûr."""
        def reseau(nom):
            return _propriete(self.entete, nom)

        def page(nom):
            return [nettoyer(" ".join(reseau(f"HX{nom}Hd"))), nettoyer("\n".join(reseau(f"HX{nom}Txt")))]
        cache, recalcule = self.sequences(tsc) if tsc is not None else ({}, False)   # None : textes seuls
        utiles = Counter(x for s in cache.values() for x in s)
        problemes, noeuds, question, intro = [], {}, "", ""
        for i, b in enumerate(self.blocs):
            if self.genre[i] == "problem":
                question = question or " ".join(_propriete(b, "HProbHd"))
                texte = " ".join(_propriete(b, "HProbTxt")).strip() or " ".join(_propriete(b, "name"))
                cache_ = "hide" in " ".join(_propriete(b, "HProbSpecial")).lower()
                problemes.append([i, nettoyer(texte), int(cache_)])
            elif i in utiles:
                n = self.etats(i)
                noms = [x for x in _propriete(b, "MulStLongName") if x.strip()]
                if len(noms) != n:
                    ab, norm = (" ".join(_propriete(b, k)) for k in ("HStAbTxt", "HStNormTxt"))
                    if self.etape(i):
                        noms = [ab.strip() or "Non, j'ai toujours un problème.",
                                norm.strip() or "Oui, cette action a résolu le problème."]
                    else:
                        noms = [norm, ab] if n == 2 else re.findall(CHAINE, re.search(r"=\s*\{(.*?)\}", b, re.S).group(1))
                noeuds[i] = {"h": nettoyer(" ".join(_propriete(b, "HNodeHd"))),
                             "t": nettoyer("\n".join(_propriete(b, "HNodeTxt"))),
                             "r": [nettoyer(x) for x in noms],
                             "u": nettoyer(" ".join(_propriete(b, "HStUknTxt"))),
                             "f": int(self.etape(i))}
        for source in [self.entete, *self.blocs]:
            question = question or " ".join(_propriete(source, "HProbHd"))
            intro = intro or "\n".join(_propriete(source, "HProbPageText"))
        return {"titre": " ".join(reseau("HXTITLETxt")), "question": nettoyer(question), "intro": nettoyer(intro),
                "problemes": problemes, "noeuds": noeuds, "suites": cache, "recalcule": recalcule,
                "bye": page("BYE"), "echec": page("FAIL"), "service": page("SER"),
                "reprendre": nettoyer(" ".join(reseau("HXSERAb"))),
                "boutons": [" ".join(reseau(f"HTK{x}Btn")) for x in ("Back", "Next", "Start")]}
