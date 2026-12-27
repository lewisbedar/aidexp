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
  { $('volet').replaceChildren(el('h2', {}, titre), ...contenu); $('volet').dataset.liste = ''; $('volet').className = ''; };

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
  $('outils').hidden = !courant;
  $('ajouter').querySelector('span').textContent = favoris().includes(courant) ? 'Retirer des Favoris' : 'Ajouter aux Favoris';
}

/* ---------- Historique de la visite ---------- */
function historique() {
  try { return JSON.parse(sessionStorage.getItem(`aide-${VERSION}-historique`)) || []; } catch { return []; }
}
function retenir(page) {
  try {
    sessionStorage.setItem(`aide-${VERSION}-historique`,
      JSON.stringify([page, ...historique().filter(p => p !== page)].slice(0, 50)));
  } catch { /* stockage refusé */ }
}
const liensHistorique = n => liste(historique().filter(p => titres.has(p)).slice(0, n).map(p => lien(p, titres.get(p))));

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
  return inerte(n.t);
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
/* Fonctions de Windows que ce site ne peut pas lancer */
const inerte = t => el('span', { className: 'sans-lien', title: "Cette fonction n'est disponible que dans Windows" }, t);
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
  $('fenetre').className = '';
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
  retenir(page);
  $('fenetre').classList.remove('accueil');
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
  for (const a of $('barre').querySelectorAll('a')) {
    if (a.getAttribute('href') === (location.hash || '#/')) a.setAttribute('aria-current', 'page');
    else a.removeAttribute('aria-current');
  }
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
  if (h === 'historique') {
    volet('Historique', historique().length ? liensHistorique(50) : 'Aucune page lue pendant cette visite.');
    $('volet').dataset.liste = 'resultats';
    return montrerPage(el('h1', {}, 'Historique'), el('p', {}, 'Les articles que vous avez lus pendant cette visite, du plus récent au plus ancien.'));
  }
  if (h === 'support') return support();
  if (h === 'visites') {
    const visites = [], parcourir = ns => ns.forEach(x => { if (x.k === 5) visites.push(x); parcourir(x.e || []); });
    parcourir(sommaire);
    voletRubrique([]);
    const vus = new Set(), uniques = visites.filter(v => !vus.has(v.t) && vus.add(v.t));
    return montrerPage(el('h1', {}, 'Visites guidées et didacticiels'), liste(uniques.map(article)));
  }
  accueil();
}

function support() {
  if (VERSION === 'me') {
    voletRubrique([]);
    return montrerPage(el('h1', {}, 'Assistance par Internet'),
      el('p', {}, "Cette page mettait en relation avec le support de Microsoft. Elle ne fonctionnait que dans Windows Me."));
  }
  volet('Support', liste(["Demandez de l'aide à un ami", "Obtenir de l'assistance de Microsoft",
    'Aller sur un forum de site Web Windows'].map(inerte)),
  el('h2', {}, 'Voir aussi'), liste(['À propos du Support', 'Informations sur le Poste de travail',
    'Informations système détaillées', 'Utilitaire de configuration système'].map(inerte)));
  $('volet').classList.add('support');
  montrerPage(el('h1', {}, 'Assistance à distance'),
    el('p', {}, "Inviter une personne à laquelle vous faites confiance pour vous aider. En utilisant une connexion Internet, tout utilisateur de Windows XP peut converser avec vous, afficher votre écran et, avec votre autorisation, travailler sur votre ordinateur."),
    el('ul', { className: 'taches' }, el('li', {}, inerte("Inviter quelqu'un pour vous aider")), el('li', {}, inerte("Afficher le statut de l'invitation (0)"))),
    el('p', {}, 'Ces fonctions ne sont disponibles que dans Windows.'));
}

function accueil() {
  rubrique = null;
  voletRubrique([]);
  if (VERSION === 'me') {
    montrerPage(el('div', { className: 'colonne' },
      el('h1', {}, "Quel type d'aide souhaitez-vous ?"), liste(sommaire.map(lienRubrique)),
      el('h2', {}, 'Résoudre un problème'), liste([inerte('Utiliser la Restauration du système'),
        el('a', { href: '#support' }, "Accéder à l'Assistance par Internet")]),
      el('h2', {}, 'Ressources supplémentaires'), liste([el('a', { href: '#index' }, "Recherche d'une rubrique dans l'index"),
        el('a', { href: '#visites' }, 'Afficher les visites guidées et les didacticiels'),
        inerte('Rechercher dans le support en ligne')])),
    el('div', { className: 'colonne cote' },
      el('h2', {}, 'À propos du programme Aide et support'),
      el('p', {}, 'Les ressources de ce centre vous aideront à en savoir plus sur votre ordinateur et à trouver les réponses à vos questions.'),
      el('p', {}, "Vous trouverez des visites guidées, des instructions pas à pas, des dépanneurs et des liens vers le Web vous donnant accès aux dernières informations en date."),
      el('p', {}, 'Essayez les liens à gauche ou la recherche par mot clé pour trouver rapidement ce que vous cherchez.'),
      ...(historique().length ? [el('h2', {}, "Dernières rubriques d'aide visualisées"), liensHistorique(5)] : [])));
  } else {
    const groupes = [...new Set(sommaire.map(n => n.g))].map(g => {
      const bloc = el('div', { className: 'groupe' }, liste(sommaire.filter(n => n.g === g).map(lienRubrique)));
      if (g) bloc.style.backgroundImage = `url(images/groupe${g}.png)`;
      return bloc;
    });
    // Textes d'origine ; ces tâches lançaient des programmes de Windows
    const taches = textes => el('ul', { className: 'taches' }, ...textes.map(t => el('li', {}, inerte(t))));
    montrerPage(el('div', { className: 'colonne' }, el('h1', {}, "Choisir une rubrique d'aide"), ...groupes),
      el('div', { className: 'colonne cote' }, el('h1', {}, "Demandez de l'assistance"),
        el('ul', { className: 'taches' },
          el('li', {}, el('a', { href: '#support' }, "Invitez un ami à se connecter à votre ordinateur avec l'", el('b', {}, 'assistance à distance'))),
          el('li', {}, el('a', { href: '#support' }, "Obtenir de l'", el('b', {}, 'aide'), ', ou rechercher des informations dans des ', el('b', {}, 'groupes de discussion Windows XP')))),
        el('h1', {}, 'Choisissez une tâche'),
        taches(['Maintenez votre ordinateur à jour avec Windows Update',
          'Rechercher du matériel et des logiciels compatibles avec Windows XP',
          'Annulez les modifications de votre ordinateur avec la Restauration du système',
          'Utilisez Outils pour afficher les informations concernant votre ordinateur et diagnostiquer les problèmes'])));
  }
  $('fenetre').className = 'accueil';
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
/* Un bloc sans lien pour l'ouvrir reste visible */
function preparerBlocs(doc) {
  const liens = [...doc.querySelectorAll('a.deplier')], pilotes = new Set(liens.map(bloc));
  for (const d of doc.querySelectorAll('div.expand')) if (!pilotes.has(d)) d.classList.add('ouvert');
  if (liens.length) doc.documentElement.classList.add('pliable');
}
$('article').addEventListener('load', () => {
  const doc = $('article').contentDocument;
  if (!doc) return;
  preparerBlocs(doc);
  doc.addEventListener('click', clicArticle);
  doc.addEventListener('keydown', e => {
    if (e.key === 'Escape') doc.getElementById('infobulle')?.remove();
    if (e.key === 'Enter' && e.target.matches?.('a.glossaire')) { doc.getElementById('infobulle')?.remove(); infobulle(e.target); }
  });
  if (doc.body?.dataset.depanneur) depanneur(doc, courant).catch(e => {
    console.error(e);
    doc.body.append('Le dépanneur n\'a pas pu être chargé. Rechargez la page.');
  });
});

/* ---------- Dépanneurs ---------- */
// Réponses déjà données, par page : on les retrouve en revenant d'un lien
const parcours = new Map();

/* Étape suivante. reponses : [[nœud, état]], état null pour une étape ignorée.
   d.suites donne l'ordre des étapes pour chaque suite de réponses ; quand une suite
   n'y figure pas (étape ignorée, réponse peu courante), on poursuit la dernière connue. */
function prochaine(d, reponses) {
  if (!reponses.length) return { genre: 'problemes' };
  const faits = new Map(), ignores = new Set();
  let suite = [];
  for (const [i, etat] of reponses) {
    if (etat === null) { ignores.add(i); continue; }
    if (d.noeuds[i]?.f && etat > 0) return { genre: 'bye' };
    faits.set(i, etat);
    const cle = [...faits].sort((a, b) => a[0] - b[0]).map(x => x.join(':')).join();
    if (Object.hasOwn(d.suites, cle)) suite = d.suites[cle];
  }
  const i = suite.find(x => !faits.has(x) && !ignores.has(x));
  if (i !== undefined) return { genre: 'etape', i };
  return { genre: [...ignores].some(x => !faits.has(x)) ? 'service' : 'echec' };
}

async function depanneur(doc, page) {
  const d = await json(`donnees/depanneurs/${doc.body.dataset.depanneur}.json`);
  if (doc !== $('article').contentDocument) return;
  const direct = doc.body.dataset.probleme;
  if (!parcours.has(page)) parcours.set(page, direct === undefined ? [] : [[+direct, 1]]);
  const creer = (nom, props, ...enfants) => { const e = Object.assign(doc.createElement(nom), props); e.append(...enfants); return e; };
  // Le HTML des étapes a été nettoyé par convertir.py, et l'article interdit tout script
  const html = (nom, source, classe = '') => creer(nom, { innerHTML: source, className: classe });
  const aller = reponses => { parcours.set(page, reponses); montrer(true); };

  function montrer(deplacer) {
    const reponses = parcours.get(page), etape = prochaine(d, reponses);
    const corps = [html('h1', d.titre)], choix = [];
    if (etape.genre === 'problemes') {
      corps.push(html('div', d.intro), html('h4', d.question));
      for (const [i, texte, cache] of d.problemes) if (!cache) choix.push([texte, [[i, 1]]]);
    } else if (etape.genre === 'etape') {
      const n = d.noeuds[etape.i];
      corps.push(html('h4', n.h), html('div', n.t));
      n.r.forEach((texte, etat) => choix.push([texte, [...reponses, [etape.i, etat]]]));
      if (n.u) choix.push([n.u, [...reponses, [etape.i, null]]]);
    } else {
      const [titre, texte] = d[etape.genre];
      corps.push(html('h4', titre), html('div', texte));
      if (etape.genre === 'service') choix.push([d.reprendre, reponses.filter(x => x[1] !== null)]);
    }
    const [avant, apres, debut] = d.boutons;
    const suivant = creer('button', { type: 'submit', disabled: true }, apres);
    const form = creer('form', { className: 'depanneur' }, ...corps);
    const options = choix.map(([texte], k) => {
      const radio = creer('input', { type: 'radio', name: 'choix', value: k });
      radio.addEventListener('change', () => { suivant.disabled = false; });
      return creer('label', { className: 'answer' }, radio, html('span', texte));
    });
    form.append(...options, creer('p', { className: 'boutons' },
      ...(choix.length ? [suivant] : []),
      ...(reponses.length ? [
        creer('button', { type: 'button', onclick: () => aller(reponses.slice(0, -1)) }, avant),
        creer('button', { type: 'button', onclick: () => aller([]) }, debut)] : [])));
    form.addEventListener('submit', e => {
      e.preventDefault();
      const k = form.querySelector('input:checked')?.value;
      if (k !== undefined) aller(choix[k][1]);
    });
    doc.body.replaceChildren(form);
    preparerBlocs(doc);
    if (deplacer) {
      doc.defaultView.scrollTo(0, 0);
      const titre = form.querySelector('h4');
      if (titre) { titre.tabIndex = -1; titre.focus({ preventScroll: true }); }
    }
  }
  montrer(false);
}

$('precedent').addEventListener('click', () => history.back());
$('suivant').addEventListener('click', () => history.forward());
$('ajouter').addEventListener('click', basculerFavori);
$('imprimer').addEventListener('click', () => $('article').contentWindow.print());
$('affichage')?.addEventListener('click', () => $('fenetre').classList.toggle('reduit'));
$('localiser')?.addEventListener('click', () => {
  if (!courant) return;
  const page = courant;
  voletRubrique(trouver(sommaire, n => n.p?.split('#')[0] === page) || []);
  $('fenetre').classList.remove('reduit');
});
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
