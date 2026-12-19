#!/bin/bash
# Stand up the demo room on this Mac: Bob's Development Service with the Wawa binder (fictional firm, real
# public records). Everything stays on this machine, listening on 127.0.0.1 only.
#   tools/demo_on_this_mac.sh /path/to/wawa-demo-data.tgz
# Needs: python3, PostgreSQL 16 (brew install postgresql@16). Re-running starts the existing room.
set -euo pipefail
cd "$(dirname "$0")/.."
DATA=${1:?path to wawa-demo-data.tgz}
# Postgres refuses to start without a locale when the shell has none (seen on the mini).
if [ -z "${LC_ALL:-}" ]; then
  if locale -a 2>/dev/null | grep -qi '^en_US\.utf-\?8$'; then export LC_ALL=en_US.UTF-8; else export LC_ALL=C.UTF-8; fi
fi
export LANG=${LANG:-$LC_ALL}
# The room holds passwords and authenticator seeds, so it lives outside every git folder.
if [ -z "${RR_HOME:-}" ]; then
  if [ -d /Volumes/JG-Fast/data ]; then H=/Volumes/JG-Fast/data/records-room/stacks; else H=$HOME/.records-room/stacks; fi
else H=$RR_HOME; fi
SLUG=bobs-development
mkdir -p "$H"
if git -C "$H" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  echo "refusing: $H is inside a git folder, and the room's secrets would be committed. Set RR_HOME elsewhere." >&2; exit 1
fi

[ -d .venv ] || python3 -m venv .venv
.venv/bin/pip install -q -r requirements.txt "qrcode[pil]"
PY=.venv/bin/python

if [ ! -f "$H/$SLUG/secrets.json" ]; then
  WORK=$(mktemp -d); tar xzf "$DATA" -C "$WORK"
  $PY tools/local_stack.py create --home "$H" --slug $SLUG --name "Bob's Development Service" --port "${RR_DB_PORT:-55511}" \
     --person bob@bobsdev.test:firm_admin --person guest@bobsdev.test:viewer >/dev/null
  $PY demo/wawa_binder.py ${RR_BINDER_EXTRA:-} > "$WORK/binder.json"   # RR_BINDER_EXTRA: maps + review JSON     # current template: findings up front, records behind tabs
  EXTRA=(); [ -n "${RR_ORIGINALS:-}" ] && EXTRA=(--originals "$RR_ORIGINALS")   # folder of the original PDFs, if on this Mac
  $PY tools/load_room.py --home "$H" --slug $SLUG --room "$WORK/wawa/room.json" --cards "$WORK/wawa/cards" \
     --pages "$WORK/wawa/pages" --ocr "$WORK/wawa/ocr" --matter-name "Wawa, 7140 Pines Boulevard" \
     --binder "$WORK/binder.json" ${EXTRA[@]+"${EXTRA[@]}"} \
     --source "Broward County Clerk of Courts, Official Records" --method "official records download" >/dev/null
  $PY tools/demo_publish.py --home "$H" --slug $SLUG
  rm -rf "$WORK"
  $PY - "$H/$SLUG" <<'PYEOF'
import json, pathlib, sys, qrcode
d = pathlib.Path(sys.argv[1]); s = json.loads((d / "secrets.json").read_text())
for email, p in s["people"].items():
    out = d / f"authenticator-{email.split('@')[0]}.png"
    qrcode.make(p["otpauth"]).save(out); out.chmod(0o600)
    print(f"scan {out} with your authenticator app to sign in as {email}")
PYEOF
fi
$PY tools/local_stack.py start --home "$H" --slug $SLUG --web-port "${RR_WEB_PORT:-8511}"
echo "Open http://127.0.0.1:${RR_WEB_PORT:-8511} and sign in as bob@bobsdev.test with the code from your authenticator app."
