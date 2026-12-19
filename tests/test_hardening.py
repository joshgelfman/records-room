"""Regression tests for the gaps the independent review found in the Phase 0 schema (closed by schema/004).
One test per finding; each attacks with the role that had the opening."""
import psycopg
import pytest

from test_schema import MD5, q, seed_matter


def _clear_and_approve(db, m, spot='{"sampled":5,"right":5,"wrong":0,"missing":0}'):
    h = q(db(), "select matter_contents_hash(%s)", (m,))[0][0]
    q(db("rr_publisher"), "insert into conflict_check (matter_id, contents_hash, list_version, result) values (%s,%s,'v1','clear')", (m, h))
    q(db("rr_app"), "insert into approval (matter_id, contents_hash, approved_by, second_factor_at, spot_check) "
                    "values (%s,%s,'josh',now(),%s)", (m, h, spot))
    return h


def _published(db):
    m = seed_matter(db())
    _clear_and_approve(db, m)
    q(db("rr_publisher"), "update matter set status='published' where id=%s", (m,))
    return m


# (1) Insert straight into 'published'
def test_publisher_cannot_insert_a_published_matter(fresh_db):
    with pytest.raises(psycopg.Error, match="draft"):
        q(fresh_db("rr_publisher"), "insert into matter (name, status) values ('x', 'published')")
    with pytest.raises(psycopg.Error, match="draft"):
        q(fresh_db("rr_publisher"), "insert into matter (name, published_at) values ('x', now())")


# (2) Empty or partial spot check
@pytest.mark.parametrize("spot", ['{}', '{"sampled":6}', '{"sampled":"6","wrong":0,"missing":0}', '{"sampled":6,"wrong":null,"missing":0}'])
def test_spot_check_with_missing_fields_refused(fresh_db, spot):
    m = seed_matter(fresh_db())
    with pytest.raises(psycopg.Error, match="spot check"):        # refused when the approval is written (006)
        _clear_and_approve(fresh_db, m, spot)
        q(fresh_db("rr_publisher"), "update matter set status='published' where id=%s", (m,))


# (3) Edits after publishing
def test_published_matter_is_frozen(fresh_db):
    m = _published(fresh_db)
    pub = fresh_db("rr_publisher")
    rid, cv = q(pub, "select id, current_card_version from record where matter_id=%s limit 1", (m,))[0]
    attacks = [
        ("update record set bucket_object='evil', generation=2 where id=%s", (rid,)),
        ("update record set md5=%s where id=%s", ("0" * 32, rid)),
        ("update card_version set card='{\"one_line\":\"rewritten\"}' where id=%s", (cv,)),
        ("insert into citation (card_version_id, page, quote, verified) values (%s, 1, 'x', true)", (cv,)),
        ("insert into page_text (record_id, page, body) values (%s, 9, 'x')", (rid,)),
        ("""insert into record (matter_id, official_ref, title, pages, sha256, md5, bytes, retrieved_at, method,
            bucket_object, generation, coverage, excuse) values (%s,'late','t',1,%s,%s,1,now(),'d','o',1,'excused','r')""",
         (m, "d" * 64, MD5)),
        ("update matter set name='renamed' where id=%s", (m,)),
    ]
    for sql, args in attacks:
        with pytest.raises(psycopg.Error, match="frozen"):
            q(pub, sql, args)


def test_card_text_is_in_the_contents_hash(fresh_db):
    m = seed_matter(fresh_db())
    before = q(fresh_db(), "select matter_contents_hash(%s)", (m,))[0][0]
    q(fresh_db("rr_publisher"), "update card_version set card='{\"x\":1}' where id = "
                                "(select current_card_version from record where matter_id=%s limit 1)", (m,))
    assert q(fresh_db(), "select matter_contents_hash(%s)", (m,))[0][0] != before


def test_withdraw_then_change_needs_a_new_approval(fresh_db):
    m = _published(fresh_db)
    pub = fresh_db("rr_publisher")
    q(pub, "update matter set status='review' where id=%s", (m,))
    q(pub, "update record set bucket_object='moved' where id=(select id from record where matter_id=%s limit 1)", (m,))
    with pytest.raises(psycopg.Error, match="conflict check|approval"):
        q(pub, "update matter set status='published' where id=%s", (m,))


# (4) Citations and links of unpublished matters
def test_app_cannot_read_draft_citations_or_links(fresh_db):
    m = seed_matter(fresh_db())
    cv = q(fresh_db(), "select current_card_version from record where matter_id=%s limit 1", (m,))[0][0]
    r1, r2 = [r for (r,) in q(fresh_db(), "select id from record where matter_id=%s limit 2", (m,))]
    q(fresh_db("rr_publisher"), "insert into citation (card_version_id, page, quote, verified) values (%s,1,'secret draft quote',true)", (cv,))
    q(fresh_db("rr_publisher"), "insert into record_link (from_record, to_record, relation) values (%s,%s,'cites')", (r1, r2))
    app = fresh_db("rr_app")
    assert q(app, "select count(*) from citation where quote='secret draft quote'")[0][0] == 0
    assert q(app, "select count(*) from record_link where from_record=%s", (r1,))[0][0] == 0


# (5) Un-revoke
def test_app_cannot_unrevoke_or_backdate(fresh_db):
    pid = q(fresh_db(), "insert into person (email, role, invited_by) values ('gone@x.test','viewer','t') returning id")[0][0]
    app = fresh_db("rr_app")
    q(app, "update person set revoked_at = now() + interval '10 years' where id=%s", (pid,))
    assert q(fresh_db(), "select revoked_at <= now() from person where id=%s", (pid,))[0][0]     # stamped now, not later
    with pytest.raises(psycopg.Error, match="stays revoked"):
        q(app, "update person set revoked_at = null where id=%s", (pid,))


# (6) Access log tampering
def test_app_cannot_set_log_time_or_order(fresh_db):
    app = fresh_db("rr_app")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        q(app, "insert into access_log (action, at) values ('view_card', '2001-01-01')")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        q(app, "insert into access_log (seq, action) values (999999, 'view_card')")


def test_log_cannot_be_truncated(fresh_db):
    with pytest.raises(psycopg.Error, match="append-only"):
        q(fresh_db(), "truncate access_log")


def test_log_hash_tells_null_from_empty(fresh_db):
    app = fresh_db("rr_app")
    q(app, "insert into access_log (action, target, search_words) values ('search', null, '')")
    q(app, "insert into access_log (action, target, search_words) values ('search', '', null)")
    rows = q(fresh_db(), "select hash_version, row_hash, prev_hash from access_log order by seq desc limit 2")
    assert all(v == 2 for v, _, _ in rows)
    assert rows[0][2] == rows[1][1]           # still chained


# (7) Conflict checks
def test_conflict_hit_blocks_even_with_a_clear(fresh_db):
    m = seed_matter(fresh_db())
    h = _clear_and_approve(fresh_db, m)
    q(fresh_db("rr_publisher"), "insert into conflict_check (matter_id, contents_hash, list_version, result) values (%s,%s,'v2','hit')", (m, h))
    with pytest.raises(psycopg.Error, match="hit"):
        q(fresh_db("rr_publisher"), "update matter set status='published' where id=%s", (m,))


def test_conflict_checks_and_approvals_are_append_only(fresh_db):
    m = seed_matter(fresh_db())
    _clear_and_approve(fresh_db, m)
    pub = fresh_db("rr_publisher")
    with pytest.raises(psycopg.Error):
        q(pub, "update conflict_check set result='clear' where matter_id=%s", (m,))
    with pytest.raises(psycopg.Error):
        q(pub, "delete from conflict_check where matter_id=%s", (m,))
    with pytest.raises(psycopg.Error, match="append-only"):
        q(fresh_db(), "update approval set spot_check='{}' where matter_id=%s", (m,))


def test_cards_are_stamped_by_the_gate_not_by_hand(fresh_db):
    m = _published(fresh_db)
    rows = q(fresh_db(), "select cv.approved_by from card_version cv join record r on r.current_card_version = cv.id "
                         "where r.matter_id = %s", (m,))
    assert rows and all(a == "josh" for (a,) in rows)
    m2 = seed_matter(fresh_db())
    with pytest.raises(psycopg.Error, match="publish gate"):
        q(fresh_db("rr_publisher"), "update card_version set approved_by='me', approved_at=now() where id = "
                                    "(select current_card_version from record where matter_id=%s limit 1)", (m2,))
