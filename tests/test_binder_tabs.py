"""Schema 009: the current binder template. Tabs and written findings are part of what Josh approves, frozen once
published, hidden from the portal until then, and a finding can only cite a record of its own binder."""
import psycopg
import pytest

from test_hardening import _clear_and_approve
from test_schema import q, seed_matter


def _binder(db):
    m = seed_matter(db())
    q(db(), "update record set binder_ref = 'R-0' || split_part(official_ref, ' ', 2), tab = 'history' where matter_id = %s", (m,))
    q(db("rr_publisher"), "insert into binder_section (matter_id, tab, position, heading, body) "
                          "values (%s, 'upfront', 0, 'Bottom line', 'Clean title {R-00}.')", (m,))
    return m


def test_section_cite_must_name_a_record_of_this_binder(fresh_db):
    m = _binder(fresh_db)
    other = _binder(fresh_db)
    q(fresh_db(), "update record set binder_ref = 'R-0999' where matter_id = %s and official_ref = 'CFN 0'", (other,))
    with pytest.raises(psycopg.Error, match="not a record in this binder"):
        q(fresh_db("rr_publisher"), "insert into binder_section (matter_id, tab, position, heading, body) "
                                    "values (%s, 'risks', 0, 'x', 'see {R-0999}')", (m,))


def test_findings_and_tabs_are_in_the_approved_hash(fresh_db):
    m = _binder(fresh_db)
    h = q(fresh_db(), "select matter_contents_hash(%s)", (m,))[0][0]
    q(fresh_db("rr_publisher"), "update binder_section set body = 'Title has a cloud {R-00}.' where matter_id = %s", (m,))
    h2 = q(fresh_db(), "select matter_contents_hash(%s)", (m,))[0][0]
    q(fresh_db("rr_publisher"), "update record set tab = 'risks' where matter_id = %s and binder_ref = 'R-00'", (m,))
    h3 = q(fresh_db(), "select matter_contents_hash(%s)", (m,))[0][0]
    assert len({h, h2, h3}) == 3


def test_published_findings_are_frozen_and_hidden_before(fresh_db):
    m = _binder(fresh_db)
    assert q(fresh_db("rr_app"), "select count(*) from binder_section where matter_id = %s", (m,))[0][0] == 0
    _clear_and_approve(fresh_db, m)
    q(fresh_db("rr_publisher"), "update matter set status='published' where id=%s", (m,))
    assert q(fresh_db("rr_app"), "select count(*) from binder_section where matter_id = %s", (m,))[0][0] == 1
    for sql in ("update binder_section set body = 'changed' where matter_id = %s",
                "delete from binder_section where matter_id = %s",
                "insert into binder_section (matter_id, tab, position, heading, body) values (%s, 'risks', 9, 'late', 'x')",
                "update record set tab = 'risks' where matter_id = %s"):
        with pytest.raises(psycopg.Error):
            q(fresh_db("rr_publisher"), sql, (m,))
    with pytest.raises(psycopg.Error):
        q(fresh_db("rr_app"), "insert into binder_section (matter_id, tab, position, heading, body) values (%s,'risks',5,'x','y')", (m,))


def test_render_body_escapes_and_links_only_known_refs():
    from rr.app import render_body
    html = str(render_body("<script>x</script> {R-0010} {R-0011}\n\n- one {R-0010}\n- two", {"R-0010": "abc"}))
    assert "<script>" not in html and "&lt;script&gt;" in html
    assert '<a class="cite" href="/records/abc">R-0010</a>' in html and "R-0011" in html and "/records/R-0011" not in html
    assert "<ul><li>one" in html


def test_figure_needs_title_subhead_and_source_and_is_hashed(fresh_db):
    m = _binder(fresh_db)
    ins = ("insert into binder_section (matter_id, tab, position, heading, body, fig_object, fig_generation, fig_sha256, "
           "fig_subhead, fig_source) values (%s, 'upfront', 7, 'Site and access', 'Two driveways.', 'figures/a.jpg', 1, %s, %s, %s)")
    sha = "a" * 64
    for sub, src in ((None, "Broward County"), ("", "Broward County"), ("2025 aerial", None)):
        with pytest.raises(psycopg.Error):
            q(fresh_db("rr_publisher"), ins, (m, sha, sub, src))
    h = q(fresh_db(), "select matter_contents_hash(%s)", (m,))[0][0]
    q(fresh_db("rr_publisher"), ins, (m, sha, "2025 aerial with the parcel outlined", "Broward County Property Appraiser"))
    assert q(fresh_db(), "select matter_contents_hash(%s)", (m,))[0][0] != h


def test_review_tab_exists(fresh_db):
    m = _binder(fresh_db)
    q(fresh_db("rr_publisher"), "insert into binder_section (matter_id, tab, position, heading, body) "
                                "values (%s, 'review', 0, 'Verdict', 'Checked {R-00}.')", (m,))
