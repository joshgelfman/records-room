"""Sessions, sign-in and the refusal trail (independent review findings on rr/app.py). Runs on the local canary stacks."""
import pathlib
import httpx
import pyotp
import pytest
from conftest import _mint, _secrets, load_stacks


@pytest.fixture(scope="module")
def stack():
    return load_stacks()[0]


def _admin(stack, sql, args=()):
    import psycopg
    with psycopg.connect(_secrets(stack)["admin_url"], autocommit=True) as c:
        cur = c.execute(sql, args)
        return cur.fetchall() if cur.description else None


def test_sign_out_ends_the_session_server_side(stack, session_for):
    sess = session_for(stack, person="fresh")
    cookie = sess.c.cookies.get("rr")
    assert sess.post("/signout").status_code in (200, 303)
    stolen = httpx.Client(base_url=stack["portal_url"], cookies={"rr": cookie})
    assert stolen.get("/matters").status_code == 401


def test_a_code_works_once(stack):
    email, seed = _mint(stack, "fresh")
    code = pyotp.TOTP(seed).now()
    first = httpx.post(stack["portal_url"] + "/signin", data={"email": email, "code": code})
    second = httpx.post(stack["portal_url"] + "/signin", data={"email": email, "code": code})
    assert first.status_code == 303 and second.status_code == 401


def test_person_not_approved_by_josh_cannot_sign_in(stack):
    email, seed = _mint(stack, "fresh")
    _admin(stack, "update person set approved_by_josh_at = null where email = %s", (email,))
    r = httpx.post(stack["portal_url"] + "/signin", data={"email": email, "code": pyotp.TOTP(seed).now()})
    assert r.status_code == 401


def test_guessing_is_limited_per_email_and_ip(stack):
    email, seed = _mint(stack, "fresh")
    for _ in range(5):
        httpx.post(stack["portal_url"] + "/signin", data={"email": email, "code": "000000"})
    r = httpx.post(stack["portal_url"] + "/signin", data={"email": email, "code": pyotp.TOTP(seed).now()})
    assert r.status_code == 401 and "Too many tries" in r.text


def test_refusals_are_logged(stack, session_for, access_log_count):
    sess = session_for(stack)                  # a viewer
    before = _admin(stack, "select count(*) from access_log where action = 'refused'")[0][0]
    assert sess.get("/people").status_code == 404
    assert sess.get("/matters/not-a-uuid").status_code == 404
    assert sess.get("/img/forged-token").status_code == 404
    assert _admin(stack, "select count(*) from access_log where action = 'refused'")[0][0] - before >= 3


def test_kill_switch_ends_sessions_and_answers_503(stack, session_for):
    sess = session_for(stack, person="fresh")
    kill = pathlib.Path(stack["kill_file"])
    kill.write_text("drill")
    try:
        r = sess.get("/matters")
        assert r.status_code == 503 and "maintenance" in r.text.lower()
        assert "default-src 'self'" in r.headers["content-security-policy"]
    finally:
        kill.unlink(missing_ok=True)
        import conftest
        conftest._sessions.clear()
    assert sess.get("/matters").status_code == 401           # has to sign in again
