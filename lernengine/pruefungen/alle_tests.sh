#!/bin/bash
# Führt alle Prüfungen der Lern-Engine aus. Braucht Python mit Anki (nur für den Vergleich) und Node.
set -e
PY=${PY:-/tmp/venv/bin/python}; T=$(mktemp -d); cd "$(dirname "$0")/.."
for seed in 7 21 33; do "$PY" sim/simulate.py "$T/sim$seed" 150 $seed >/dev/null; done
"$PY" /tmp/le/optimize.py "$T/sim33" >/dev/null 2>&1 || true
"$PY" tests/test_migration.py "$T/sim7" "$T/sim21" "$T/sim33" | tail -1
for seed in 7 21 33; do for m in "" --mischen; do
  "$PY" tests/dump_anki_states.py "$T/sim$seed" "$T/s.json" $m >/dev/null
  node tests/compare_states.js "$T/s.json" | node -e 'let s="";process.stdin.on("data",d=>s+=d).on("end",()=>{const r=JSON.parse(s);console.log("Zustände",r.ok+"/"+r.checks);if(r.ok!==r.checks)process.exit(1)})'
done; "$PY" tests/dump_answers.py "$T/sim$seed" "$T/a.json" 2000 >/dev/null
  node tests/compare_answers.js "$T/a.json" | node -e 'let s="";process.stdin.on("data",d=>s+=d).on("end",()=>{const r=JSON.parse(s);console.log("Antworten",r.gleich+"/"+r.antworten);if(r.gleich!==r.antworten)process.exit(1)})'
done
echo "ALLE PRÜFUNGEN BESTANDEN"
