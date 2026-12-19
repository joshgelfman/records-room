"""The portal refuses to start when pointed at the wrong firm or given a role that could skip row security."""
import pytest

from rr.app import startup_checks
from rr.config import Settings


def settings(url, slug="canary-llp"):
    return Settings(firm_slug=slug, database_url=url, storage_dir="/tmp/rr-unused", secret=b"x" * 32,
                    kill_file="/tmp/rr-unused/KILL", cookie_secure=True)


def test_starts_on_its_own_stack(fresh_db):
    startup_checks(settings(fresh_db("rr_app")))


def test_refuses_another_firms_database(fresh_db):
    with pytest.raises(SystemExit, match="stack identity mismatch"):
        startup_checks(settings(fresh_db("rr_app"), slug="some-other-firm"))


def test_refuses_a_role_that_can_bypass_rls(fresh_db):
    with pytest.raises(SystemExit, match="bypass"):
        startup_checks(settings(fresh_db()))           # the superuser admin URL


def test_refuses_a_role_that_can_write_content(fresh_db):
    with pytest.raises(SystemExit, match="read-only"):
        startup_checks(settings(fresh_db("rr_publisher")))
