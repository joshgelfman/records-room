"""Probes from the independent review (2026-12-18), adopted. Each test asserts the safe behaviour."""
import hashlib, sys, pathlib
import psycopg, pytest
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))  # place in tests/ beside test_schema.py
from test_schema import q, seed_matter, MD5

def gates(fresh_db, m, spot='{"sampled":5,"right":5,"wrong":0,"missing":0}'):
    h = q(fresh_db(), "select matter_contents_hash(%s)", (m,))[0][0]
    q(fresh_db("rr_publisher"), "insert into conflict_check (matter_id, contents_hash, list_version, result) values (%s,%s,'v1','clear')", (m, h))
    q(fresh_db("rr_app"), "insert into approval (matter_id, contents_hash, approved_by, second_factor_at, spot_check) values (%s,%s,'josh',now(),%s)", (m, h, spot))

def app_sees(fresh_db, m):
    return q(fresh_db("rr_app"), "select count(*) from matter where id=%s", (m,))[0][0]

def test_P1_insert_as_published_bypasses_gate(fresh_db):
    with pytest.raises(psycopg.Error):
        q(fresh_db("rr_publisher"), "insert into matter (name, status) values ('sneak','published')")

def test_P2_empty_spot_check_refused(fresh_db):
    m = seed_matter(fresh_db())
    with pytest.raises(psycopg.Error):   # refused at the approval (006) or at the gate
        gates(fresh_db, m, spot='{}')
        q(fresh_db("rr_publisher"), "update matter set status='published' where id=%s", (m,))

def test_P2b_zero_right_refused(fresh_db):
    m = seed_matter(fresh_db())
    with pytest.raises(psycopg.Error):   # refused at the approval (006) or at the gate
        gates(fresh_db, m, spot='{"sampled":5,"right":0,"wrong":0,"missing":0}')
        q(fresh_db("rr_publisher"), "update matter set status='published' where id=%s", (m,))

def test_P3_record_added_after_publish_not_visible(fresh_db):
    m = seed_matter(fresh_db()); gates(fresh_db, m)
    pub = fresh_db("rr_publisher")
    q(pub, "update matter set status='published' where id=%s", (m,))
    before = q(fresh_db("rr_app"), "select count(*) from record where matter_id=%s", (m,))[0][0]
    try:
        q(pub, """insert into record (matter_id, official_ref, title, pages, sha256, md5, bytes, retrieved_at, method, bucket_object, generation, coverage, excuse)
              values (%s,'CFN late','unapproved',1,%s,%s,1,now(),'download','o',1,'excused','x')""", (m, "d"*64, MD5))
    except psycopg.Error:
        return
    after = q(fresh_db("rr_app"), "select count(*) from record where matter_id=%s", (m,))[0][0]
    assert after == before

def test_P4_card_body_frozen_after_publish(fresh_db):
    m = seed_matter(fresh_db()); gates(fresh_db, m)
    pub = fresh_db("rr_publisher")
    q(pub, "update matter set status='published' where id=%s", (m,))
    try:
        q(pub, "update card_version set card='{\"one_line\":\"rewritten after approval\"}' where record_id in (select id from record where matter_id=%s)", (m,))
    except psycopg.Error:
        return
    seen = q(fresh_db("rr_app"), "select count(*) from card_version cv join record r on r.id=cv.record_id where r.matter_id=%s and cv.card->>'one_line' like 'rewritten%%'", (m,))[0][0]
    assert seen == 0

def test_P4b_pointer_and_hash_fields_frozen_after_publish(fresh_db):
    m = seed_matter(fresh_db()); gates(fresh_db, m)
    pub = fresh_db("rr_publisher")
    q(pub, "update matter set status='published' where id=%s", (m,))
    with pytest.raises(psycopg.Error):
        q(pub, "update record set bucket_object='other-object', generation=999, md5=%s where matter_id=%s", ("c"*32, m))

def test_P5_publisher_cannot_self_approve_card(fresh_db):
    m = seed_matter(fresh_db(), n_cards=0)
    pub = fresh_db("rr_publisher")
    r = q(pub, """insert into record (matter_id, official_ref, title, pages, sha256, md5, bytes, retrieved_at, method, bucket_object, generation, coverage)
              values (%s,'CFN 1','t',1,%s,%s,1,now(),'download','o',1,'carded') returning id""", (m, "e"*64, MD5))[0][0]
    with pytest.raises(psycopg.Error):
        q(pub, "insert into card_version (record_id, version, card, checks, drafted_by, approved_by, approved_at) values (%s,1,'{}','{}','claude','josh',now())", (r,))

def test_P6_draft_citations_hidden_from_app(fresh_db):
    m = seed_matter(fresh_db())   # draft matter
    cv = q(fresh_db(), "select cv.id from card_version cv join record r on r.id=cv.record_id where r.matter_id=%s limit 1", (m,))[0][0]
    q(fresh_db(), "insert into citation (card_version_id, page, quote, verified) values (%s,1,'DRAFT SECRET QUOTE',true)", (cv,))
    assert q(fresh_db("rr_app"), "select count(*) from citation where quote like 'DRAFT SECRET%'")[0][0] == 0

def test_P6b_draft_record_links_hidden(fresh_db):
    m = seed_matter(fresh_db())
    rs = [r[0] for r in q(fresh_db(), "select id from record where matter_id=%s limit 2", (m,))]
    q(fresh_db(), "insert into record_link values (%s,%s,'cites')", (rs[0], rs[1]))
    assert q(fresh_db("rr_app"), "select count(*) from record_link where from_record=%s", (rs[0],))[0][0] == 0

def test_P7_app_cannot_unrevoke(fresh_db):
    pid = q(fresh_db(), "insert into person (email, role, invited_by, revoked_at) values (%s,'viewer','josh',now()) returning id", (hashlib.md5(b'x').hexdigest()+"@x.test",))[0][0]
    try:
        q(fresh_db("rr_app"), "update person set revoked_at = null where id=%s", (pid,))
    except psycopg.Error:
        return
    assert q(fresh_db(), "select revoked_at is not null from person where id=%s", (pid,))[0][0]

def test_P8_app_cannot_backdate_or_pick_seq(fresh_db):
    app = fresh_db("rr_app")
    with pytest.raises(psycopg.Error):
        q(app, "insert into access_log (seq, at, action, target) values (-5, '2020-01-01', 'download', 'backdated')")

def test_P8b_chain_distinguishes_field_positions(fresh_db):
    """The v2 row hash (schema/004) encodes nulls and positions, so moving a value between fields changes it."""
    a = q(fresh_db(), "select encode(digest(jsonb_build_array(2, 1, '', '2026-01-01'::timestamptz, null::uuid, 'search', 'x', null::text, null::inet, null::text, null::timestamptz)::text,'sha256'),'hex')")[0][0]
    b = q(fresh_db(), "select encode(digest(jsonb_build_array(2, 1, '', '2026-01-01'::timestamptz, null::uuid, 'search', null::text, 'x', null::inet, null::text, null::timestamptz)::text,'sha256'),'hex')")[0][0]
    assert a != b
    app = fresh_db("rr_app")
    q(app, "insert into access_log (action, target) values ('search', 'x')")
    seq, prev, at, row_hash = q(fresh_db(), "select seq, prev_hash, at, row_hash from access_log order by seq desc limit 1")[0]
    again = q(fresh_db(), "select encode(digest(jsonb_build_array(2, %s::bigint, %s::text, %s::timestamptz, null::uuid, 'search', 'x', null::text, "
                          "null::inet, null::text, null::timestamptz)::text,'sha256'),'hex')", (seq, prev, at))[0][0]
    assert again == row_hash          # a verifier can recompute it from the row

def test_P9_truncate_blocked(fresh_db):
    q(fresh_db("rr_app"), "insert into access_log (action) values ('sign_in')")
    with pytest.raises(psycopg.Error):
        q(fresh_db(), "truncate access_log")

def test_P10_publisher_cannot_flip_conflict_hit(fresh_db):
    m = seed_matter(fresh_db())
    h = q(fresh_db(), "select matter_contents_hash(%s)", (m,))[0][0]
    pub = fresh_db("rr_publisher")
    q(pub, "insert into conflict_check (matter_id, contents_hash, list_version, result) values (%s,%s,'v1','hit')", (m, h))
    with pytest.raises(psycopg.Error):
        q(pub, "update conflict_check set result='clear' where matter_id=%s", (m,))

def test_P11_hit_blocks_even_if_clear_row_exists(fresh_db):
    m = seed_matter(fresh_db()); gates(fresh_db, m)
    h = q(fresh_db(), "select matter_contents_hash(%s)", (m,))[0][0]
    pub = fresh_db("rr_publisher")
    q(pub, "insert into conflict_check (matter_id, contents_hash, list_version, result) values (%s,%s,'v2','hit')", (m, h))
    with pytest.raises(psycopg.Error):
        q(pub, "update matter set status='published' where id=%s", (m,))

def test_P12_parcel_change_after_check_invalidates(fresh_db):
    m = seed_matter(fresh_db()); gates(fresh_db, m)
    pub = fresh_db("rr_publisher")
    q(pub, "update matter set parcel_ids='{51-40-15-01-0010}', address='conflicted site' where id=%s", (m,))
    with pytest.raises(psycopg.Error):
        q(pub, "update matter set status='published' where id=%s", (m,))

def test_P13_app_cannot_read_draft_page_text_via_function(fresh_db):
    # rr_app/public execute on matter_contents_hash: does it reveal draft matters' existence?
    m = seed_matter(fresh_db())
    empty = hashlib.sha256(b"").hexdigest()
    assert q(fresh_db("rr_app"), "select matter_contents_hash(%s)", (m,))[0][0] == empty

def test_P14_publisher_cannot_edit_person_or_log(fresh_db):
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        q(fresh_db("rr_publisher"), "select * from access_log")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        q(fresh_db("rr_publisher"), "insert into person (email, role, invited_by) values ('a@b.c','viewer','x')")

def test_P15_app_can_create_objects(fresh_db):
    with pytest.raises(psycopg.Error):
        q(fresh_db("rr_app"), "create table public.x (a int)")

def test_P16_approval_requires_known_shape(fresh_db):
    m = seed_matter(fresh_db())
    with pytest.raises(psycopg.Error):
        q(fresh_db("rr_app"), "insert into approval (matter_id, contents_hash, approved_by, second_factor_at, spot_check) values (%s,'h','anyone',now() - interval '10 years','{}')", (m,))
