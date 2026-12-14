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
        c.execute((ROOT / "schema/002_roles.sql").read_text())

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


def _phase1(name):
    @pytest.fixture
    def f():
        pytest.fail(f"{name}: not built yet (Phase 1)")
    return f


session_for = _phase1("session_for (real sign-in with an authenticator code)")
request_log_lines = _phase1("request_log_lines (Cloud Run request log reader)")
access_log_count = _phase1("access_log_count")
revoke = _phase1("revoke (same path Josh and the firm admin use)")
fire_kill_switch = _phase1("fire_kill_switch")
restore_all = _phase1("restore_all")
