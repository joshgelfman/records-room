"""Read-side canary, run on every deploy and nightly against the canary stacks.
Signs in with a real authenticator code (seed from Secret Manager), never a bypass. Fails until Phase 1."""
import pytest
from conftest import load_stacks


@pytest.fixture(scope="module")
def stacks():
    return load_stacks()


def test_signed_out_gets_nothing(stacks):
    import urllib.request, urllib.error
    for s in stacks:
        for path in ("/", "/matters", "/search", "/records/" + s["canary_record_id"]):
            try:
                urllib.request.urlopen(s["portal_url"] + path, timeout=10)
                pytest.fail(f"{s['firm_slug']}{path} served content while signed out")
            except urllib.error.HTTPError as e:
                assert e.code in (302, 401, 403)


def test_other_firms_ids_look_like_random_ids(stacks, session_for):
    a, b = stacks[0], stacks[1]
    sess = session_for(a)
    other = sess.get(f"/records/{b['canary_record_id']}")
    random = sess.get("/records/00000000-0000-4000-8000-000000000000")
    assert other.status_code == random.status_code == 404
    assert other.text == random.text


def test_canary_words_never_cross(stacks, session_for):
    for a, b in [(stacks[0], stacks[1]), (stacks[1], stacks[0])]:
        sess = session_for(a)
        own = sess.post("/search", data={"q": a["canary_word"]}).text       # control: search works on your own room
        assert a["canary_record_id"] in own
        r = sess.post("/search", data={"q": b["canary_word"]})
        shown = r.text.replace(f'value="{b["canary_word"]}"', "")             # the search box echoes what was typed
        assert b["canary_word"] not in shown and b["canary_record_id"] not in shown


def test_search_words_not_in_request_logs(stacks, session_for, request_log_lines):
    s = stacks[0]
    session_for(s).post("/search", data={"q": s["canary_word"]})
    assert not any(s["canary_word"] in line for line in request_log_lines(s))


def test_revoked_person_locked_out_within_60s(stacks, session_for, revoke):
    s = stacks[0]
    sess = session_for(s, person="revoke-me")
    assert sess.get("/matters").status_code == 200
    revoke(s, "revoke-me")                       # same path Josh and the firm admin use
    import time; time.sleep(60)
    assert sess.get("/matters").status_code in (302, 401, 403)


def test_download_links_expire_and_pin_generation(stacks, session_for):
    s = stacks[0]
    link = session_for(s).post(f"/records/{s['canary_record_id']}/download").json()
    assert "generation=" in link["url"]
    assert link["expires_in"] <= 300


def test_every_served_request_is_logged(stacks, session_for, request_log_lines, access_log_count):
    s = stacks[0]
    before = access_log_count(s)
    sess = session_for(s)
    for _ in range(10):
        sess.get(f"/records/{s['canary_record_id']}")
    served = sum(1 for l in request_log_lines(s) if s["canary_record_id"] in l)
    assert access_log_count(s) - before >= served >= 10


def test_kill_switch_takes_every_stack_offline(stacks, fire_kill_switch, restore_all):
    import urllib.request, urllib.error
    fire_kill_switch(reason="drill")
    try:
        for s in stacks:
            with pytest.raises(urllib.error.HTTPError) as e:         # 503 with Retry-After, so monitors see it
                urllib.request.urlopen(s["portal_url"] + "/", timeout=10)
            assert e.value.code == 503 and "maintenance" in e.value.read().decode().lower()
    finally:
        restore_all()
