#!/bin/bash
# Stand up the demo room on this Mac: Bob's Development Service with the Wawa binder (fictional firm, real
# public records). Everything stays on this machine, listening on 127.0.0.1 only.
#   tools/demo_on_this_mac.sh /path/to/wawa-demo-data.tgz
# Needs: python3, PostgreSQL 16 (brew install postgresql@16). Re-running starts the existing room.
set -euo pipefail
cd "$(dirname "$0")/.."
DATA=${1:?path to wawa-demo-data.tgz}
H=${RR_HOME:-$HOME/Projects/jg-ventures/records-room/stacks}
SLUG=bobs-development
mkdir -p "$H"

[ -d .venv ] || python3 -m venv .venv
.venv/bin/pip install -q -r requirements.txt "qrcode[pil]"
PY=.venv/bin/python

if [ ! -f "$H/$SLUG/secrets.json" ]; then
  WORK=$(mktemp -d); tar xzf "$DATA" -C "$WORK"
  $PY tools/local_stack.py create --home "$H" --slug $SLUG --name "Bob's Development Service" --port 55511 \
     --person bob@bobsdev.test:firm_admin --person guest@bobsdev.test:viewer >/dev/null
  $PY tools/load_room.py --home "$H" --slug $SLUG --room "$WORK/wawa/room.json" --cards "$WORK/wawa/cards" \
     --pages "$WORK/wawa/pages" --ocr "$WORK/wawa/ocr" --matter-name "Wawa, 7140 Pines Boulevard" \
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
$PY tools/local_stack.py start --home "$H" --slug $SLUG --web-port 8511
echo "Open http://127.0.0.1:8511 and sign in as bob@bobsdev.test with the code from your authenticator app."
