"""The portal: one firm per process, read-only on content, every served request written to the access log.

Run:  RR_FIRM_SLUG=... RR_DATABASE_URL=... RR_STORAGE_DIR=... RR_SECRET_FILE=... RR_KILL_FILE=... \
      uvicorn rr.app:app
"""
import hashlib
import hmac
import html
import os
import re
import time
import uuid
from contextlib import asynccontextmanager, contextmanager
from datetime import datetime, timedelta, timezone

import psycopg
import pyotp
from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from itsdangerous import BadSignature, URLSafeTimedSerializer
from markupsafe import Markup
from psycopg.rows import dict_row

from .config import Settings
from .storage import LocalStore, NotFound

HERE = os.path.dirname(__file__)
SESSION_HOURS = 12
LINK_SECONDS = 300
templates = Jinja2Templates(directory=os.path.join(HERE, "templates"))

S: Settings | None = None
store: LocalStore | None = None


class Gone(Exception):
    """Anything a person may not see, or that doesn't exist, answers the same way."""


class SignedOut(Exception):
    pass


def startup_checks(s: Settings):
    """Refuse to serve if pointed at the wrong firm's database or at a role that could skip row security."""
    with psycopg.connect(s.database_url, autocommit=True) as c:
        slug = c.execute("select firm_slug from stack_identity").fetchone()
        if not slug or slug[0] != s.firm_slug:
            raise SystemExit(f"stack identity mismatch: database is {slug and slug[0]!r}, settings say {s.firm_slug!r}")
        sup, byp = c.execute("select rolsuper, rolbypassrls from pg_roles where rolname = current_user").fetchone()
        if sup or byp:
            raise SystemExit("refusing to start: database role can bypass row-level security")
        if c.execute("select has_table_privilege(current_user, 'matter', 'UPDATE')").fetchone()[0]:
            raise SystemExit("refusing to start: database role can write content (portal must be read-only)")


@asynccontextmanager
async def lifespan(_app):
    global S, store
    S = Settings.from_env()
    startup_checks(S)
    store = LocalStore(S.storage_dir)
    yield


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=os.path.join(HERE, "static")), name="static")


# ---------- plumbing ----------

@contextmanager
def db():
    with psycopg.connect(S.database_url, autocommit=True, row_factory=dict_row) as c:
        yield c


def signer(salt):
    return URLSafeTimedSerializer(S.secret, salt=salt)


def csrf_for(pid) -> str:
    return hmac.new(S.secret, f"csrf:{pid}".encode(), hashlib.sha256).hexdigest()[:32]


def log(c, person_id, action, target=None, request: Request | None = None, words=None, link_expires=None):
    c.execute("""insert into access_log (person_id, action, target, search_words, ip, user_agent, link_expires_at)
                 values (%s, %s, %s, %s, %s, %s, %s)""",
              (person_id, action, target, words,
               request.client.host if request and request.client else None,
               (request.headers.get("user-agent") or "")[:300] if request else None, link_expires))


def as_uuid(v) -> str:
    try:
        return str(uuid.UUID(str(v)))
    except ValueError:
        raise Gone()


def person_from(request: Request):
    tok = request.cookies.get("rr")
    if not tok:
        raise SignedOut()
    try:
        data = signer("session").loads(tok, max_age=SESSION_HOURS * 3600)
    except BadSignature:
        raise SignedOut()
    if data.get("f") != S.firm_slug:
        raise SignedOut()
    with db() as c:
        p = c.execute("select id, email, role from person where id = %s and revoked_at is null", (data["p"],)).fetchone()
    if not p:
        raise SignedOut()          # revoked people are out on their very next request
    p["csrf"] = csrf_for(p["id"])
    return p


async def check_csrf(request: Request, p):
    sent = request.headers.get("x-csrf")
    if not sent:
        form = await request.form()
        sent = form.get("csrf")
    if not sent or not hmac.compare_digest(sent, p["csrf"]):
        raise Gone()


def page(request, name, status=200, **ctx):
    ctx.setdefault("person", None)
    return templates.TemplateResponse(request, name, {"firm": FIRM_NAME(), **ctx}, status_code=status,
                                      headers={"Cache-Control": "no-store"})


_firm_name_cache = {}


def FIRM_NAME():
    if "n" not in _firm_name_cache:
        _firm_name_cache["n"] = os.environ.get("RR_FIRM_NAME") or S.firm_slug.replace("-", " ").title()
    return _firm_name_cache["n"]


@app.middleware("http")
async def guard(request: Request, call_next):
    if S and os.path.exists(S.kill_file) and request.url.path != "/healthz":
        return page(request, "maintenance.html")
    resp = await call_next(request)
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("Referrer-Policy", "no-referrer")
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("Content-Security-Policy",
                            "default-src 'self'; img-src 'self'; style-src 'self'; script-src 'self'; frame-ancestors 'none'")
    return resp


@app.exception_handler(Gone)
async def _gone(request, _e):
    return page(request, "notfound.html", status=404)


@app.exception_handler(SignedOut)
async def _signed_out(request, _e):
    return page(request, "signin.html", status=401, error=None, email="")


# ---------- sign in ----------

_fails: dict[str, list[float]] = {}


@app.get("/healthz")
def healthz():
    return {"firm": S.firm_slug, "maintenance": os.path.exists(S.kill_file)}


@app.get("/signin", response_class=HTMLResponse)
def signin_form(request: Request):
    return page(request, "signin.html", error=None, email="")


@app.post("/signin")
def signin(request: Request, email: str = Form(...), code: str = Form(...)):
    email = email.strip().lower()
    now = time.time()
    recent = [t for t in _fails.get(email, []) if now - t < 900]
    _fails[email] = recent
    with db() as c:
        p = c.execute("""select p.id, f.totp_secret from person p left join person_factor f on f.person_id = p.id
                         where lower(p.email) = %s and p.revoked_at is null""", (email,)).fetchone()
        ok = (len(recent) < 5 and p is not None and p["totp_secret"] is not None
              and pyotp.TOTP(p["totp_secret"]).verify(code.strip().replace(" ", ""), valid_window=1))
        if not ok:
            _fails[email].append(now)
            log(c, p["id"] if p else None, "refused", "sign_in", request)
            msg = "Too many tries. Wait 15 minutes." if len(recent) >= 5 else "That email and code don't match."
            return page(request, "signin.html", status=401, error=msg, email=email)
        log(c, p["id"], "sign_in", None, request)
    resp = RedirectResponse("/matters", status_code=303)
    resp.set_cookie("rr", signer("session").dumps({"p": str(p["id"]), "f": S.firm_slug}),
                    max_age=SESSION_HOURS * 3600, httponly=True, secure=S.cookie_secure, samesite="strict")
    return resp


@app.post("/signout")
async def signout(request: Request):
    p = person_from(request)
    await check_csrf(request, p)
    with db() as c:
        log(c, p["id"], "sign_out", None, request)
    resp = RedirectResponse("/signin", status_code=303)
    resp.delete_cookie("rr")
    return resp


# ---------- the room ----------

@app.get("/")
def home(request: Request):
    person_from(request)
    return RedirectResponse("/matters", status_code=303)


@app.get("/matters", response_class=HTMLResponse)
def matters(request: Request):
    p = person_from(request)
    with db() as c:
        rows = c.execute("""select m.id, m.name, m.address, m.published_at,
                              count(r.id) as records,
                              count(r.id) filter (where r.coverage = 'carded') as carded,
                              coalesce(sum(r.pages), 0) as pages
                            from matter m left join record r on r.matter_id = m.id
                            group by m.id order by m.published_at desc""").fetchall()
    return page(request, "matters.html", person=p, matters=rows)


@app.get("/matters/{mid}", response_class=HTMLResponse)
def matter(request: Request, mid: str):
    p = person_from(request)
    mid = as_uuid(mid)
    with db() as c:
        m = c.execute("select * from matter where id = %s", (mid,)).fetchone()
        if not m:
            raise Gone()
        recs = c.execute("""select r.id, r.official_ref, r.title, r.kind, r.recorded_date, r.pages, r.coverage, r.excuse,
                                   cv.card->>'one_line' as one_line, cv.card->>'id' as local_id,
                                   cv.card->'where_it_stands'->>'status' as status
                            from record r left join card_version cv on cv.id = r.current_card_version
                            where r.matter_id = %s
                            order by (r.coverage = 'carded') desc, r.recorded_date nulls last, r.official_ref""",
                         (mid,)).fetchall()
        log(c, p["id"], "view_card", f"matter:{mid}", request)
    carded = [r for r in recs if r["coverage"] == "carded"]
    aside = [r for r in recs if r["coverage"] != "carded"]
    return page(request, "matter.html", person=p, m=m, carded=carded, aside=aside)


def _link(kind, rid, n, gen, pid):
    tok = signer("link").dumps({"k": kind, "r": rid, "n": n, "g": gen, "p": str(pid)})
    return tok


def _read_link(tok, kind, pid):
    try:
        d = signer("link").loads(tok, max_age=LINK_SECONDS)
    except BadSignature:
        raise Gone()
    if d.get("k") != kind or d.get("p") != str(pid):
        raise Gone()
    return d


@app.get("/records/{rid}", response_class=HTMLResponse)
def record(request: Request, rid: str):
    p = person_from(request)
    rid = as_uuid(rid)
    with db() as c:
        r = c.execute("""select r.*, cv.card, cv.version as card_version_no, cv.approved_at as card_approved_at,
                                m.name as matter_name, m.id as matter_id
                         from record r join matter m on m.id = r.matter_id
                         left join card_version cv on cv.id = r.current_card_version
                         where r.id = %s""", (rid,)).fetchone()
        if not r:
            log(c, p["id"], "refused", f"record:{rid}", request)
            raise Gone()
        views = c.execute("select page, generation from page_view where record_id = %s order by page", (rid,)).fetchall()
        linked = {}
        card = r["card"] or {}
        wanted = [s.split(" ")[0] for s in card.get("connected_records", [])]
        if wanted:
            for row in c.execute("""select r.id, cv.card->>'id' as local_id from record r
                                    join card_version cv on cv.id = r.current_card_version
                                    where r.matter_id = %s and cv.card->>'id' = any(%s)""", (r["matter_id"], wanted)):
                linked[row["local_id"]] = row["id"]
        log(c, p["id"], "view_card", f"record:{rid}", request)
    imgs = [{"n": v["page"], "src": "/img/" + _link("img", rid, v["page"], v["generation"], p["id"])} for v in views]
    has_original = store.exists(r["bucket_object"], r["generation"])
    return page(request, "record.html", person=p, r=r, card=card, imgs=imgs, linked=linked, has_original=has_original)


@app.get("/img/{tok}")
def page_image(request: Request, tok: str):
    p = person_from(request)
    d = _read_link(tok, "img", p["id"])
    with db() as c:
        v = c.execute("select bucket_object, generation from page_view where record_id = %s and page = %s and generation = %s",
                      (d["r"], d["n"], d["g"])).fetchone()
        if not v:
            raise Gone()
        try:
            data = store.get(v["bucket_object"], v["generation"])
        except NotFound:
            raise Gone()
        log(c, p["id"], "view_page", f"record:{d['r']}:p{d['n']}", request)
    # Reading copy only: derived page image, shown inline, never offered as the record.
    return Response(data, media_type="image/jpeg",
                    headers={"Cache-Control": "private, no-store", "Content-Disposition": "inline"})


@app.post("/records/{rid}/download")
async def download_link(request: Request, rid: str):
    p = person_from(request)
    await check_csrf(request, p)
    rid = as_uuid(rid)
    with db() as c:
        r = c.execute("select id, generation from record where id = %s", (rid,)).fetchone()
    if not r:
        raise Gone()
    tok = _link("dl", rid, 0, r["generation"], p["id"])
    return JSONResponse({"url": f"/dl/{tok}?generation={r['generation']}", "expires_in": LINK_SECONDS})


@app.get("/dl/{tok}")
def download(request: Request, tok: str, generation: int):
    p = person_from(request)
    d = _read_link(tok, "dl", p["id"])
    if d["g"] != generation:
        raise Gone()
    with db() as c:
        r = c.execute("select id, official_ref, sha256, bucket_object, generation from record where id = %s and generation = %s",
                      (d["r"], generation)).fetchone()
        if not r:
            raise Gone()
        try:
            data = store.get(r["bucket_object"], r["generation"])
        except NotFound:
            raise Gone()
        ok = hashlib.sha256(data).hexdigest() == r["sha256"]
        c.execute("insert into custody_check (record_id, kind, sha256_ok) values (%s, 'download', %s)", (r["id"], ok))
        if not ok:
            log(c, p["id"], "refused", f"download:{r['id']}:hash", request)
            return page(request, "notfound.html", status=409, custody_failed=True)
        log(c, p["id"], "download", f"record:{r['id']}", request,
            link_expires=datetime.now(timezone.utc) + timedelta(seconds=LINK_SECONDS))
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", r["official_ref"]).strip("-") + ".pdf"
    return Response(data, media_type="application/pdf", headers={
        "Content-Disposition": f'attachment; filename="{name}"',
        "X-Record-SHA256": r["sha256"], "Cache-Control": "private, no-store"})


@app.get("/search", response_class=HTMLResponse)
def search_form(request: Request):
    p = person_from(request)
    return page(request, "search.html", person=p, q="", hits=None)


def _snippet(raw: str) -> Markup:
    safe = html.escape(re.sub(r"\s+", " ", raw))
    return Markup(safe.replace("[[", "<mark>").replace("]]", "</mark>"))


@app.post("/search", response_class=HTMLResponse)
async def search(request: Request):
    p = person_from(request)
    await check_csrf(request, p)
    q = ((await request.form()).get("q") or "").strip()[:200]
    hits = []
    with db() as c:
        if q:
            rows = c.execute("""
                with q as (select websearch_to_tsquery('english', %(q)s) as tq)
                select r.id, r.title, r.official_ref, pt.page,
                       ts_headline('english', pt.body, q.tq,
                         'StartSel=[[,StopSel=]],MaxFragments=2,MaxWords=20,MinWords=8') as snip,
                       ts_rank(pt.tsv, q.tq) as rank
                from page_text pt join record r on r.id = pt.record_id, q
                where pt.tsv @@ q.tq
                order by rank desc limit 60""", {"q": q}).fetchall()
            hits = [{**h, "snip": _snippet(h["snip"])} for h in rows]
        # The words go in the firm's own access log (they can see what their people searched),
        # never in the request URL, so they stay out of the platform's request logs.
        log(c, p["id"], "search", None, request, words=q)
    return page(request, "search.html", person=p, q=q, hits=hits)


# ---------- firm admin ----------

@app.get("/people", response_class=HTMLResponse)
def people(request: Request):
    p = person_from(request)
    if p["role"] != "firm_admin":
        raise Gone()
    with db() as c:
        rows = c.execute("select id, email, role, revoked_at from person order by revoked_at nulls first, email").fetchall()
    return page(request, "people.html", person=p, people=rows)


@app.post("/people/{pid}/revoke")
async def revoke(request: Request, pid: str):
    p = person_from(request)
    await check_csrf(request, p)
    if p["role"] != "firm_admin":
        raise Gone()
    pid = as_uuid(pid)
    if pid == str(p["id"]):
        raise Gone()
    with db() as c:
        c.execute("update person set revoked_at = now() where id = %s and revoked_at is null", (pid,))
        log(c, p["id"], "revoke", f"person:{pid}", request)
    return RedirectResponse("/people", status_code=303)
