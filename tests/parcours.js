// Parcourt tous les dépanneurs publiés avec le vrai moteur de docs/commun/app.js.
// Usage : node tests/parcours.js
'use strict';
const fs = require('fs'), path = require('path'), assert = require('assert');
const racine = path.join(__dirname, '..', 'docs');
const source = fs.readFileSync(path.join(racine, 'commun/app.js'), 'utf8');
const prochaine = new Function(source.match(/^function prochaine[\s\S]*?^}/m)[0] + 'return prochaine;')();
let total = 0;
for (const version of ['xp', 'me']) {
  const dossier = path.join(racine, version, 'donnees/depanneurs');
  if (!fs.existsSync(dossier)) continue;
  for (const f of fs.readdirSync(dossier, { recursive: true }).filter(x => x.endsWith('.json'))) {
    const d = JSON.parse(fs.readFileSync(path.join(dossier, f), 'utf8')), fins = {}, vus = new Set();
    assert(d.titre && d.question && d.problemes.length && d.boutons.every(Boolean), f);
    for (const [i, texte] of d.problemes) {
      assert(texte.trim(), `${f} : problème ${i} sans texte`);
      assert.equal(prochaine(d, [[i, 1]]).genre, 'etape', `${f} : problème ${i} sans étape`);
      // Toutes les réponses, avec au plus une étape ignorée, puis tout ignorer
      const pile = [[[i, 1]]];
      while (pile.length) {
        const r = pile.pop(), e = prochaine(d, r);
        const cle = JSON.stringify([...r].sort((a, b) => a[0] - b[0]));
        if (vus.has(cle)) continue;
        vus.add(cle);
        if (e.genre !== 'etape') {
          fins[e.genre] = (fins[e.genre] || 0) + 1;
          assert(d[e.genre][0].trim(), `${f} : page ${e.genre} vide`);
          if (e.genre === 'service') assert(d.reprendre && prochaine(d, r.filter(x => x[1] !== null)).genre === 'etape', f);
          continue;
        }
        const n = d.noeuds[e.i];
        assert(n && (n.h + n.t).trim() && n.r.length > 1 && n.r.every(x => x.trim()), `${f} : étape ${e.i} incomplète`);
        assert(!r.some(x => x[0] === e.i), `${f} : étape ${e.i} répétée`);
        n.r.forEach((_, etat) => pile.push([...r, [e.i, etat]]));
        const ignores = r.filter(x => x[1] === null).length;
        if (n.u && (!ignores || ignores === r.length - 1)) pile.push([...r, [e.i, null]]);
      }
    }
    assert(fins.bye && fins.echec, f);
    total += vus.size;
    console.log(version, f, vus.size, JSON.stringify(fins));
  }
}
console.log(`${total} situations parcourues`);
