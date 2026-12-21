'use strict';
// Day by Day – eigene Lern-Engine, Kern.
// Berechnet für eine Karte die vier möglichen nächsten Zustände
// (Nochmal, Schwer, Gut, Einfach) nach FSRS 6. Lernschritte, Streuung und
// Mindestabstände folgen Ankis Regeln
// (rslib/src/scheduler/states: learning.rs, relearning.rs, review.rs, fuzz.rs, steps.rs).
// Läuft unverändert im Browser (Mac-Fenster, iPad) und in Node (Tests).
const { FSRS, generatorParameters, default_w } = require('ts-fsrs');

const TYPE = { NEW: 0, LEARN: 1, REVIEW: 2, RELEARN: 3 };
const QUEUE = { SUSPENDED: -1, BURIED_SCHED: -2, BURIED_USER: -3, NEW: 0, LEARN: 1, REVIEW: 2, DAY_LEARN: 3, PREVIEW: 4 };
const DAY = 86400;
const FUZZ_RANGES = [{ start: 2.5, end: 7, factor: 0.15 }, { start: 7, end: 20, factor: 0.1 }, { start: 20, end: Number.MAX_VALUE, factor: 0.05 }];

const fsrsCache = new Map();
function fsrsFor(params) {
  const key = params.join(',');
  if (!fsrsCache.has(key)) fsrsCache.set(key, new FSRS(generatorParameters({ w: params, enable_fuzz: false, enable_short_term: true })));
  return fsrsCache.get(key);
}

// Optionen eines Stapels aus der übernommenen Konfiguration (gleiche Felder wie Anki).
function readConfig(conf) {
  const p = (conf.fsrsParams6 && conf.fsrsParams6.length === 21) ? conf.fsrsParams6 : default_w;
  return {
    params: p,
    retention: conf.desiredRetention || 0.9,
    learnSteps: (conf.new && conf.new.delays) || [1, 10],
    relearnSteps: (conf.lapse && conf.lapse.delays) || [10],
    maxIvl: (conf.rev && conf.rev.maxIvl) || 36500,
    newPerDay: (conf.new && conf.new.perDay) ?? 20,
    reviewsPerDay: (conf.rev && conf.rev.perDay) ?? 200,
    leechFails: (conf.lapse && conf.lapse.leechFails) ?? 8,
    // Kurzzeit-Abstände unter einem halben Tag (nur ohne Schritte, wie Anki)
    allowShortTerm: p.length >= 19 ? (p[17] > 0 && p[18] > 0) : true,
    shortTermWithSteps: !!conf.shortTermWithSteps,
  };
}

// FSRS-Abstand in Tagen, ungerundet (entspricht fsrs-rs next_interval).
function rawInterval(params, stability, retention) {
  const decay = -params[20];
  const factor = Math.pow(0.9, 1 / decay) - 1;
  return (stability / factor) * (Math.pow(retention, 1 / decay) - 1);
}

// ---- Streuung (fuzz.rs) ----
function fuzzDelta(interval) {
  if (interval < 2.5) return 0;
  return FUZZ_RANGES.reduce((d, r) => d + r.factor * Math.max(Math.min(interval, r.end) - r.start, 0), 1);
}
function constrainedFuzzBounds(interval, minimum, maximum) {
  minimum = Math.min(minimum, maximum);
  interval = Math.min(Math.max(interval, minimum), maximum);
  const delta = fuzzDelta(interval);
  let lower = Math.round(interval - delta), upper = Math.round(interval + delta);
  lower = Math.min(Math.max(lower, minimum), maximum);
  upper = Math.min(Math.max(upper, minimum), maximum);
  if (upper === lower && upper > 2 && upper < maximum) upper = lower + 1;
  return [lower, upper];
}
// fuzzFactor in [0,1): gleichmäßige Wahl im erlaubten Bereich; null = ohne Streuung.
function withReviewFuzz(fuzzFactor, interval, minimum, maximum) {
  if (fuzzFactor == null) return Math.min(Math.max(Math.round(interval), minimum), maximum);
  const [lower, upper] = constrainedFuzzBounds(interval, minimum, maximum);
  return Math.floor(lower + fuzzFactor * (1 + upper - lower));
}
function minimumReviewFuzzInterval(interval, previous, maximum) {
  const rounded = Math.round(interval);
  const [, upper] = constrainedFuzzBounds(interval, 1, maximum);
  if (rounded > previous) return previous + 1;
  if (previous <= upper) return previous;
  return 0;
}

// ---- Lernschritte (steps.rs); Schritte in Minuten ----
const toSecs = (m) => Math.trunc(m * 60);
function stepsOf(steps) {
  const at = (i) => (i >= 0 && i < steps.length ? toSecs(steps[i]) : null);
  const index = (remaining) => Math.min(Math.max(steps.length - (remaining % 1000), 0), Math.max(steps.length - 1, 0));
  const roundDays = (s) => (s > DAY ? Math.round(s / DAY) * DAY : s);
  return {
    again: () => at(0),
    hard(remaining) {
      const idx = index(remaining);
      const cur = at(idx) ?? at(0);
      if (cur == null) return null;
      if (idx !== 0) return cur;
      const next = at(1);
      return next != null ? roundDays(Math.trunc((cur + next) / 2)) : roundDays(Math.min(Math.trunc(cur * 3 / 2), cur + DAY));
    },
    good: (remaining) => at(index(remaining) + 1),
    current: (remaining) => at(index(remaining)) ?? 0,
    remainingForGood: (remaining) => Math.max(steps.length - (index(remaining) + 1), 0),
    remainingForFailed: () => steps.length,
  };
}

/**
 * Nächste Zustände einer Karte.
 * card: {type, ivl, left, lapses, memory:{stability,difficulty}|null, lastReviewDay}
 * ctx:  {today, conf (aus readConfig), fuzzFactor: Zahl in [0,1) oder null}
 * Rückgabe je Bewertung: {kind:'learn'|'relearn'|'review', secs?, left?, days?, range?, memory, lapses}
 * range = erlaubter Bereich der Streuung; days = gewählter Tag.
 */
function nextStates(card, ctx) {
  const c = ctx.conf, f = fsrsFor(c.params), ff = ctx.fuzzFactor ?? null;
  const elapsed = card.memory && card.lastReviewDay != null ? Math.max(0, ctx.today - card.lastReviewDay) : 0;
  const mem = (g) => {
    const m = f.model.step({ memoryState: card.memory || undefined, elapsedDays: card.memory ? elapsed : 0, rating: g });
    return { stability: m.stability, difficulty: m.difficulty };
  };
  const M = { again: mem(1), hard: mem(2), good: mem(3), easy: mem(4) };
  const I = Object.fromEntries(Object.entries(M).map(([k, m]) => [k, rawInterval(c.params, m.stability, c.retention)]));
  const lapses = card.lapses || 0, max = c.maxIvl;
  const review = (interval, minimum, memory, extra = {}) => ({
    kind: 'review', days: withReviewFuzz(ff, interval, minimum, max), range: constrainedFuzzBounds(interval, minimum, max), memory, lapses, ...extra,
  });
  const graduate = (interval, memory, extra) => review(Math.max(Math.round(interval), 1), 1, memory, extra);
  // Ohne (weitere) Schritte: unter einem halben Tag bleibt die Karte im Lernen.
  const shortTerm = (steps) => c.allowShortTerm && (c.shortTermWithSteps || steps.length === 0);
  const noStep = (kind, steps, interval, memory, left) => (shortTerm(steps) && interval < 0.5)
    ? { kind, secs: Math.trunc(interval * DAY), left, memory, lapses, ...(kind === 'relearn' ? { reviewDays: Math.max(Math.round(interval), 1) } : {}) }
    : graduate(interval, memory);
  const easyAfterGood = (memory) => {
    // Einfach liegt mindestens einen Tag hinter dem (gestreuten) Gut-Abstand.
    const goodDays = withReviewFuzz(ff, I.good, 1, max), [gLo, gHi] = constrainedFuzzBounds(I.good, 1, max);
    const easyR = Math.max(Math.round(I.easy), 1);
    return { kind: 'review', days: withReviewFuzz(ff, easyR, goodDays + 1, max),
      range: [constrainedFuzzBounds(easyR, gLo + 1, max)[0], constrainedFuzzBounds(easyR, gHi + 1, max)[1]], memory, lapses };
  };
  const out = {};

  if (card.type === TYPE.NEW || card.type === TYPE.LEARN) {
    const s = stepsOf(c.learnSteps);
    const remaining = card.type === TYPE.NEW ? c.learnSteps.length : card.left;
    const again = s.again();
    const st = c.learnSteps;
    out.again = again != null ? { kind: 'learn', secs: again, left: s.remainingForFailed(), memory: M.again, lapses } : noStep('learn', st, I.again, M.again, s.remainingForFailed());
    const hard = s.hard(remaining);
    out.hard = hard != null ? { kind: 'learn', secs: hard, left: remaining, memory: M.hard, lapses } : noStep('learn', st, I.hard, M.hard, remaining);
    const good = s.good(remaining);
    out.good = good != null ? { kind: 'learn', secs: good, left: s.remainingForGood(remaining), memory: M.good, lapses } : noStep('learn', st, I.good, M.good, remaining);
    out.easy = easyAfterGood(M.easy);
    return out;
  }

  if (card.type === TYPE.RELEARN) {
    const s = stepsOf(c.relearnSteps), remaining = card.left;
    const again = s.again();
    out.again = again != null
      ? { kind: 'relearn', secs: again, left: s.remainingForFailed(), memory: M.again, lapses, reviewDays: Math.max(Math.round(I.again), 1) }
      : noStep('relearn', c.relearnSteps, I.again, M.again, s.remainingForFailed());
    const hard = s.hard(remaining);
    out.hard = hard != null ? { kind: 'relearn', secs: hard, left: remaining, memory: M.hard, lapses, reviewDays: card.ivl } : noStep('relearn', c.relearnSteps, I.hard, M.hard, remaining);
    const good = s.good(remaining);
    out.good = good != null ? { kind: 'relearn', secs: good, left: s.remainingForGood(remaining), memory: M.good, lapses, reviewDays: card.ivl } : noStep('relearn', c.relearnSteps, I.good, M.good, s.remainingForGood(remaining));
    out.easy = easyAfterGood(M.easy);
    return out;
  }

  // Wiederholung (review.rs)
  const lapsed = lapses + 1;
  const rs = stepsOf(c.relearnSteps);
  out.again = rs.again() != null
    ? { kind: 'relearn', secs: rs.again(), left: rs.remainingForFailed(), memory: M.again, lapses: lapsed, reviewDays: Math.max(Math.round(I.again), 1) }
    : (shortTerm(c.relearnSteps) && I.again < 0.5)
      ? { kind: 'relearn', secs: Math.trunc(I.again * DAY), left: 0, memory: M.again, lapses: lapsed, reviewDays: Math.max(Math.round(I.again), 1) }
      // ohne Wiederlernschritte: gerundeter FSRS-Abstand, ohne Streuung und ohne Höchstgrenze (wie Anki)
      : { kind: 'review', days: Math.max(Math.round(I.again), 1), memory: M.again, lapses: lapsed };
  const prev = card.ivl || 0;
  const hMin = Math.max(minimumReviewFuzzInterval(I.hard, prev, max), 1);
  out.hard = review(I.hard, hMin, M.hard);
  const gMin = (hardDays) => Math.max(minimumReviewFuzzInterval(I.good, prev, max), hardDays + 1);
  out.good = review(I.good, gMin(out.hard.days), M.good);
  const eMin = (goodDays) => Math.max(minimumReviewFuzzInterval(I.easy, prev, max), goodDays + 1);
  out.easy = review(I.easy, eMin(out.good.days), M.easy);
  // Für Tests: Bereich, wenn die vorige Stufe anders gestreut wurde.
  out.good.rangeAfter = (hardDays) => constrainedFuzzBounds(I.good, gMin(hardDays), max);
  out.easy.rangeAfter = (goodDays) => constrainedFuzzBounds(I.easy, eMin(goodDays), max);
  return out;
}

// Tage seit der letzten Bewertung, wie Anki: ganze Tage bis zum nächsten Tageswechsel.
function elapsedDays(lastReviewSecs, nextDayAt) {
  if (lastReviewSecs == null) return null;
  return Math.floor(Math.max(0, nextDayAt - lastReviewSecs) / DAY);
}

/**
 * Bewertung anwenden. Gibt die neue Karte (gleiche Felder wie in der Datenbank)
 * und den Eintrag für den Verlauf zurück; die alte Karte bleibt unverändert.
 * ctx: {today, nextDayAt (Sekunden), now (Sekunden), conf, fuzzFactor, learnFuzz (0..1), forceDays?, initialEase}
 */
function answer(card, rating, ctx) {
  const key = ['again', 'hard', 'good', 'easy'][rating - 1];
  const elapsed = elapsedDays(card.lastReview, ctx.nextDayAt);
  const states = nextStates({ ...card, lastReviewDay: elapsed == null ? null : ctx.today - elapsed }, ctx);
  const st = states[key];
  if (ctx.forceDays != null && st.kind === 'review') st.days = ctx.forceDays;
  const secsUntilRollover = Math.max(0, ctx.nextDayAt - ctx.now);
  const asKind = (secs) => (secs >= secsUntilRollover ? { days: Math.floor((secs - secsUntilRollover) / DAY) + 1 } : { secs });
  const ef = (card.factor || 0) / 1000;
  const n = { ...card, reps: (card.reps || 0) + 1, lapses: st.lapses, memory: st.memory, lastReview: ctx.now };
  // bisheriger Abstand für den Verlauf
  const logIvl = (k) => (k.secs != null ? -k.secs : k.days);
  const lastIvl = card.type === TYPE.REVIEW ? card.ivl
    : card.type === TYPE.LEARN ? logIvl(asKind(stepsOf(ctx.conf.learnSteps).current(card.left)))
    : card.type === TYPE.RELEARN ? logIvl(asKind(stepsOf(ctx.conf.relearnSteps).current(card.left))) : 0;
  const learnDue = (secs) => {
    const upper = secs + Math.floor(Math.min(secs * 0.25, 300));
    return ctx.now + (upper > secs ? secs + Math.floor((ctx.learnFuzz ?? 0) * (upper - secs)) : secs);
  };
  let ivlForLog;
  if (st.kind === 'review') {
    n.type = TYPE.REVIEW; n.queue = QUEUE.REVIEW; n.ivl = st.days; n.due = ctx.today + st.days; n.left = 0;
    if (card.type === TYPE.REVIEW) n.factor = Math.round(Math.max(ef + { again: -0.2, hard: -0.15, good: 0, easy: 0.15 }[key], 1.3) * 1000);
    else if (card.type !== TYPE.RELEARN) n.factor = Math.round((ctx.initialEase || 2.5) * 1000);
    ivlForLog = st.days;
  } else {
    n.type = st.kind === 'relearn' ? TYPE.RELEARN : TYPE.LEARN;
    n.left = st.left;
    if (st.kind === 'relearn') {
      n.ivl = st.reviewDays;
      if (card.type === TYPE.REVIEW) n.factor = Math.round(Math.max(ef - 0.2, 1.3) * 1000);
    }
    const k = asKind(st.secs);
    if (k.secs != null) { n.queue = QUEUE.LEARN; n.due = learnDue(k.secs); ivlForLog = -k.secs; }
    else { n.queue = QUEUE.DAY_LEARN; n.due = ctx.today + k.days; ivlForLog = k.days; }
  }
  const difficultyShifted = (n.memory.difficulty - 1) / 9 + 0.1;
  const log = {
    ease: rating, ivl: ivlForLog, lastIvl,
    factor: Math.round(difficultyShifted * 1000),
    type: card.type === TYPE.REVIEW ? 1 : card.type === TYPE.RELEARN ? 2 : 0,
  };
  return { card: n, log, state: st };
}

module.exports = { elapsedDays, answer, TYPE, QUEUE, DAY, readConfig, rawInterval, fuzzDelta, constrainedFuzzBounds, withReviewFuzz, minimumReviewFuzzInterval, stepsOf, nextStates };
