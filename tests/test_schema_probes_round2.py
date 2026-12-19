"""Round 2 probes. Each asserts the SAFE behaviour; failure = gap."""
import sys, hashlib, psycopg, pytest
import pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))  # place in tests/
from test_schema import q, seed_matter, MD5
SPOT='{"sampled":5,"right":5,"wrong":0,"missing":0}'
def publish(fresh_db, m):
    h = q(fresh_db(), "select matter_contents_hash(%s)", (m,))[0][0]
    q(fresh_db("rr_publisher"), "insert into conflict_check (matter_id, contents_hash, list_version, result) values (%s,%s,'v1','clear')", (m, h))
    q(fresh_db("rr_app"), "insert into approval (matter_id, contents_hash, approved_by, second_factor_at, spot_check) values (%s,%s,'josh',now(),%s)", (m, h, SPOT))
    q(fresh_db("rr_publisher"), "update matter set status='published' where id=%s", (m,))
def draft_seed(fresh_db, n=6):
    pub = fresh_db("rr_publisher")
    m = q(pub, "insert into matter (name) values ('D') returning id")[0][0]
    ids=[]
    for i in range(n):
        r = q(pub, """insert into record (matter_id, official_ref, title, pages, sha256, md5, bytes, retrieved_at, method, bucket_object, generation, coverage)
              values (%s,%s,'t',2,%s,%s,10,now(),'download','o',1,'carded') returning id""", (m, f"CFN {i}", hashlib.sha256(f"{m}{i}".encode()).hexdigest(), MD5))[0][0]
        cv = q(pub, "insert into card_version (record_id, version, card, checks, drafted_by) values (%s,1,'{\"one_line\":\"orig\"}','{}','claude') returning id", (r,))[0][0]
        q(pub, "update record set current_card_version=%s where id=%s", (cv, r))
        q(pub, "insert into page_view (record_id,page,bucket_object,generation,sha256,derived_from,method) values (%s,1,'p',1,%s,%s,'m')", (r,'a'*64,'b'*64))
        q(pub, "insert into page_text (record_id,page,body) values (%s,1,'hello words')", (r,))
        q(pub, "insert into citation (card_version_id,page,quote,verified) values (%s,1,'hello',true)", (cv,))
        ids.append((r,cv))
    return m, ids

def test_R1_card_cannot_be_moved_off_published_record(fresh_db):
    m, ids = draft_seed(fresh_db); publish(fresh_db, m)
    d, dids = draft_seed(fresh_db)
    with pytest.raises(psycopg.Error):
        q(fresh_db("rr_publisher"), "update card_version set record_id=%s, version=99 where id=%s", (dids[0][0], ids[0][1]))
def test_R2_pages_cannot_be_moved_off_published_record(fresh_db):
    m, ids = draft_seed(fresh_db); publish(fresh_db, m)
    d, dids = draft_seed(fresh_db)
    with pytest.raises(psycopg.Error):
        q(fresh_db("rr_publisher"), "update page_view set record_id=%s, page=77 where record_id=%s", (dids[0][0], ids[0][0]))
def test_R2b_text_cannot_be_moved_off_published_record(fresh_db):
    m, ids = draft_seed(fresh_db); publish(fresh_db, m)
    d, dids = draft_seed(fresh_db)
    with pytest.raises(psycopg.Error):
        q(fresh_db("rr_publisher"), "update page_text set record_id=%s, page=77 where record_id=%s", (dids[0][0], ids[0][0]))
def test_R2c_citation_cannot_be_moved_off(fresh_db):
    m, ids = draft_seed(fresh_db); publish(fresh_db, m)
    d, dids = draft_seed(fresh_db)
    with pytest.raises(psycopg.Error):
        q(fresh_db("rr_publisher"), "update citation set card_version_id=%s where card_version_id=%s", (dids[0][1], ids[0][1]))
def _approved_then(fresh_db, sql_fn):
    m, ids = draft_seed(fresh_db)
    h = q(fresh_db(), "select matter_contents_hash(%s)", (m,))[0][0]
    q(fresh_db("rr_publisher"), "insert into conflict_check (matter_id, contents_hash, list_version, result) values (%s,%s,'v1','clear')", (m, h))
    q(fresh_db("rr_app"), "insert into approval (matter_id, contents_hash, approved_by, second_factor_at, spot_check) values (%s,%s,'josh',now(),%s)", (m, h, SPOT))
    sql_fn(m, ids)
    with pytest.raises(psycopg.Error):
        q(fresh_db("rr_publisher"), "update matter set status='published' where id=%s", (m,))
def test_R3_title_change_after_approval_blocks(fresh_db):
    _approved_then(fresh_db, lambda m, ids: q(fresh_db("rr_publisher"), "update record set title='CHANGED TITLE' where matter_id=%s", (m,)))
def test_R3b_custody_facts_change_after_approval_blocks(fresh_db):
    _approved_then(fresh_db, lambda m, ids: q(fresh_db("rr_publisher"), "update record set source_url='elsewhere', method='other', retrieved_at='2001-01-01', recorded_date='1999-01-01' where matter_id=%s", (m,)))
def test_R3c_page_text_change_after_approval_blocks(fresh_db):
    _approved_then(fresh_db, lambda m, ids: q(fresh_db("rr_publisher"), "update page_text set body='different searchable words' where record_id=%s", (ids[0][0],)))
def test_R3d_page_view_derived_from_change_blocks(fresh_db):
    _approved_then(fresh_db, lambda m, ids: q(fresh_db("rr_publisher"), "update page_view set derived_from=%s where record_id=%s", ('c'*64, ids[0][0])))
def test_R4_app_cannot_forge_sessions_past_12h_or_reopen(fresh_db):
    p = q(fresh_db(), "insert into person (email, role, invited_by) values (%s,'viewer','x') returning id", (hashlib.md5(b'r4').hexdigest()+"@x.test",))[0][0]
    app = fresh_db("rr_app")
    q(app, "insert into portal_session (token_sha256, person_id, expires_at) values (%s,%s, now()+interval '10 years')", ('a'*64, p))
    assert q(fresh_db(), "select expires_at < now()+interval '13 hours' from portal_session where token_sha256=%s", ('a'*64,))[0][0]
    q(app, "update portal_session set ended_at=now(), ended_why='sign_out' where token_sha256=%s", ('a'*64,))
    with pytest.raises(psycopg.Error):
        q(app, "update portal_session set ended_at=null where token_sha256=%s", ('a'*64,))
def test_R5_app_cannot_erase_signin_attempts(fresh_db):
    with pytest.raises(psycopg.Error):
        q(fresh_db("rr_app"), "delete from signin_attempt")
def test_R6_publisher_cannot_read_sessions_or_factors(fresh_db):
    for t in ("portal_session","person_factor","signin_attempt"):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            q(fresh_db("rr_publisher"), f"select * from {t}")
def test_R7_publisher_alone_cannot_publish(fresh_db):
    m, ids = draft_seed(fresh_db)
    h = q(fresh_db(), "select matter_contents_hash(%s)", (m,))[0][0]
    pub = fresh_db("rr_publisher")
    q(pub, "insert into conflict_check (matter_id, contents_hash, list_version, result) values (%s,%s,'v1','clear')", (m, h))
    with pytest.raises(psycopg.Error):
        q(pub, "update matter set status='published' where id=%s", (m,))
def test_R8_withdraw_republish_needs_fresh_approval_if_changed(fresh_db):
    m, ids = draft_seed(fresh_db); publish(fresh_db, m)
    pub = fresh_db("rr_publisher")
    q(pub, "update matter set status='review' where id=%s", (m,))
    q(pub, "update card_version set card='{\"one_line\":\"changed\"}' where id=%s", (ids[0][1],))
    with pytest.raises(psycopg.Error):
        q(pub, "update matter set status='published' where id=%s", (m,))
def test_R9_card_edit_after_gate_stamp_clears_or_blocks(fresh_db):
    # after withdraw, cards keep approved_at; app must not see changed-but-stamped cards (matter not published => hidden)
    m, ids = draft_seed(fresh_db); publish(fresh_db, m)
    pub = fresh_db("rr_publisher")
    q(pub, "update matter set status='withdrawn' where id=%s", (m,))
    assert q(fresh_db("rr_app"), "select count(*) from card_version where id=%s", (ids[0][1],))[0][0] == 0
