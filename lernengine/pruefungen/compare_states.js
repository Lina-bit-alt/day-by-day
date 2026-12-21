'use strict';
// Vergleicht die eigene Engine Karte für Karte mit Ankis Berechnung.
const fs = require('fs');
const core = require('../engine/core.js');
const data = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const lastDayMode = process.argv[3] || 'lrt';
const TOL = 1e-3; // Toleranz für Stabilität und Schwierigkeit (relativ)
const near = (a, b) => Math.abs(a - b) <= TOL * Math.max(1, Math.abs(b));
const stats = { cards: 0, checks: 0, ok: 0 }, fails = {};
const fail = (what, card, detail) => { (fails[what] ||= []).push({ id: card.id, type: card.type, ...detail }); };
for (const card of data.cards) {
  const conf = core.readConfig(data.confs[card.confId]);
  const lastReviewDay = lastDayMode === 'lrt' ? (card.lrtDay ?? card.dueIvlDay) : (card.dueIvlDay ?? card.lrtDay);
  const mine = core.nextStates({ ...card, lastReviewDay }, { today: data.today, conf });
  stats.cards++;
  let chosenPrev = null;
  for (const g of ['again', 'hard', 'good', 'easy']) {
    const a = card.anki[g], m = mine[g];
    stats.checks++;
    let ok = true;
    if (a.kind !== m.kind) { fail('Art des Zustands', card, { g, anki: a.kind, mine: m.kind }); ok = false; }
    if (a.mem && m.memory && !(near(m.memory.stability, a.mem[0]) && near(m.memory.difficulty, a.mem[1]))) {
      fail('Gedächtniszustand', card, { g, anki: a.mem, mine: [m.memory.stability, m.memory.difficulty] }); ok = false;
    }
    if (a.secs != null && m.secs != null && a.secs !== m.secs) { fail('Lernschritt-Sekunden', card, { g, anki: a.secs, mine: m.secs }); ok = false; }
    if (a.kind === 'review' && m.kind === 'review') {
      let b = m.range;
      if (g === 'good' && m.rangeAfter) b = m.rangeAfter(card.anki.hard.days);
      if (g === 'easy' && m.rangeAfter) b = m.rangeAfter(card.anki.good.days);
      if (b && (a.days < b[0] || a.days > b[1])) { fail('Tage außerhalb der Streuung', card, { g, anki: a.days, range: b }); ok = false; }
      if (!b && a.days !== m.days) { fail('Tage', card, { g, anki: a.days, mine: m.days }); ok = false; }
    }
    if (ok) stats.ok++;
  }
}
console.log(JSON.stringify({ modus: lastDayMode, ...stats, fehler: Object.fromEntries(Object.entries(fails).map(([k, v]) => [k, { anzahl: v.length, beispiele: v.slice(0, 3) }])) }, null, 1));
