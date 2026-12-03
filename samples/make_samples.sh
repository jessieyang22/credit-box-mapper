#!/bin/sh
# Regenerates samples/example_matches.txt and samples/drift_report.md from data/processed.
cd "$(dirname "$0")/.."
PY=${PY:-.venv/bin/python}
: > samples/example_matches.txt
run() { echo "\$ python -m cbm match $*" >> samples/example_matches.txt; $PY -m cbm match "$@" >> samples/example_matches.txt; echo >> samples/example_matches.txt; }
run --type cre_bridge --size 25e6 --property multifamily --state CA
run --type cre_refi --size 80e6 --property office --state NY
run --type venture_debt --size 15e6 --industry software --spread 700
run --type corporate_growth --size 40e6 --industry healthcare --spread 550
$PY -m cbm drift --out samples/drift_report.md
