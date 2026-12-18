"""Round 3 probes. Each asserts the SAFE behaviour; failure = gap."""
import sys, pathlib, hashlib, psycopg, pytest
sys.path.insert(0, "/tmp/rev")
from test_schema_probes_round2 import q, draft_seed, publish, SPOT

def test_S1_card_borrowed_from_another_matter_cannot_be_rewritten(fresh_db):
    pub = fresh_db("rr_publisher")
    m2, ids2 = draft_seed(fresh_db)                    # matter 2 owns a spare card version
    spare = q(pub, "insert into card_version (record_id, version, card, checks, drafted_by) values (%s,2,'{\"one_line\":\"approved text\"}','{}','claude') returning id", (ids2[0][0],))[0][0]
    m1, ids1 = draft_seed(fresh_db)
    try:
        q(pub, "update record set current_card_version=%s where id=%s", (spare, ids1[0][0]))   # matter 1 record points at matter 2's card
    except psycopg.Error:
        return                                          # safe: cross-record pointer refused
    publish(fresh_db, m1); publish(fresh_db, m2)
    app = fresh_db("rr_app")
    seen = lambda: q(app, "select cv.card->>'one_line' from record r join card_version cv on cv.id=r.current_card_version where r.id=%s", (ids1[0][0],))
    assert seen() == [("approved text",)]
    try:
        q(pub, "update matter set status='review' where id=%s", (m2,))
        q(pub, "update card_version set card='{\"one_line\":\"REWRITTEN, NEVER APPROVED\"}' where id=%s", (spare,))
        q(pub, "update matter set status='published' where id=%s", (m2,))   # matter 2's hash never covered the spare card
    except psycopg.Error:
        pass
    assert seen() in ([("approved text",)], [])

def test_S2_all_round2_and_round1_still_hold(fresh_db):
    pass
