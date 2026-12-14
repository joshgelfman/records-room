"""Custody (decision 0005): what's served is byte-exact, page images are marked derived. Fails until Phase 1."""
import hashlib, urllib.request
from conftest import load_stacks


def test_download_bytes_match_manifest():
    for s in load_stacks():
        for rec in s["custody_sample"]:              # [{"download_url":..., "sha256":...}] minted by the harness
            with urllib.request.urlopen(rec["download_url"], timeout=60) as r:
                assert hashlib.sha256(r.read()).hexdigest() == rec["sha256"]


def test_page_images_are_marked_derived_and_never_downloadable():
    for s in load_stacks():
        for pv in s["page_view_sample"]:
            assert pv["derived_from"] == pv["original_sha256"]
            assert pv["sha256"] != pv["original_sha256"]
            assert not pv["offered_as_download"]
