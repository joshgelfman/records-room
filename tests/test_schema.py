"""Database-level rules that hold whatever the app does. These run against a throwaway Postgres."""
import hashlib, uuid
import psycopg, pytest

SHA = "a" * 64
MD5 = "b" * 32


def q(url, sql, params=None):
    with psycopg.connect(url, autocommit=True) as c:
        cur = c.execute(sql, params)
        return cur.fetchall() if cur.description else None


def seed_matter(url, n_cards=6):
    m = q(url, "insert into matter (name) values ('Demo') returning id")[0][0]
    for i in range(n_cards):
        r = q(url, """insert into record (matter_id, official_ref, title, pages, sha256, md5, bytes,
                     retrieved_at, method, bucket_object, generation, coverage)
                     values (%s, %s, 't', 2, %s, %s, 10, now(), 'download', 'o', 1, 'carded') returning id""",
              (m, f"CFN {i}", hashlib.sha256(str(i).encode()).hexdigest(), MD5))[0][0]
        cv = q(url, "insert into card_version (record_id, version, card, checks, drafted_by, approved_by, approved_at) "
                    "values (%s, 1, '{}', '{}', 'claude', 'josh', now()) returning id", (r,))[0][0]
        q(url, "update record set current_card_version = %s where id = %s", (cv, r))
    return m


def test_roles_cannot_bypass_rls(fresh_db):
    rows = q(fresh_db(), "select rolname, rolsuper, rolbypassrls from pg_roles where rolname like 'rr_%'")
    assert rows and all(not s and not b for _, s, b in rows), rows


def test_rls_forced_on_content_tables(fresh_db):
    rows = q(fresh_db(), "select relname, relforcerowsecurity from pg_class where relname in "
                         "('matter','record','card_version','page_text','page_view')")
    assert len(rows) == 5 and all(f for _, f in rows), rows


def test_no_rls_skipping_objects(fresh_db):
    """Schema lint: no materialized views, no SECURITY DEFINER functions, no views without security_invoker."""
    assert q(fresh_db(), "select matviewname from pg_matviews where schemaname='public'") == []
    assert q(fresh_db(), "select proname from pg_proc p join pg_namespace n on n.oid=p.pronamespace "
                         "where n.nspname='public' and p.prosecdef") == []
    views = q(fresh_db(), "select c.relname from pg_class c join pg_namespace n on n.oid=c.relnamespace "
                          "where n.nspname='public' and c.relkind='v' "
                          "and not coalesce(c.reloptions @> array['security_invoker=true'], false)")
    assert views == []


def test_app_cannot_write_content(fresh_db):
    m = seed_matter(fresh_db())
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        q(fresh_db("rr_app"), "update matter set status='published' where id=%s", (m,))
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        q(fresh_db("rr_app"), "insert into matter (name) values ('x')")


def test_app_sees_only_published(fresh_db):
    seed_matter(fresh_db())
    assert q(fresh_db("rr_app"), "select count(*) from matter where status <> 'published'")[0][0] == 0
    assert q(fresh_db("rr_app"), "select count(*) from record r join matter m on m.id=r.matter_id "
                                 "where m.status <> 'published'")[0][0] == 0


def test_access_log_append_only_and_chained(fresh_db):
    app = fresh_db("rr_app")
    q(app, "insert into access_log (action, target) values ('view_card', 'r1')")
    q(app, "insert into access_log (action, target) values ('download', 'r1')")
    rows = q(fresh_db(), "select prev_hash, row_hash from access_log order by seq")
    assert rows[1][0] == rows[0][1] and rows[0][1]
    with pytest.raises(psycopg.Error):
        q(fresh_db(), "update access_log set target='x'")        # even the owner can't edit
    with pytest.raises(psycopg.Error):
        q(fresh_db(), "delete from access_log")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        q(fresh_db("rr_publisher"), "insert into access_log (action) values ('download')")


def test_publisher_cannot_approve(fresh_db):
    m = seed_matter(fresh_db())
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        q(fresh_db("rr_publisher"), "insert into approval (matter_id, contents_hash, approved_by, second_factor_at, spot_check) "
                                    "values (%s, 'h', 'josh', now(), '{}')", (m,))


def _publish(url, m):
    q(url, "update matter set status='published' where id=%s", (m,))


def test_publish_refused_without_conflict_check(fresh_db):
    m = seed_matter(fresh_db())
    with pytest.raises(psycopg.Error, match="conflict check"):
        _publish(fresh_db("rr_publisher"), m)


def test_publish_refused_without_approval(fresh_db):
    m = seed_matter(fresh_db())
    h = q(fresh_db(), "select matter_contents_hash(%s)", (m,))[0][0]
    q(fresh_db("rr_publisher"), "insert into conflict_check (matter_id, contents_hash, list_version, result) values (%s,%s,'v1','clear')", (m, h))
    with pytest.raises(psycopg.Error, match="approval"):
        _publish(fresh_db("rr_publisher"), m)


def test_publish_refused_on_thin_spot_check(fresh_db):
    m = seed_matter(fresh_db(), n_cards=60)       # needs max(5, 10%) = 6
    h = q(fresh_db(), "select matter_contents_hash(%s)", (m,))[0][0]
    q(fresh_db("rr_publisher"), "insert into conflict_check (matter_id, contents_hash, list_version, result) values (%s,%s,'v1','clear')", (m, h))
    q(fresh_db("rr_app"), "insert into approval (matter_id, contents_hash, approved_by, second_factor_at, spot_check) "
                          "values (%s,%s,'josh',now(),'{\"sampled\":5,\"right\":5,\"wrong\":0,\"missing\":0}')", (m, h))
    with pytest.raises(psycopg.Error, match="spot check"):
        _publish(fresh_db("rr_publisher"), m)


def test_approval_goes_stale_when_contents_change(fresh_db):
    m = seed_matter(fresh_db())
    h = q(fresh_db(), "select matter_contents_hash(%s)", (m,))[0][0]
    q(fresh_db("rr_publisher"), "insert into conflict_check (matter_id, contents_hash, list_version, result) values (%s,%s,'v1','clear')", (m, h))
    q(fresh_db("rr_app"), "insert into approval (matter_id, contents_hash, approved_by, second_factor_at, spot_check) "
                          "values (%s,%s,'josh',now(),'{\"sampled\":5,\"right\":5,\"wrong\":0,\"missing\":0}')", (m, h))
    q(fresh_db("rr_publisher"), """insert into record (matter_id, official_ref, title, pages, sha256, md5, bytes,
           retrieved_at, method, bucket_object, generation, coverage, excuse)
           values (%s, 'CFN late', 't', 1, %s, %s, 1, now(), 'download', 'o', 1, 'excused', 'routine')""", (m, "c" * 64, MD5))
    with pytest.raises(psycopg.Error, match="conflict check"):
        _publish(fresh_db("rr_publisher"), m)


def test_publish_allowed_when_gates_met(fresh_db):
    m = seed_matter(fresh_db())
    h = q(fresh_db(), "select matter_contents_hash(%s)", (m,))[0][0]
    q(fresh_db("rr_publisher"), "insert into conflict_check (matter_id, contents_hash, list_version, result) values (%s,%s,'v1','clear')", (m, h))
    q(fresh_db("rr_app"), "insert into approval (matter_id, contents_hash, approved_by, second_factor_at, spot_check) "
                          "values (%s,%s,'josh',now(),'{\"sampled\":5,\"right\":5,\"wrong\":0,\"missing\":0}')", (m, h))
    _publish(fresh_db("rr_publisher"), m)
    assert q(fresh_db(), "select status from matter where id=%s", (m,))[0][0] == "published"


def test_excused_record_needs_reason(fresh_db):
    m = seed_matter(fresh_db(), n_cards=0)
    with pytest.raises(psycopg.errors.CheckViolation):
        q(fresh_db(), """insert into record (matter_id, official_ref, title, pages, sha256, md5, bytes,
               retrieved_at, method, bucket_object, generation, coverage)
               values (%s, 'CFN x', 't', 1, %s, %s, 1, now(), 'download', 'o', 1, 'excused')""", (m, SHA, MD5))
