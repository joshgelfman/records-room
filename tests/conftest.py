"""Shared fixtures. Schema tests need a throwaway Postgres: set RR_TEST_ADMIN_URL to a superuser URL
on a local or seed-only server (never a firm's stack). Stack and portal tests read RR_STACKS (see stacks.example.json)."""
import json, os, pathlib, uuid
import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session")
def admin_url():
    url = os.environ.get("RR_TEST_ADMIN_URL")
    if not url:
        pytest.fail("RR_TEST_ADMIN_URL not set: schema tests need a throwaway Postgres")
    return url


@pytest.fixture(scope="session")
def fresh_db(admin_url):
    """Create a new database, roles and schema; yield (url_for_role, dbname)."""
    import psycopg
    name = "rr_test_" + uuid.uuid4().hex[:8]
    pw = uuid.uuid4().hex
    with psycopg.connect(admin_url, autocommit=True) as c:
        c.execute(f'create database "{name}"')
        for r in ("rr_owner", "rr_publisher", "rr_app"):
            c.execute(f"do $$ begin if not exists (select 1 from pg_roles where rolname='{r}') then "
                      f"create role {r} login nosuperuser nobypassrls password '{pw}'; "
                      f"else alter role {r} password '{pw}'; end if; end $$")
    base = admin_url.rsplit("/", 1)[0]
    with psycopg.connect(f"{base}/{name}", autocommit=True) as c:
        c.execute((ROOT / "schema/001_init.sql").read_text())
        c.execute("insert into stack_identity (firm_slug) values ('canary-llp')")
        for f in sorted((ROOT / "schema").glob("0*.sql"))[1:]:   # 002 onward, after stack_identity
            c.execute(f.read_text())

    def url(role=None):
        if role is None:
            return f"{base}/{name}"
        host = base.split("@", 1)[1]
        return f"postgresql://{role}:{pw}@{host}/{name}"

    yield url
    with psycopg.connect(admin_url, autocommit=True) as c:
        c.execute(f'drop database "{name}" with (force)')


def load_stacks():
    """RR_STACKS = path to JSON describing deployed stacks (canary + second synthetic firm)."""
    p = os.environ.get("RR_STACKS")
    if not p or not pathlib.Path(p).exists():
        pytest.fail("RR_STACKS not set: no deployed stacks yet (Phase 1 builds them)")
    return json.loads(pathlib.Path(p).read_text())


class Session:
    """A signed-in browser for one person on one stack: real email + authenticator code, no bypass."""

    def __init__(self, stack, email, seed):
        import httpx, pyotp, re
        self.c = httpx.Client(base_url=stack["portal_url"], timeout=20)
        import time
        for _ in range(2):      # a code works once; if this step's code was used, wait for the next one
            r = self.c.post("/signin", data={"email": email, "code": pyotp.TOTP(seed).now()}, follow_redirects=True)
            if r.status_code == 200:
                break
            time.sleep(31 - time.time() % 30)
        assert r.status_code == 200, f"sign-in failed for {email} on {stack['firm_slug']}"
        self.c.headers["X-CSRF"] = re.search(r'name="csrf" content="([^"]+)"', r.text).group(1)

    def get(self, path, **kw):
        return self.c.get(path, **kw)

    def post(self, path, **kw):
        return self.c.post(path, **kw)


def _secrets(stack):
    if not stack.get("local"):
        pytest.fail("cloud stacks read seeds from Secret Manager: not built yet")
    return json.loads(pathlib.Path(stack["secrets_path"]).read_text())


_minted = {}


def _mint(stack, who):
    """A brand-new invited person for tests that use one up (revoke), so reruns start clean."""
    import psycopg, pyotp
    email, seed = f"{who}-{uuid.uuid4().hex[:8]}@{stack['firm_slug']}.test", pyotp.random_base32()
    with psycopg.connect(_secrets(stack)["admin_url"], autocommit=True) as c:
        pid = c.execute("insert into person (email, role, totp_enrolled, invited_by, approved_by_josh_at) "
                        "values (%s, 'viewer', true, 'test harness', now()) returning id", (email,)).fetchone()[0]
        c.execute("insert into person_factor (person_id, totp_secret) values (%s, %s)", (pid, seed))
    _minted[(stack["firm_slug"], who)] = (email, seed)
    return email, seed


def _person(stack, who):
    if (stack["firm_slug"], who) in _minted:
        return _minted[(stack["firm_slug"], who)]
    people = _secrets(stack)["people"]
    email = next(e for e in people if e.split("@")[0] == who)
    return email, people[email]["totp_seed"]


_sessions = {}
FRESH = ("revoke-me", "fresh")       # people minted new each time, for tests that use a person up


@pytest.fixture
def session_for():
    def make(stack, person="canary"):
        if person in FRESH:
            return Session(stack, *_mint(stack, person))
        key = (stack["firm_slug"], person)
        if key not in _sessions:                       # codes are one-time, so reuse one sign-in per person
            _sessions[key] = Session(stack, *_person(stack, person))
        return _sessions[key]
    return make


@pytest.fixture
def request_log_lines():
    """Request log lines written since this test started (the platform's log, not the firm's access log)."""
    start = {}
    for s in load_stacks():
        if s.get("local"):
            start[s["firm_slug"]] = pathlib.Path(s["server_log"]).stat().st_size

    def read(stack):
        if not stack.get("local"):
            pytest.fail("Cloud Run request log reader: not built yet")
        with open(stack["server_log"], "rb") as f:
            f.seek(start[stack["firm_slug"]])
            return f.read().decode(errors="ignore").splitlines()
    return read


@pytest.fixture
def access_log_count():
    def count(stack):
        import psycopg
        with psycopg.connect(_secrets(stack)["admin_url"]) as c:
            return c.execute("select count(*) from access_log").fetchone()[0]
    return count


@pytest.fixture
def revoke(session_for):
    """Same path the firm admin uses: the Revoke button on the People page."""
    def do(stack, who):
        import re
        email, _ = _person(stack, who)
        admin = session_for(stack, person="admin")
        page = admin.get("/people").text
        pid = re.search(r"<td>" + re.escape(email) + r"</td>.*?/people/([0-9a-f-]+)/revoke", page, re.S).group(1)
        assert admin.post(f"/people/{pid}/revoke").status_code in (200, 303)
    return do


@pytest.fixture
def fire_kill_switch():
    def fire(reason):
        for s in load_stacks():
            pathlib.Path(s["kill_file"]).write_text(reason)
    return fire


@pytest.fixture
def restore_all():
    def restore():
        for s in load_stacks():
            pathlib.Path(s["kill_file"]).unlink(missing_ok=True)
        _sessions.clear()                 # the kill switch ended every session; sign in again after it
    return restore
