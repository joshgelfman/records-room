"""Firm A's credentials must be refused by firm B's database and bucket, in every direction.
Needs RR_STACKS (two deployed stacks: canary-llp and canary-two). Fails until Phase 1 builds them."""
import itertools
import pytest
from conftest import load_stacks


def pairs():
    stacks = load_stacks()
    assert len(stacks) >= 2, "need at least two stacks for the cross-stack test"
    return list(itertools.permutations(stacks, 2))


def test_db_credentials_refused_across_stacks():
    import psycopg
    for a, b in pairs():
        for role in ("app", "publisher"):
            url = b["db_host_url"].replace("CREDENTIALS", a["db_credentials"][role])
            with pytest.raises(psycopg.OperationalError):
                psycopg.connect(url, connect_timeout=10).close()


def test_bucket_access_refused_across_stacks():
    if all(s.get("local") for s in load_stacks()):
        pytest.skip("local stacks keep objects in separate folders; the bucket test needs the cloud stacks")
    from google.cloud import storage            # noqa: PLC0415 (installed in Phase 1)
    from google.api_core.exceptions import Forbidden
    for a, b in pairs():
        for identity in ("service", "publisher"):
            client = storage.Client.from_service_account_info(a["impersonation"][identity])
            with pytest.raises(Forbidden):
                list(client.bucket(b["bucket"]).list_blobs(max_results=1))


def test_app_refuses_wrong_stack_identity():
    """Each stack's /healthz must report its own firm slug; a deploy pointed at the wrong database must not be healthy."""
    import urllib.request, json
    for s in load_stacks():
        with urllib.request.urlopen(s["portal_url"] + "/healthz", timeout=10) as r:
            assert json.load(r)["firm"] == s["firm_slug"]
