"""Card checks 1-4 from the record card spec. Scripts, not judgment: each failure names a rule.
Check 5 (coverage) lives in the publish gate; check 6 is Josh's spot check."""
import re
from dataclasses import dataclass, field

LAND_ANSWERS = {"yes", "no", "partly"}


def _squash(text: str) -> str:
    """Compare text the way a reader would: ignore case, spacing, line-break hyphens and punctuation."""
    return re.sub(r"[^0-9a-z]+", "", text.lower())


@dataclass
class Result:
    failures: list = field(default_factory=list)
    detail: list = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.failures

    def fail(self, code: str, why: str):
        if code not in self.failures:
            self.failures.append(code)
        self.detail.append(f"{code}: {why}")


def image_confirmed(item: dict) -> bool:
    """True when a named person read this quote on the page image, on a stated date."""
    seen = item.get("read_from_image") or {}
    return bool(seen.get("by")) and bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(seen.get("on") or "")))


def run(card: dict, pages: dict) -> Result:
    """card: the card JSON. pages: {page_number: page text} for the record the card describes."""
    r = Result()
    squashed = {int(k): _squash(v) for k, v in pages.items()}

    # 1. Every quote is on the page it cites. Scan text can misread a page, so a person may confirm a quote
    #    against the page image instead ("read_from_image": {"by": ..., "on": "YYYY-MM-DD"}).
    # 1b. A quote with a number in it must be confirmed against the page image even when the scan text agrees:
    #     scan text can misread a digit the same way the card did (Wawa R-0290, "200" for "260", 2026-12-19).
    for item in card.get("what_it_does") or []:
        page, quote = item.get("page"), item.get("quote")
        if not quote or page is None:
            r.fail("quote_missing", f"{item.get('text')!r} has no page or quote")
            continue
        seen = image_confirmed(item)
        if _squash(quote) not in squashed.get(int(page), "") and not seen:
            r.fail("quote_not_on_page", f"{quote!r} not found on p. {page}")
        if re.search(r"[0-9]", quote) and not seen:
            r.fail("number_not_read_on_image", f"{quote!r} has a number and no one has read it on the p. {page} image")

    # 2. The land is stated: covers the subject parcel yes/no/partly, with a basis.
    land = card.get("what_land") or {}
    if land.get("covers_subject_parcel") not in LAND_ANSWERS or not land.get("basis"):
        r.fail("land_not_stated", "what_land needs covers_subject_parcel yes/no/partly and a basis")

    # 3. A status is never bare: it carries dated evidence.
    stands = card.get("where_it_stands") or {}
    if stands.get("status") and not (stands.get("evidence") and stands.get("evidence_date")):
        r.fail("status_without_dated_evidence", f"status {stands.get('status')!r} has no dated evidence")

    # 4. Facts from outside the record carry a source and the date it was read.
    for fact in card.get("outside_facts") or []:
        if not (fact.get("source") and fact.get("read_on")):
            r.fail("outside_fact_unsourced", f"{fact.get('text')!r} has no source or read date")
    return r
