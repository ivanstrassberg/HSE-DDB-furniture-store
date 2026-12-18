#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
mode="${1:-start}"
case "$mode" in
  start|stop|test|ui) ;;
  *) echo "bash forma.sh start | stop | test | ui"; exit 2 ;;
esac
if [[ -z "${PGBIN:-}" ]]; then
  if command -v brew >/dev/null; then
    prefix="$(brew --prefix postgresql@16 2>/dev/null || true)"
    if [[ -x "$prefix/bin/initdb" ]]; then export PGBIN="$prefix/bin"; fi
  fi
  if [[ -z "${PGBIN:-}" && -x /usr/lib/postgresql/16/bin/initdb ]]; then export PGBIN=/usr/lib/postgresql/16/bin; fi
  if [[ -z "${PGBIN:-}" ]] && command -v initdb >/dev/null; then export PGBIN="$(dirname "$(command -v initdb)")"; fi
fi
if [[ -z "${PGBIN:-}" || ! -x "$PGBIN/pg_ctl" || ! -x "$PGBIN/initdb" ]]; then
  echo 'Set PGBIN to the PostgreSQL 16 bin directory (including initdb and pg_ctl).'; exit 2
fi
if [[ "$(id -u)" == 0 ]]; then echo "Run as a regular user. PostgreSQL rejects root."; exit 2; fi
if [[ ! -x .venv/bin/python ]]; then
  py="${PYTHON:-python3}"
  if [[ -z "${PYTHON:-}" ]] && command -v python3.12 >/dev/null; then py=python3.12; fi
  "$py" -c 'import sys; sys.exit(0 if sys.version_info>=(3,11) else "Install Python 3.11 or newer.")'
  "$py" -m venv .venv
fi
py=.venv/bin/python
if [[ "$mode" == stop ]]; then exec "$py" local.py stop; fi
if [[ ! -f .venv/.forma-ready ]] || ! cmp -s requirements.txt .venv/.forma-ready; then
  "$py" -m pip install -r requirements.txt
  cp requirements.txt .venv/.forma-ready
fi
case "$mode" in
  start)
    "$py" local.py start
    echo "Store http://127.0.0.1:8000/ | Dashboard http://127.0.0.1:8000/demo"
    exec "$py" launch.py ;;
  test) exec "$py" run_tests.py ;;
  ui)
    if ! "$py" -c 'import playwright' 2>/dev/null; then "$py" -m pip install 'playwright>=1.48,<2'; fi
    if [[ -z "${CHROMIUM:-}" ]]; then "$py" -m playwright install chromium; fi
    exec "$py" run_tests.py --ui ;;
esac
