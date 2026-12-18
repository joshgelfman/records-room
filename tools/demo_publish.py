"""DEMO ONLY: publish a loaded binder in a fictional firm's local stack.

The real path is Josh approving in the portal after a second-factor check, with his own spot check of
max(5, 10%) cards (Phase 2). This script stands in for that so a demo room can be opened. It writes
'demo seed, not a review' into every approval it makes, and it refuses to run on any stack that isn't
local or isn't on the fictional-firm list.

    python3 tools/demo_publish.py --home ~/rr-stacks --slug bobs-development
"""
import argparse
import json
import math
import pathlib
import sys
from urllib.parse import urlparse

import psycopg

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from local_stack import load  # noqa: E402

FICTIONAL = {"bobs-development", "canary-llp", "canary-two", "wudya-trius-sun"}
SEED = "demo seed, not a review"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--home", required=True)
    ap.add_argument("--slug", required=True)
    a = ap.parse_args()
    if a.slug not in FICTIONAL:
        sys.exit(f"{a.slug} is not a fictional demo firm; real firms are published by Josh in the portal")
    s = load(a.home, a.slug)
    pub, app = s["db_url"]["publisher"], s["db_url"]["app"]
    if {urlparse(pub).hostname, urlparse(app).hostname} - {"localhost", "127.0.0.1"}:
        sys.exit("demo_publish only runs against local stacks")
    # Same grants as the real path: the publisher marks cards and moves the matter; the approval row is
    # written through the portal's role (in the real portal, only after Josh's second factor).
    with psycopg.connect(pub, autocommit=False) as c, psycopg.connect(app, autocommit=True) as ac:
        if c.execute("select firm_slug from stack_identity").fetchone()[0] != a.slug:
            sys.exit("stack identity mismatch")
        for (mid,) in c.execute("select id from matter where status = 'review'").fetchall():
            c.execute("update card_version cv set approved_by = %s, approved_at = now() from record r "
                      "where r.current_card_version = cv.id and r.matter_id = %s and cv.approved_at is null", (SEED, mid))
            h = c.execute("select matter_contents_hash(%s)", (mid,)).fetchone()[0]
            n = c.execute("select count(*) from record where matter_id = %s and coverage = 'carded'", (mid,)).fetchone()[0]
            need = min(n, max(5, math.ceil(n * 0.10)))
            c.execute("insert into conflict_check (matter_id, contents_hash, list_version, result) values (%s,%s,%s,'clear')",
                      (mid, h, "demo: fictional firm, empty deny list"))
            c.commit()
            ac.execute("insert into approval (matter_id, contents_hash, approved_by, second_factor_at, spot_check) "
                       "values (%s,%s,%s,now(),%s)",
                       (mid, h, SEED, json.dumps({"sampled": need, "right": need, "wrong": 0, "missing": 0, "kind": SEED})))
            c.execute("update matter set status = 'published', published_by = %s where id = %s", (SEED, mid))
            c.commit()
            print(f"published {mid} ({n} carded, seeded spot check of {need})")


if __name__ == "__main__":
    main()
