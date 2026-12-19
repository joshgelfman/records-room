"""The portal: one firm per process, read-only on content, every served request written to the access log.

Run:  RR_FIRM_SLUG=... RR_DATABASE_URL=... RR_STORAGE_DIR=... RR_SECRET_FILE=... RR_KILL_FILE=... \
      uvicorn rr.app:app
"""
import hashlib
import hmac
import html
import os
import re
import secrets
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
from markupsafe import Markup, escape
from psycopg.rows import dict_row

from .config import Settings
from .storage import LocalStore, NotFound

HERE = os.path.dirname(__file__)
SESSION_HOURS = 12
LINK_SECONDS = 300
DEMO_SEED = "demo seed, not a review"     # what tools/demo_publish.py writes; shown as a banner, never hidden
TRIES_PER_EMAIL_AND_IP = 5                # per 15 minutes
TRIES_PER_EMAIL = 30                      # per 24 hours, from anywhere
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
        if os.environ.get("RR_LOCAL_FACTORS") != "1" and c.execute("select exists (select 1 from person_factor)").fetchone()[0]:
            raise SystemExit("refusing to start: authenticator seeds are stored in the database; only local stacks may do that")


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


def csrf_for(session_sha) -> str:
    return hmac.new(S.secret, f"csrf:{session_sha}".encode(), hashlib.sha256).hexdigest()[:32]


def token_sha(tok: str) -> str:
    return hashlib.sha256(tok.encode()).hexdigest()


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


def current_person(request: Request):
    """The signed-in person, or None. A session counts only while its row is open, unexpired, and the
    person is approved and not revoked: sign-out, revoke and the kill switch all end it in the database."""
    tok = request.cookies.get("rr")
    if not tok:
        return None
    try:
        raw = signer("session").loads(tok, max_age=SESSION_HOURS * 3600)
    except BadSignature:
        return None
    sha = token_sha(raw)
    with db() as c:
        p = c.execute("""select p.id, p.email, p.role from portal_session s join person p on p.id = s.person_id
                         where s.token_sha256 = %s and s.ended_at is null and s.expires_at > now()
                           and p.revoked_at is null and p.approved_by_josh_at is not null""", (sha,)).fetchone()
    if p:
        p["session"] = sha
        p["csrf"] = csrf_for(sha)
    return p


def person_from(request: Request):
    p = current_person(request)
    if not p:
        raise SignedOut()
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


_kill_seen = {"mtime": None}


def _end_sessions_once():
    """The kill switch ends every open session, once per throw, so nobody walks back in when it lifts.
    If the database is down the maintenance page still renders; the next request tries again."""
    try:
        mtime = os.stat(S.kill_file).st_mtime
    except OSError:
        return
    if _kill_seen["mtime"] == mtime:
        return
    try:
        with db() as c:
            c.execute("update portal_session set ended_at = now(), ended_why = 'kill_switch' where ended_at is null")
        _kill_seen["mtime"] = mtime
    except psycopg.Error:
        pass


@app.middleware("http")
async def guard(request: Request, call_next):
    if S and os.path.exists(S.kill_file) and request.url.path != "/healthz":
        _end_sessions_once()
        resp = page(request, "maintenance.html", status=503)
        resp.headers["Retry-After"] = "3600"
    else:
        resp = await call_next(request)
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("Referrer-Policy", "no-referrer")
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("Content-Security-Policy",
                            "default-src 'self'; img-src 'self'; style-src 'self'; script-src 'self'; frame-ancestors 'none'")
    return resp


@app.exception_handler(Gone)
async def _gone(request, _e):
    p = current_person(request)
    if p:       # a signed-in person asked for something they can't have: that goes in the trail
        with db() as c:
            log(c, p["id"], "refused", f"{request.method} {request.url.path[:200]}", request)
    return page(request, "notfound.html", status=404)


@app.exception_handler(SignedOut)
async def _signed_out(request, _e):
    return page(request, "signin.html", status=401, error=None, email="")


# ---------- sign in ----------

@app.get("/healthz")
def healthz():
    return {"firm": S.firm_slug, "maintenance": os.path.exists(S.kill_file)}


@app.get("/signin", response_class=HTMLResponse)
def signin_form(request: Request):
    return page(request, "signin.html", error=None, email="")


def _code_step(secret: str, code: str, last_step: int):
    """The time step this code belongs to (current one or either neighbour), if it's newer than the last one used."""
    totp, now = pyotp.TOTP(secret), int(time.time())
    for offset in (0, -1, 1):
        step = now // 30 + offset
        if step > last_step and hmac.compare_digest(totp.at(step * 30), code):
            return step
    return None


@app.post("/signin")
def signin(request: Request, email: str = Form(...), code: str = Form(...)):
    email = email.strip().lower()[:200]
    code = re.sub(r"\s", "", code)[:8]
    ip = request.client.host if request.client else None
    with db() as c:
        tries = c.execute("""select count(*) filter (where ip is not distinct from %s and at > now() - interval '15 minutes') as near,
                                    count(*) as day from signin_attempt
                             where email = %s and not ok and at > now() - interval '24 hours'""", (ip, email)).fetchone()
        near, day = tries["near"], tries["day"]
        p = c.execute("""select p.id, f.totp_secret, f.last_step from person p join person_factor f on f.person_id = p.id
                         where lower(p.email) = %s and p.revoked_at is null and p.approved_by_josh_at is not null""",
                      (email,)).fetchone()
        limited = near >= TRIES_PER_EMAIL_AND_IP or day >= TRIES_PER_EMAIL
        step = None if limited or not p else _code_step(p["totp_secret"], code, p["last_step"])
        if step is not None:
            try:
                c.execute("update person_factor set last_step = %s where person_id = %s", (step, p["id"]))
            except psycopg.Error:
                step = None           # another sign-in used this code first
        c.execute("insert into signin_attempt (email, ip, ok) values (%s, %s, %s)", (email, ip, step is not None))
        if step is None:
            log(c, p["id"] if p else None, "refused", "sign_in", request)
            msg = "Too many tries. Wait 15 minutes." if limited else "That email and code don't match."
            return page(request, "signin.html", status=401, error=msg, email=email)
        raw = secrets.token_urlsafe(32)
        c.execute("insert into portal_session (token_sha256, person_id, expires_at) values (%s, %s, now() + %s * interval '1 hour')",
                  (token_sha(raw), p["id"], SESSION_HOURS))
        log(c, p["id"], "sign_in", None, request)
    resp = RedirectResponse("/matters", status_code=303)
    resp.set_cookie("rr", signer("session").dumps(raw), max_age=SESSION_HOURS * 3600,
                    httponly=True, secure=S.cookie_secure, samesite="strict")
    return resp


@app.post("/signout")
async def signout(request: Request):
    p = person_from(request)
    await check_csrf(request, p)
    with db() as c:
        c.execute("update portal_session set ended_at = now(), ended_why = 'sign_out' where token_sha256 = %s", (p["session"],))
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


TABS = [("review", "Independent review"), ("upfront", "Upfront"), ("risks", "Key Risks"), ("uses", "Use Options"), ("needed", "Still needed"),
        ("checks", "Site Checks"), ("studies", "Maps & Studies"), ("history", "History"), ("sources", "Sources")]
_CITE = re.compile(r"\{([A-Z]-[0-9]{2,4})\}")


def render_body(body, refs):
    """Section text -> safe HTML. Escapes everything first; then blank lines = paragraphs, "- " = bullets,
    {R-0010} = a link to that record (only refs of this matter; the database refuses any other)."""
    def cites(t):
        return _CITE.sub(lambda m: (f'<a class="cite" href="/records/{refs[m.group(1)]}">{m.group(1)}</a>'
                                    if m.group(1) in refs else m.group(1)), t)
    out = []
    for block in str(escape(body)).split("\n\n"):
        lines = [ln for ln in block.split("\n") if ln.strip()]
        if lines and all(ln.startswith("- ") for ln in lines):
            out.append("<ul>" + "".join(f"<li>{cites(ln[2:])}</li>" for ln in lines) + "</ul>")
        elif lines:
            out.append("<p>" + cites(" ".join(lines)) + "</p>")
    return Markup("".join(out))


@app.get("/matters/{mid}", response_class=HTMLResponse)
def matter(request: Request, mid: str, tab: str = "upfront"):
    p = person_from(request)
    mid = as_uuid(mid)
    with db() as c:
        m = c.execute("select * from matter where id = %s", (mid,)).fetchone()
        if not m:
            raise Gone()
        recs = c.execute("""select r.id, r.official_ref, r.title, r.kind, r.recorded_date, r.pages, r.coverage, r.excuse,
                                   r.binder_ref, r.tab,
                                   cv.card->>'one_line' as one_line, cv.card->>'id' as local_id,
                                   cv.card->'where_it_stands'->>'status' as status
                            from record r left join card_version cv on cv.id = r.current_card_version
                            where r.matter_id = %s
                            order by (r.coverage = 'carded') desc, r.recorded_date nulls last, r.official_ref""",
                         (mid,)).fetchall()
        sections = c.execute("""select id, tab, position, heading, body, fig_object, fig_generation, fig_subhead, fig_source
                                from binder_section where matter_id = %s order by tab, position""", (mid,)).fetchall()
        log(c, p["id"], "view_card", f"matter:{mid}", request)
    carded = [r for r in recs if r["coverage"] == "carded"]
    aside = [r for r in recs if r["coverage"] != "carded"]
    demo = m["published_by"] == DEMO_SEED
    if not sections:   # binders loaded before the tabbed template: one ledger
        return page(request, "matter.html", person=p, m=m, carded=carded, aside=aside, demo=demo)
    tab = tab if tab in dict(TABS) else "upfront"
    refs = {r["binder_ref"]: r["id"] for r in recs if r["binder_ref"]}
    for r in aside:      # set-aside records sit behind the tab the publisher gave them (Sources if none)
        r["tab"] = r["tab"] if r["tab"] in dict(TABS) else "sources"
    counts = {t: sum(1 for r in recs if r["tab"] == t) for t, _ in TABS}        # records behind each tab
    has = {t: counts[t] or any(s["tab"] == t for s in sections) for t, _ in TABS}
    order = {t: i for i, (t, _) in enumerate(TABS)}
    figno = {s["id"]: n for n, s in enumerate(sorted((s for s in sections if s["fig_object"]),
                                                      key=lambda s: (order[s["tab"]], s["position"])), 1)}
    here = [{"heading": s["heading"], "html": render_body(s["body"], refs),
             "fig": s["fig_object"] and {"n": figno[s["id"]], "subhead": s["fig_subhead"], "source": s["fig_source"],
                                          "src": "/fig/" + _link("fig", str(s["id"]), 0, s["fig_generation"], p["id"])}}
            for s in sections if s["tab"] == tab]
    behind = [r for r in carded if r["tab"] == tab]
    return page(request, "binder.html", person=p, m=m, tabs=TABS, tab=tab, tabname=dict(TABS)[tab], counts=counts, has=has,
                sections=here, behind=behind, aside=[r for r in aside if r["tab"] == tab], n_carded=len(carded),
                n_aside=len(aside), demo=demo)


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
                                m.name as matter_name, m.id as matter_id, m.published_by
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
    return page(request, "record.html", person=p, r=r, card=card, imgs=imgs, linked=linked, has_original=has_original,
                demo=r["published_by"] == DEMO_SEED)


@app.get("/fig/{tok}")
def figure_image(request: Request, tok: str):
    p = person_from(request)
    d = _read_link(tok, "fig", p["id"])
    with db() as c:
        f = c.execute("select fig_object, fig_generation, fig_sha256 from binder_section where id = %s and fig_generation = %s",
                      (d["r"], d["g"])).fetchone()
        if not f:
            raise Gone()
        try:
            data = store.get(f["fig_object"], f["fig_generation"])
        except NotFound:
            raise Gone()
        if hashlib.sha256(data).hexdigest() != f["fig_sha256"]:
            raise Gone()
        log(c, p["id"], "view_page", f"figure:{d['r']}", request)
    kind = "image/png" if data[:4] == b"\x89PNG" else "image/jpeg"
    return Response(data, media_type=kind, headers={"Cache-Control": "private, no-store", "Content-Disposition": "inline"})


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
            return page(request, "notfound.html", status=409, person=p, custody_failed=True)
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
        c.execute("update portal_session set ended_at = now(), ended_why = 'revoked' where person_id = %s and ended_at is null", (pid,))
        log(c, p["id"], "revoke", f"person:{pid}", request)
    return RedirectResponse("/people", status_code=303)
