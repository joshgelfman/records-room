"""Publisher: load one binder into one firm's stack as drafts (status 'review'). Uses only the
rr_publisher role, so it cannot publish, approve, or touch the access log.

    python3 tools/load_room.py --home ~/rr-stacks --slug bobs-development \
        --room room.json --cards portal_cards/ --pages pages/ --ocr ocr/ --source '...' --method '...' [--originals originals/]

room.json   the binder's record list (records = carded, set_aside = found and set aside with a reason).
            A record's own source / method / retrieved_at win over --source / --method / the room's date.
cards/      one portal card JSON per carded record (R-xxxx.json)
pages/      R-xxxx/pNN.jpg reading copies (derived; never offered as the record)
ocr/        R-xxxx/pNN.txt page text for search and for card check 1
originals/  optional: original PDFs, any names; matched to records by sha256, stored only if md5 also matches
binder.json optional (--binder): the current binder template. {"tabs": {"R-0010": "checks", ...},
            "sections": [{"tab": "upfront", "heading": "...", "body": "... {R-0010} ...",
                          "figure": {"path": "maps/01.jpg", "subhead": "...", "source": "..."}}, ...]}.
            A figure path is relative to binder.json. Tabs: review, upfront, risks, uses, needed, checks, studies,
            history, sources.
            Carded records go behind their tab; set-aside records go behind Sources.
"""
import argparse
import datetime as dt
import hashlib
import json
import re
import pathlib
import sys

import psycopg

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from rr import card_check            # noqa: E402
from rr.storage import LocalStore    # noqa: E402
from local_stack import load, stack_dir  # noqa: E402


def originals_by_sha(folder):
    out = {}
    if folder:
        for p in pathlib.Path(folder).rglob("*.pdf"):
            out[hashlib.sha256(p.read_bytes()).hexdigest()] = p
    return out


def main():
    ap = argparse.ArgumentParser()
    for k in ("home", "slug", "room", "cards", "pages", "ocr"):
        ap.add_argument("--" + k, required=True)
    ap.add_argument("--originals")
    ap.add_argument("--source", required=True, help="where the records came from, e.g. the county's official records site")
    ap.add_argument("--method", required=True, help="how they were retrieved, e.g. 'official records download'")
    ap.add_argument("--matter-name")
    ap.add_argument("--binder", help="binder.json: tabs for records and the written findings")
    a = ap.parse_args()

    s = load(a.home, a.slug)
    store = LocalStore(stack_dir(a.home, a.slug) / "objects")
    room = json.loads(pathlib.Path(a.room).read_text())
    cards_dir, pages_dir, ocr_dir = map(pathlib.Path, (a.cards, a.pages, a.ocr))
    originals = originals_by_sha(a.originals)
    binder = json.loads(pathlib.Path(a.binder).read_text()) if a.binder else {"tabs": {}, "sections": []}
    tabs = binder.get("tabs", {})
    missing = [r["id"] for r in room["records"] if a.binder and r["id"] not in tabs]
    if missing:
        sys.exit(f"binder.json gives no tab for carded records: {', '.join(missing)}")
    if not room.get("retrieved"):
        sys.exit("room.json must say when the records were retrieved")
    retrieved = dt.datetime.strptime(room["retrieved"], "%B %d, %Y").replace(tzinfo=dt.timezone.utc)

    stats = {"carded": 0, "aside": 0, "pages": 0, "ocr_pages": 0, "originals": 0, "checks_ok": 0, "checks_failed": []}
    with psycopg.connect(s["db_url"]["publisher"], autocommit=False) as c:
        if c.execute("select firm_slug from stack_identity").fetchone()[0] != a.slug:
            sys.exit("stack identity mismatch")
        folio = room.get("subject", "").split("folio")[-1].strip() if "folio" in room.get("subject", "") else None
        mid = c.execute("insert into matter (name, address, parcel_ids, status) values (%s, %s, %s, 'draft') returning id",
                        (a.matter_name or room["site"], room.get("place"), [folio] if folio else [])).fetchone()[0]

        def add_record(r, coverage, title, kind, excuse=None, tab=None):
            orig = originals.get(r["sha256"])
            gen, nbytes = 0, None
            obj = f"originals/{r['sha256']}.pdf"
            if orig:
                data = orig.read_bytes()
                gen = store.put(obj, data, if_md5=r["md5"])
                nbytes = len(data)
                stats["originals"] += 1
            rid = c.execute("""insert into record (matter_id, official_ref, title, kind, recorded_date, pages, sha256, md5, bytes,
                                 source_url, retrieved_at, method, bucket_object, generation, coverage, excuse, binder_ref, tab)
                               values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) returning id""",
                            (mid, r["ref"], title, kind, r.get("date"), r["pages"], r["sha256"], r["md5"], nbytes,
                             r.get("source", a.source), r.get("retrieved_at", retrieved), r.get("method", a.method),
                             obj, gen, coverage, excuse, r["id"], tab)).fetchone()[0]
            texts = {}
            for img in sorted((pages_dir / r["id"]).glob("p*.jpg")):
                n = int(img.stem[1:])
                data = img.read_bytes()
                key = f"pages/{r['sha256']}/{img.name}"
                g = store.put(key, data)
                c.execute("""insert into page_view (record_id, page, bucket_object, generation, sha256, derived_from, method)
                             values (%s,%s,%s,%s,%s,%s,'grayscale jpeg, width ~1000')""",
                          (rid, n, key, g, hashlib.sha256(data).hexdigest(), r["sha256"]))
                stats["pages"] += 1
                t = ocr_dir / r["id"] / f"{img.stem}.txt"
                if t.exists():
                    texts[n] = t.read_text(errors="ignore")
                    c.execute("insert into page_text (record_id, page, body) values (%s,%s,%s)", (rid, n, texts[n]))
                    stats["ocr_pages"] += 1
            return rid, texts

        for r in room["records"]:
            card = json.loads((cards_dir / f"{r['id']}.json").read_text())
            rid, texts = add_record(r, "carded", card["title"], r.get("kind"), tab=tabs.get(r["id"]))
            res = card_check.run(card, texts)
            # Quotes read from the page image (not the OCR text layer) can't be confirmed by script; flag, don't drop.
            checks = {"ok": res.ok, "failures": res.failures, "detail": res.detail, "text_source": "tesseract OCR of reading copies"}
            stats["checks_ok"] += res.ok
            if not res.ok:
                stats["checks_failed"].append((r["id"], res.failures))
            cv = c.execute("""insert into card_version (record_id, version, card, checks, drafted_by)
                              values (%s, 1, %s, %s, %s) returning id""",
                           (rid, json.dumps(card), json.dumps(checks), card.get("how_it_was_read", {}).get("reader", "Claude"))).fetchone()[0]
            for d in card.get("what_it_does", []):
                n = int(d.get("page") or 0)
                if n > 0:
                    c.execute("insert into citation (card_version_id, page, quote, verified) values (%s,%s,%s,%s)",
                              (cv, n, d.get("quote", ""), card_check.image_confirmed(d) or (
                                  card_check._squash(d.get("quote", "")) in card_check._squash(texts.get(n, ""))
                                  and not re.search(r"[0-9]", d.get("quote", "")))))
            c.execute("update record set current_card_version = %s where id = %s", (cv, rid))
            stats["carded"] += 1

        for r in room.get("set_aside", []):
            title = f"{r.get('kind') or 'Record'}: {r.get('parties', '')}".strip(": ")
            add_record(r, "excused", title, r.get("kind"), excuse=r.get("why") or r.get("note") or "set aside",
                       tab=(r.get("tab") or "sources") if a.binder else None)
            stats["aside"] += 1

        pos = {}
        for sec in binder.get("sections", []):
            n = pos[sec["tab"]] = pos.get(sec["tab"], -1) + 1
            fig = sec.get("figure")
            if fig:   # {"path": image file, "subhead": what you're looking at, "source": source line}
                data = (pathlib.Path(a.binder).parent / fig["path"]).read_bytes()
                sha = hashlib.sha256(data).hexdigest()
                key = f"figures/{sha}{pathlib.Path(fig['path']).suffix.lower()}"
                gen = store.put(key, data)
                fv = (key, gen, sha, fig["subhead"], fig["source"])
                stats["figures"] = stats.get("figures", 0) + 1
            else:
                fv = (None,) * 5
            c.execute("""insert into binder_section (matter_id, tab, position, heading, body,
                           fig_object, fig_generation, fig_sha256, fig_subhead, fig_source)
                         values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""", (mid, sec["tab"], n, sec["heading"], sec["body"], *fv))
        stats["sections"] = sum(pos.values()) + len(pos)
        c.execute("update matter set status = 'review' where id = %s", (mid,))
        c.commit()
    stats["matter_id"] = str(mid)
    print(json.dumps(stats, indent=1, default=str))


if __name__ == "__main__":
    main()
