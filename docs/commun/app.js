'use strict';
const $ = id => document.getElementById(id);
const json = url => fetch(url).then(r => { if (!r.ok) throw new Error(url); return r.json(); });
const TITRE = document.title;
const VERSION = document.documentElement.dataset.version;
const GLOSSAIRE = 'glossary/glossary_pro.htm';
// Intitulés d'origine, selon le genre de chaque article du sommaire
const GENRES = {
  xp: [[8, 'Choisissez une tâche'], [9, "Vues d'ensemble, articles et didacticiels"], [7, "Résolution d'un problème"]],
  me: [[1, 'Aide et informations'], [2, 'Questions les plus fréquentes'], [3, 'Dépannage'], [4, 'Articles techniques'], [5, 'Didacticiels']],
}[VERSION];
let sommaire, articles, titres, index, courant = null, rubrique = null, numero = 0;

function el(nom, props, ...enfants) {
  const e = Object.assign(document.createElement(nom), props);
  e.append(...enfants);
  return e;
}
const lien = (page, titre) => el('a', { href: '#/' + page }, titre);
const liste = elements => el('ul', {}, ...elements.map(x => el('li', {}, x)));
const volet = (titre, ...contenu) =>
  { $('volet').replaceChildren(el('h2', {}, titre), ...contenu); $('volet').dataset.liste = ''; };

/* ---------- Favoris (dans le navigateur du visiteur) ---------- */
function favoris() {
  try { return JSON.parse(localStorage.getItem(`aide-${VERSION}-favoris`)) || []; } catch { return []; }
}
function basculerFavori() {
  const f = favoris(), reste = f.filter(p => p !== courant);
  if (reste.length === f.length) reste.push(courant);
  try { localStorage.setItem(`aide-${VERSION}-favoris`, JSON.stringify(reste)); } catch { /* stockage refusé */ }
  majFavori();
  if (location.hash === '#favoris') afficher();
}
function majFavori() {
  $('ajouter').disabled = !courant;
  $('ajouter').textContent = favoris().includes(courant) ? 'Retirer des Favoris' : 'Ajouter aux Favoris';
}

/* ---------- Sommaire ---------- */
// t titre, n nom de rubrique, p page, u adresse web, e contenu, k genre, g groupe d'accueil
const estRubrique = n => 'n' in n;
const lienRubrique = n => el('a', { href: '#rubrique/' + n.n }, n.t);
const sousRubriques = n => (n.e || []).filter(estRubrique);

/* Chemin (liste de rubriques) jusqu'au premier nœud qui convient */
function trouver(noeuds, test) {
  for (const n of noeuds) {
    if (test(n)) return estRubrique(n) ? [n] : [];
    const suite = trouver(n.e || [], test);
    if (suite) return estRubrique(n) ? [n, ...suite] : suite;
  }
  return null;
}
function arbre(noeuds, chemin) {
  return liste(noeuds.map(n => {
    const actif = chemin.at(-1) === n, enfants = sousRubriques(n);
    if (!enfants.length) return el('span', { className: actif ? 'actif' : '' }, lienRubrique(n));
    const d = el('details', { className: actif ? 'actif' : '', open: chemin.includes(n) }, el('summary', {}, lienRubrique(n)));
    d.append(arbre(enfants, chemin));
    return d;
  }));
}
function voletRubrique(chemin) {
  const plus = el('div', { className: 'plus' }, liste([
    ...(titres.has(GLOSSAIRE) ? [lien(GLOSSAIRE, 'Glossaire Windows')] : []),
    el('a', { href: '#index' }, 'Index')]));
  volet(chemin.length ? chemin[0].t : 'Sommaire',
    arbre(chemin.length ? sousRubriques(chemin[0]) : sommaire, chemin), plus);
  $('volet').querySelector('.actif')?.scrollIntoView({ block: 'nearest' });
}
function article(n) {
  if (n.p) return lien(n.p, n.t);
  if (n.u) return el('a', { href: n.u, target: '_blank', rel: 'noopener', title: "Lien externe d'époque, peut-être disparu" }, n.t + ' ↗');
  return el('span', { className: 'sans-lien', title: "Cette fonction n'est disponible que dans Windows" }, n.t);
}
function ouvrirRubrique(nom) {
  const chemin = trouver(sommaire, n => n.n === nom);
  if (!chemin) return introuvable(nom);
  const n = chemin.at(-1), articles = (n.e || []).filter(x => !estRubrique(x));
  // Une rubrique sans liste d'articles s'ouvre sur sa page de présentation
  if (!articles.length && n.p) return ouvrirArticle(n.p, chemin);
  voletRubrique(chemin);
  const contenu = [el('h1', {}, n.t)];
  const connus = GENRES.map(([k]) => k);
  for (const [k, titre] of [...GENRES, [null, 'Autres rubriques']]) {
    const choix = articles.filter(a => k === null ? !connus.includes(a.k) : a.k === k);
    if (choix.length) contenu.push(el('h2', {}, titre), liste(choix.map(article)));
  }
  if (!articles.length) contenu.push(liste(sousRubriques(n).map(lienRubrique)));
  montrerPage(...contenu);
  document.title = `${n.t} - ${TITRE}`;
}
function introuvable(quoi) {
  voletRubrique([]);
  montrerPage(el('h1', {}, 'Page introuvable'), el('p', {}, `Rien à l'adresse « ${quoi} ».`));
}

/* ---------- Recherche ---------- */
// Même découpage que mots() dans convertir.py
const mots = s => [...new Set((s.toLowerCase().replace(/œ/g, 'oe').replace(/æ/g, 'ae')
  .normalize('NFKD').replace(/\p{M}/gu, '').match(/[a-z0-9]+/g) || []).filter(m => m.length > 1))];

async function chercher(q) {
  const termes = mots(q);
  if (!termes.length) return [];
  const ensembles = await Promise.all(termes.map(async t => {
    const r = await fetch(`donnees/recherche/${t.slice(0, 2)}.json`);
    if (r.status === 404) return new Set();
    if (!r.ok) throw new Error('recherche');
    return new Set(Object.entries(await r.json()).filter(([m]) => m.startsWith(t)).flatMap(([, ids]) => ids));
  }));
  const ids = [...ensembles[0]].filter(i => ensembles.every(e => e.has(i)));
  const score = i => { const t = mots(articles[i][1]); return termes.filter(x => t.some(m => m.startsWith(x))).length; };
  return ids.map(i => [score(i), articles[i]]).sort((a, b) => b[0] - a[0]).map(x => x[1]);
}

/* ---------- Affichage ---------- */
function montrerPage(...contenu) {
  courant = null;
  $('page').className = '';
  $('page').scrollTop = 0;
  $('article').hidden = true;
  $('page').hidden = false;
  $('page').replaceChildren(...contenu);
  document.title = TITRE;
  majFavori();
}
function ouvrirArticle(cible, chemin) {
  const [adresse, ancre] = cible.split(/#(.*)/s);
  const page = adresse.toLowerCase();
  if (!titres.has(page)) return introuvable(page);
  // Le volet garde la rubrique d'où l'on vient, sinon celle qui contient l'article
  const ici = n => n.p?.split('#')[0] === page;
  if (!chemin && rubrique && trouver([rubrique.at(-1)], ici)) chemin = rubrique;
  chemin ||= trouver(sommaire, ici) || [];
  if ($('volet').dataset.liste !== 'resultats' || !$('volet').querySelector(`a[href^="#/${CSS.escape(page)}"]`)) voletRubrique(chemin);
  rubrique = chemin.length ? chemin : null;
  courant = page;
  $('page').hidden = true;
  $('article').hidden = false;
  // replace : une seule entrée d'historique par article
  $('article').contentWindow.location.replace(
    new URL(`contenu/${page}${ancre ? '#' + ancre : ''}`, location.href.split('#')[0]).href);
  document.title = `${titres.get(page)} - ${TITRE}`;
  for (const a of $('volet').querySelectorAll('a[href^="#/"]')) {
    if (a.getAttribute('href').slice(2).split('#')[0] === page) a.setAttribute('aria-current', 'page');
    else a.removeAttribute('aria-current');
  }
  majFavori();
}

async function afficher() {
  const n = ++numero;
  let h = location.hash.slice(1);
  try { h = decodeURIComponent(h); } catch { /* adresse mal formée : gardée telle quelle */ }
  if (h.length > 1 && h[0] === '/') return ouvrirArticle(h.slice(1));
  if (h.startsWith('rubrique/')) {
    ouvrirRubrique(h.slice(9));
    rubrique = trouver(sommaire, n => n.n === h.slice(9));
    return;
  }
  if (h === 'index') {
    index ||= await json('donnees/index.json');
    if (n !== numero) return;
    const resultat = el('div');
    const filtre = el('input', { type: 'search', ariaLabel: "Filtrer l'index", placeholder: 'Mot clé' });
    const maj = () => {
      const q = mots(filtre.value);
      const ok = index.filter(([m]) => { const w = mots(m); return q.every(t => w.some(x => x.startsWith(t))); });
      resultat.replaceChildren(liste(ok.slice(0, 500).map(([m, p]) => p.length === 1 ? lien(p[0], m)
        : el('details', {}, el('summary', {}, m), liste(p.map(x => lien(x, titres.get(x.split('#')[0]) || x)))))),
      ok.length > 500 ? `${ok.length - 500} autres entrées : précisez le mot clé.` : '');
    };
    filtre.addEventListener('input', maj);
    maj();
    volet('Index', filtre, resultat);
    $('volet').dataset.liste = 'resultats';
    return montrerPage(el('h1', {}, 'Index'), el('p', {}, 'Choisissez une entrée dans la liste.'));
  }
  if (h === 'favoris') {
    const f = favoris().filter(p => titres.has(p));
    volet('Favoris', f.length ? liste(f.map(p => lien(p, titres.get(p)))) : 'Aucun favori.');
    $('volet').dataset.liste = 'resultats';
    return montrerPage(el('h1', {}, 'Favoris'), el('p', {}, 'Vos favoris sont enregistrés dans ce navigateur.'));
  }
  if (h.startsWith('recherche/')) {
    const q = h.slice(10), r = await chercher(q);
    if (n !== numero) return;
    $('q').value = q;
    volet(`${r.length} résultat${r.length > 1 ? 's' : ''}`, liste(r.slice(0, 200).map(([p, t]) => lien(p, t))),
      r.length > 200 ? 'Seuls les 200 premiers sont affichés.' : '');
    $('volet').dataset.liste = 'resultats';
    return montrerPage(el('h1', {}, `Recherche : ${q}`),
      el('p', {}, r.length ? 'Choisissez un résultat dans la liste.' : 'Aucun article ne correspond.'));
  }
  rubrique = null;
  voletRubrique([]);
  const groupes = [...new Set(sommaire.map(n => n.g))].map(g => {
    const bloc = el('div', { className: 'groupe' }, liste(sommaire.filter(n => n.g === g).map(lienRubrique)));
    if (g) bloc.style.backgroundImage = `url(images/groupe${g}.png)`;
    return bloc;
  });
  montrerPage(el('h1', {}, VERSION === 'me' ? "Quel type d'aide souhaitez-vous ?" : "Choisir une rubrique d'aide"),
    el('div', { id: 'groupes' }, ...groupes));
  $('page').className = 'accueil';
}
const lancer = () => afficher().catch(e => {
  console.error(e);
  montrerPage(el('h1', {}, 'Chargement impossible'), el('p', {}, 'Vérifiez votre connexion, puis rechargez la page.'));
});

/* ---------- Dans l'article ---------- */
function infobulle(a) {
  const doc = a.ownerDocument, vue = doc.defaultView, r = a.getBoundingClientRect();
  const b = doc.createElement('div');
  b.id = 'infobulle';
  b.textContent = a.title;
  doc.body.append(b);
  b.style.left = Math.max(4, Math.min(r.left, vue.innerWidth - b.offsetWidth - 20)) + vue.scrollX + 'px';
  b.style.top = r.bottom + 4 + vue.scrollY + 'px';
}
/* Le bloc d'un lien « expand » est le premier div.expand qui le suit */
function bloc(a) {
  return [...a.ownerDocument.querySelectorAll('div.expand')]
    .find(d => a.compareDocumentPosition(d) & Node.DOCUMENT_POSITION_FOLLOWING);
}
function clicArticle(e) {
  const doc = e.currentTarget, ouverte = doc.getElementById('infobulle');
  ouverte?.remove();
  const a = e.target.closest?.('a, area');
  if (!a) return;
  if (a.classList.contains('glossaire')) return infobulle(a);
  if (a.classList.contains('deplier')) {
    e.preventDefault();
    a.classList.toggle('ouvert', bloc(a)?.classList.toggle('ouvert'));
    return;
  }
  if (!a.href || a.target === '_blank' || e.ctrlKey || e.metaKey || e.shiftKey) return;
  const racine = new URL('.', location.href).href;
  if (!a.href.startsWith(racine)) return;
  e.preventDefault();
  const reste = a.href.slice(racine.length);
  // Les liens passent par l'adresse principale, pour l'historique et le partage
  location.hash = reste.startsWith('contenu/') ? '/' + reste.slice(8) : reste.split('#')[1] || '/';
}
$('article').addEventListener('load', () => {
  const doc = $('article').contentDocument;
  if (!doc) return;
  // Un bloc sans lien pour l'ouvrir reste visible
  const liens = [...doc.querySelectorAll('a.deplier')], pilotes = new Set(liens.map(bloc));
  for (const d of doc.querySelectorAll('div.expand')) if (!pilotes.has(d)) d.classList.add('ouvert');
  if (liens.length) doc.documentElement.classList.add('pliable');
  doc.addEventListener('click', clicArticle);
  doc.addEventListener('keydown', e => {
    if (e.key === 'Escape') doc.getElementById('infobulle')?.remove();
    if (e.key === 'Enter' && e.target.matches?.('a.glossaire')) { doc.getElementById('infobulle')?.remove(); infobulle(e.target); }
  });
});
$('precedent').addEventListener('click', () => history.back());
$('suivant').addEventListener('click', () => history.forward());
$('ajouter').addEventListener('click', basculerFavori);
$('plein').addEventListener('click', () =>
  document.fullscreenElement ? document.exitFullscreen() : $('fenetre').requestFullscreen?.());
$('recherche').addEventListener('submit', e => {
  e.preventDefault();
  const q = $('q').value.trim();
  if (q) location.hash = 'recherche/' + encodeURIComponent(q);
});

(async () => {
  let config;
  [sommaire, articles, config] = await Promise.all(
    ['donnees/sommaire.json', 'donnees/articles.json', '../commun/config.json'].map(json));
  titres = new Map(articles);
  if (/^https?:/.test(config.infotheque)) Object.assign($('infotheque'), { href: config.infotheque, hidden: false });
  addEventListener('hashchange', lancer);
  await lancer();
})().catch(e => {
  console.error(e);
  $('page').textContent = 'Le contenu du centre d\'aide est introuvable.';
});
