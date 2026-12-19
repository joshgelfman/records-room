"""The six card checks from the record card spec (checks 1-4 are scripts; 5 is coverage; 6 is Josh).
Tests first; rr.card_check comes in Phase 1."""
import pytest
from rr import card_check  # noqa: E402  -- must fail until Phase 1 writes it

PAGES = {1: "the term shall be ten lease years from the commencement date", 2: "any living quarters, sleeping apartments or lodging rooms"}
GOOD = {
    "one_line": "x",
    "what_land": {"covers_subject_parcel": "partly", "basis": "Exhibit A calls, not a survey"},
    "what_it_does": [{"text": "Term", "page": 1, "quote": "ten lease years"},
                     {"text": "No living quarters", "page": 2, "quote": "living quarters, sleeping apartments"}],
    "where_it_stands": {"status": "on title", "evidence": "CFN 118319947", "evidence_date": "2026-12-05"},
    "outside_facts": [{"text": "store closed", "source": "https://example.com/news", "read_on": "2026-12-05"}],
}


def test_good_card_passes():
    assert card_check.run(GOOD, PAGES).ok


def test_quote_not_on_cited_page_fails():
    bad = {**GOOD, "what_it_does": [{"text": "Term", "page": 2, "quote": "ten lease years"}]}
    assert "quote_not_on_page" in card_check.run(bad, PAGES).failures


def test_ocr_whitespace_and_hyphenation_tolerated():
    pages = {1: "the term shall be ten lease-\nyears from"}
    card = {**GOOD, "what_it_does": [{"text": "Term", "page": 1, "quote": "ten lease years"}]}
    assert card_check.run(card, pages | {2: PAGES[2]}).ok


def test_bare_status_fails():
    bad = {**GOOD, "where_it_stands": {"status": "in force"}}
    assert "status_without_dated_evidence" in card_check.run(bad, PAGES).failures


def test_outside_fact_without_source_fails():
    bad = {**GOOD, "outside_facts": [{"text": "store closed"}]}
    assert "outside_fact_unsourced" in card_check.run(bad, PAGES).failures


def test_land_must_be_stated():
    bad = {**GOOD, "what_land": {"covers_subject_parcel": "maybe"}}
    assert "land_not_stated" in card_check.run(bad, PAGES).failures


def test_number_must_be_read_on_the_image_even_when_scan_text_agrees():
    # Wawa R-0290 (2026-12-19): the card said "200" and the scan text also said "200"; the page says "260".
    pages = {1: "b. Address 200 W Baltimore Pike"}
    card = GOOD | {"what_it_does": [{"text": "Address", "page": 1, "quote": "Address 200 W Baltimore Pike"}]}
    assert "number_not_read_on_image" in card_check.run(card, pages).failures
    seen = {"by": "Records Room reviewer", "on": "2026-12-19"}
    card["what_it_does"][0]["read_from_image"] = seen
    assert card_check.run(card, pages).ok


def test_quote_the_scan_text_misread_passes_only_with_a_named_dated_image_read():
    pages = {1: "b. Address 2G0 W Baltimore Pike"}
    item = {"text": "Address", "page": 1, "quote": "Address 260 W Baltimore Pike"}
    assert "quote_not_on_page" in card_check.run(GOOD | {"what_it_does": [item]}, pages).failures
    for seen in ({"by": "x"}, {"on": "2026-12-19"}, {"by": "x", "on": "yesterday"}):
        assert not card_check.run(GOOD | {"what_it_does": [item | {"read_from_image": seen}]}, pages).ok
    assert card_check.run(GOOD | {"what_it_does": [item | {"read_from_image": {"by": "x", "on": "2026-12-19"}}]}, pages).ok
