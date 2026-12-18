"""Build the two canary firms the isolation tests attack, each in its own local stack, and write the
RR_STACKS file the tests read. Every canary firm holds one record with a made-up word on its page;
the tests prove neither firm can ever see the other's word, record or files.

    python3 tools/canary_stacks.py --home /srv/rr-stacks
    RR_STACKS=/srv/rr-stacks/stacks.local.json python3 -m pytest tests/
"""
import argparse
import hashlib
import json
import pathlib
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from local_stack import load, stack_dir  # noqa: E402

CANARIES = [
    {"slug": "canary-llp", "name": "Canary LLP", "db": 55521, "web": 8521, "word": "quillfeather"},
    {"slug": "canary-two", "name": "Canary Two PA", "db": 55522, "web": 8522, "word": "marrowlantern"},
]


def tiny_pdf(text: str) -> bytes:
    """A one-page PDF with the canary sentence. Enough to prove byte-exact custody."""
    stream = f"BT /F1 14 Tf 72 720 Td ({text}) Tj ET".encode()
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
            b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offs = bytearray(b"%PDF-1.4\n"), []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    x = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + b"".join(b"%010d 00000 n \n" % o for o in offs)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, x)
    return bytes(out)


def tiny_jpeg(text: str) -> bytes:
    from PIL import Image, ImageDraw
    import io
    im = Image.new("L", (1000, 1294), 255)
    ImageDraw.Draw(im).text((80, 120), text, fill=0)
    b = io.BytesIO()
    im.save(b, "JPEG", quality=80)
    return b.getvalue()


def build_room(tmp: pathlib.Path, c: dict):
    sentence = f"Canary covenant for {c['name']}: the secret word is {c['word']}."
    pdf = tiny_pdf(sentence)
    sha, md5 = hashlib.sha256(pdf).hexdigest(), hashlib.md5(pdf).hexdigest()
    rid = "R-0001"
    (tmp / "originals").mkdir(parents=True)
    (tmp / "originals" / "canary.pdf").write_bytes(pdf)
    (tmp / "pages" / rid).mkdir(parents=True)
    (tmp / "pages" / rid / "p01.jpg").write_bytes(tiny_jpeg(sentence))
    (tmp / "ocr" / rid).mkdir(parents=True)
    (tmp / "ocr" / rid / "p01.txt").write_text(sentence)
    (tmp / "cards").mkdir()
    card = {"id": rid, "title": "Canary covenant", "one_line": "A made-up record used to test isolation.",
            "what_land": {"text": "None; fictional.", "covers_subject_parcel": "no", "basis": "Fictional canary record."},
            "what_it_does": [{"text": "Names the secret word.", "page": 1, "quote": f"the secret word is {c['word']}"}],
            "where_it_stands": {"text": "Fictional.", "status": "complete", "evidence": "canary", "evidence_date": "2026-12-18"},
            "connected_records": [], "how_it_was_read": {"reader": "canary harness", "date": "2026-12-18"}}
    (tmp / "cards" / f"{rid}.json").write_text(json.dumps(card))
    room = {"site": f"Canary matter for {c['name']}", "place": "Nowhere", "retrieved": "December 18, 2026",
            "records": [{"id": rid, "ref": "CANARY 1", "date": "2026-12-18", "pages": 1, "sha256": sha, "md5": md5}],
            "set_aside": []}
    (tmp / "room.json").write_text(json.dumps(room))
    return sha


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--home", required=True)
    a = ap.parse_args()
    out = []
    for c in CANARIES:
        d = stack_dir(a.home, c["slug"])
        if not d.exists():
            subprocess.run([sys.executable, HERE / "local_stack.py", "create", "--home", a.home, "--slug", c["slug"],
                            "--name", c["name"], "--port", str(c["db"]),
                            "--person", f"admin@{c['slug']}.test:firm_admin", "--person", f"canary@{c['slug']}.test:viewer",
                            "--person", f"revoke-me@{c['slug']}.test:viewer"], check=True, stdout=subprocess.DEVNULL)
            with tempfile.TemporaryDirectory() as t:
                t = pathlib.Path(t)
                build_room(t, c)
                subprocess.run([sys.executable, HERE / "load_room.py", "--home", a.home, "--slug", c["slug"],
                                "--room", t / "room.json", "--cards", t / "cards", "--pages", t / "pages",
                                "--ocr", t / "ocr", "--originals", t / "originals"], check=True, stdout=subprocess.DEVNULL)
            subprocess.run([sys.executable, HERE / "demo_publish.py", "--home", a.home, "--slug", c["slug"]], check=True)
        s = load(a.home, c["slug"])
        import psycopg
        with psycopg.connect(s["db_url"]["app"]) as conn:
            rec_id, sha = conn.execute("select id, sha256 from record limit 1").fetchone()
            pv = conn.execute("select sha256, derived_from from page_view where record_id = %s", (rec_id,)).fetchone()
        creds = {r: s["db_url"][r].split("//", 1)[1].split("@", 1)[0] for r in ("app", "publisher")}
        out.append({
            "firm_slug": c["slug"], "portal_url": f"http://127.0.0.1:{c['web']}", "web_port": c["web"],
            "db_host_url": f"postgresql://CREDENTIALS@localhost:{s['db_port']}/rr", "db_credentials": creds,
            "local": True, "secrets_path": str(d / "secrets.json"), "server_log": str(d / "server.log"),
            "kill_file": str(d / "KILL"), "canary_record_id": str(rec_id), "canary_word": c["word"],
            "custody_sample": [{"record_id": str(rec_id), "sha256": sha}],
            "page_view_sample": [{"sha256": pv[0], "derived_from": pv[1], "original_sha256": sha, "offered_as_download": False}],
        })
        subprocess.run([sys.executable, HERE / "local_stack.py", "start", "--home", a.home, "--slug", c["slug"],
                        "--web-port", str(c["web"])], check=True)
    p = pathlib.Path(a.home) / "stacks.local.json"
    p.write_text(json.dumps(out, indent=1))
    p.chmod(0o600)
    print(f"wrote {p}")


if __name__ == "__main__":
    main()
