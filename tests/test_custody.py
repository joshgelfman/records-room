"""Custody (decision 0005): what's served is byte-exact, page images are marked derived. Fails until Phase 1."""
import hashlib
from conftest import load_stacks


def test_download_bytes_match_manifest(session_for):
    """Signed in, ask for the five-minute link, follow it: the bytes must hash to the manifest."""
    for s in load_stacks():
        sess = session_for(s)
        for rec in s["custody_sample"]:              # [{"record_id":..., "sha256":...}]
            link = sess.post(f"/records/{rec['record_id']}/download").json()
            r = sess.get(link["url"])
            assert r.status_code == 200
            assert hashlib.sha256(r.content).hexdigest() == rec["sha256"] == r.headers["x-record-sha256"]


def test_download_link_is_useless_to_anyone_else(session_for):
    s = load_stacks()[0]
    rec = s["custody_sample"][0]
    link = session_for(s).post(f"/records/{rec['record_id']}/download").json()
    other = session_for(s, person="admin")              # same firm, different person
    assert other.get(link["url"]).status_code == 404
    import httpx
    assert httpx.get(s["portal_url"] + link["url"]).status_code == 401   # signed out


def test_page_images_are_marked_derived_and_never_downloadable(session_for):
    import re
    for s in load_stacks():
        for pv in s["page_view_sample"]:
            assert pv["derived_from"] == pv["original_sha256"]
            assert pv["sha256"] != pv["original_sha256"]
        sess = session_for(s)
        page = sess.get(f"/records/{s['canary_record_id']}").text
        img = re.search(r'src="(/img/[^"]+)"', page).group(1)
        r = sess.get(img)
        assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
        assert "attachment" not in r.headers.get("content-disposition", "")
        assert hashlib.sha256(r.content).hexdigest() != s["custody_sample"][0]["sha256"]
        tok = img.split("/img/", 1)[1]
        assert sess.get(f"/dl/{tok}?generation=0").status_code == 404        # a page link is not a download link
