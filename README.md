# Centres d'aide de Windows XP et Windows Me

Archive consultable en ligne de l'aide de Windows XP Professionnel SP2 et de Windows Me, en français, à relier à Infothèque.

Projet non officiel, sans lien avec Microsoft. **Les textes et images d'aide restent la propriété de Microsoft**, qui n'a pas autorisé cette publication.

## Contenu

- `docs/xp/`, `docs/me/` : les deux sites. `contenu/` et `donnees/` sont générés, ne les modifiez pas à la main.
- `docs/commun/` : interface partagée. L'adresse d'Infothèque se règle dans `config.json` ; le lien de retour apparaît dès qu'elle est remplie.
- `convertir.py` : produit les sites à partir des fichiers d'origine.
- `depanneurs.py` : lecture des dépanneurs (`.dsc`, `.tsc`). `node tests/parcours.js` les parcourt tous.
- `exemple/` : petite aide fictive, utilisée par les tests.

## Mettre en ligne

GitHub Pages : *Settings > Pages > Deploy from a branch*, branche `main`, dossier `/docs`. Tout autre hébergement de fichiers statiques convient aussi. Pour un essai local :

```bash
python3 -m http.server --directory docs
```

## Lier un article depuis MediaWiki

Chaque article et chaque rubrique ont une adresse fixe :

- `xp/#/display/display_multi_monitors_overview.htm`
- `xp/#rubrique/hardware/monitors`

Dans `Special:Interwiki` (extension Interwiki), ajoutez le préfixe `aidexp` avec l'URL `https://ADRESSE/xp/#/$1`, et `aideme` avec `https://ADRESSE/me/#/$1`. Ensuite :

```
[[aidexp:display/display_multi_monitors_overview.htm|Utiliser plusieurs moniteurs]]
```

## Régénérer

Il faut Python 3.9 ou plus, 7-Zip, `esedbexport` (libesedb-utils) pour XP et `mdb-export` (mdbtools) pour Me. Placez les dossiers `Windows/Help` et `Windows/PCHealth` dans `sources/xp` et `sources/me`. Git ignore `sources/`.

```bash
python3 convertir.py sources/xp docs/xp
```

```bash
python3 convertir.py sources/me docs/me
```

```bash
python3 -m unittest discover tests
```

## Limites connues

- Les dépanneurs interactifs ne détectent pas le matériel : ils posent toutes leurs questions.
- L'ordre de leurs étapes est celui de Microsoft, sauf pour trois dépanneurs de Windows XP (DVD, périphériques d'entrée, démarrage et arrêt), livrés avec un ordre périmé. Il est recalculé à partir de leurs probabilités. Si on ignore une étape, la séquence en cours continue sans elle.
- Les liens qui lançaient un programme Windows sont désactivés.
- Les fichiers `.hlp` ne sont pas convertis ; certaines définitions de Windows Me manquent donc.
- Les visites guidées en Flash et `.hta` sont absentes.
