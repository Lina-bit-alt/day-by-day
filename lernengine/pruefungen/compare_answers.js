'use strict';
// Wendet dieselben Bewertungen mit der eigenen Engine an und vergleicht jedes
// gespeicherte Feld mit Anki. Gestreute Werte (Tag der Wiederholung, Minute
// im Lernschritt) müssen im erlaubten Bereich liegen; Anki würfelt anders.
const fs = require('fs');
const core = require('../engine/core.js');
const { confs, records } = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const near = (a, b) => Math.abs(a - b) <= 1e-3 * Math.max(1, Math.abs(b));
const fails = {}; let ok = 0;
const fail = (what, r, detail) => (fails[what] ||= []).push({ id: r.before.id, rating: r.rating, type: r.before.type, ...detail });
for (const r of records) {
  const b = r.before, a = r.after, d = b.data;
  const conf = core.readConfig(confs[r.confId]);
  const now = Math.floor(r.log.id / 1000);
  const card = { ...b, memory: d.s != null ? { stability: d.s, difficulty: d.d } : null, lastReview: d.lrt ?? null };
  const ctx = { today: r.today, nextDayAt: r.nextDayAt, now, conf, fuzzFactor: null, learnFuzz: 0, initialEase: confs[r.confId].new.initialFactor / 1000, forceDays: a.queue === 2 ? a.ivl : null };
  const { card: n, log, state } = core.answer(card, r.rating, ctx);
  let good = true;
  const chk = (name, mine, anki, cmp = (x, y) => x === y) => { if (!cmp(mine, anki)) { fail(name, r, { mine, anki }); good = false; } };
  chk('Kartentyp', n.type, a.type); chk('Warteschlange', n.queue, a.queue);
  chk('Abstand', n.ivl, a.ivl); chk('Verbleibende Schritte', n.left, a.left);
  chk('Wiederholungen', n.reps, a.reps); chk('Vergessen', n.lapses, a.lapses); chk('Leichtigkeit', n.factor, a.factor);
  chk('Stabilität', n.memory.stability, a.data.s, near); chk('Schwierigkeit', n.memory.difficulty, a.data.d, near);
  if (state.kind === 'review') {
    chk('Fällig (Tag)', n.due, a.due);
    // Bereich nur prüfbar, wo er nicht von Ankis Wurf für eine andere Taste abhängt
    const independent = !(b.type === 2 && r.rating >= 3) && !(r.rating === 4);
    if (independent && state.range && !(a.ivl >= state.range[0] && a.ivl <= state.range[1])) { fail('Tag außerhalb der Streuung', r, { anki: a.ivl, range: state.range }); good = false; }
  } else if (n.queue === 1) {
    const secs = -log.ivl, upper = secs + Math.floor(Math.min(secs * 0.25, 300));
    // 3 Sekunden Spielraum: Anki liest die Uhr einen Moment vor dem Verlaufseintrag
    if (!(a.due >= now + secs - 3 && a.due <= now + Math.max(upper, secs))) { fail('Fällig (Lernschritt)', r, { anki: a.due - now, secs, upper }); good = false; }
  } else chk('Fällig (Tag)', n.due, a.due);
  chk('Verlauf: Abstand', log.ivl, r.log.ivl); chk('Verlauf: vorher', log.lastIvl, r.log.lastIvl);
  chk('Verlauf: Art', log.type, r.log.type); chk('Verlauf: Faktor', log.factor, r.log.factor);
  if (good) ok++;
}
console.log(JSON.stringify({ antworten: records.length, gleich: ok, fehler: Object.fromEntries(Object.entries(fails).map(([k, v]) => [k, { anzahl: v.length, beispiele: v.slice(0, 3) }])) }, null, 1));
