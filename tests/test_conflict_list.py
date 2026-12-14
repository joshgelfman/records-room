"""Conflict deny list (public-records-only, provable provenance). Tests first; rr.conflict comes in Phase 1."""
import pytest

from rr import conflict  # noqa: E402  -- must fail until Phase 1 writes it

ENTRY = {"parcel": "51-40-15-01-0010", "owner": "ABC Retail Owner LLC",
         "source_url": "https://example.gov/deed/123", "retrieved_at": "2026-12-13", "sha256": "f" * 64}


def test_every_entry_needs_public_provenance():
    bad = dict(ENTRY); bad.pop("source_url")
    with pytest.raises(ValueError):
        conflict.DenyList([bad])


def test_parcel_formats_normalize():
    dl = conflict.DenyList([ENTRY])
    for v in ("514015010010", "51 40 15 01 0010", "51-40-15-01-0010 ", "5140150100100"[:12]):
        assert dl.hits_parcel(v), v


def test_owner_name_variants():
    dl = conflict.DenyList([ENTRY])
    for v in ("ABC RETAIL OWNER, L.L.C.", "A.B.C. Retail Owner LLC", "abc retail owner limited liability company"):
        assert dl.hits_owner(v), v
    assert not dl.hits_owner("ABC Retail Holdings Trust")


def test_conflicted_party_only_in_linked_record():
    dl = conflict.DenyList([ENTRY])
    matter = {"parcel_ids": ["01-01-01-01-0001"], "owners": ["Someone Else LLC"],
              "records": [{"parties": ["Someone Else LLC"]}, {"parties": ["A.B.C. Retail Owner, LLC"]}]}
    assert conflict.check_matter(dl, matter).result == "hit"
