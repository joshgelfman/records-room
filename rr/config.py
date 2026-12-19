"""Settings come from the environment, one firm per process. Nothing here has a default that could
point a firm's portal at another firm's stack."""
import os
import pathlib
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    firm_slug: str          # must equal stack_identity.firm_slug in the database, or the app won't start
    database_url: str       # the rr_app role on this firm's database
    storage_dir: str        # this firm's object store
    secret: bytes           # signs session cookies and short-lived page and download links
    kill_file: str          # if this file exists, every page shows maintenance
    cookie_secure: bool

    @classmethod
    def from_env(cls):
        need = ["RR_FIRM_SLUG", "RR_DATABASE_URL", "RR_STORAGE_DIR", "RR_SECRET_FILE", "RR_KILL_FILE"]
        missing = [k for k in need if not os.environ.get(k)]
        if missing:
            raise SystemExit(f"missing settings: {', '.join(missing)}")
        secret = pathlib.Path(os.environ["RR_SECRET_FILE"]).read_bytes().strip()
        if len(secret) < 32:
            raise SystemExit("RR_SECRET_FILE must hold at least 32 bytes")
        return cls(
            firm_slug=os.environ["RR_FIRM_SLUG"],
            database_url=os.environ["RR_DATABASE_URL"],
            storage_dir=os.environ["RR_STORAGE_DIR"],
            secret=secret,
            kill_file=os.environ["RR_KILL_FILE"],
            cookie_secure=os.environ.get("RR_COOKIE_SECURE", "1") != "0",
        )
