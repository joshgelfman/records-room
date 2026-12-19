"""Make a firm stack on this machine: its own Postgres cluster (stands in for the firm's Neon project),
its own object store (stands in for its bucket), its own secrets. One stack per firm, nothing shared.

    python3 tools/local_stack.py create --home ~/rr-stacks --slug canary-llp --name "Canary LLP" \
        --port 55501 --person admin@canary.test:firm_admin --person viewer@canary.test:viewer
    python3 tools/local_stack.py start  --home ~/rr-stacks --slug canary-llp --web-port 8501
    python3 tools/local_stack.py stop   --home ~/rr-stacks --slug canary-llp

Local and prototype use only. Stacks live outside the repo; secrets.json is chmod 600 and holds
the database passwords and each person's authenticator seed."""
import argparse
import json
import os
import pathlib
import secrets
import shutil
import signal
import subprocess
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]


def pg_bin(name):
    dirs = sorted(pathlib.Path("/usr/lib/postgresql").glob("*/bin"), reverse=True)
    dirs += [pathlib.Path(p) for p in ("/opt/homebrew/opt/postgresql@16/bin", "/usr/local/opt/postgresql@16/bin",
                                       "/Applications/Postgres.app/Contents/Versions/latest/bin")]
    for d in dirs:
        if (d / name).exists():
            return str(d / name)
    found = shutil.which(name)
    if not found:
        sys.exit(f"{name} not found: install PostgreSQL 16")
    return found


def run(cmd, **kw):
    subprocess.run(cmd, check=True, **kw)


def sh_user():
    """initdb refuses to run as root; in a root container run Postgres as the postgres user."""
    return ["su", "postgres", "-c"] if os.geteuid() == 0 else None


def as_pg(args, cwd=None):
    if sh_user():
        import shlex
        run(sh_user() + [" ".join(shlex.quote(a) for a in args)], cwd=cwd)
    else:
        run(args, cwd=cwd)


def stack_dir(home, slug):
    return pathlib.Path(home).expanduser().resolve() / slug


def create(a):
    import psycopg
    import pyotp
    d = stack_dir(a.home, a.slug)
    if d.exists():
        sys.exit(f"{d} exists; stacks are never overwritten")
    (d / "objects").mkdir(parents=True)
    os.chmod(d, 0o711)                 # the postgres user may pass through to pg/, nobody may list
    os.chmod(d / "objects", 0o700)
    pg = d / "pg"
    pg.mkdir()
    admin_pw = secrets.token_urlsafe(24)
    pwfile = d / ".admin_pw"
    pwfile.write_text(admin_pw)
    if sh_user():
        run(["chown", "-R", "postgres", str(d)])
    as_pg([pg_bin("initdb"), "-D", str(pg / "data"), "-U", "admin", "--pwfile", str(pwfile), "-A", "scram-sha-256"])
    pwfile.unlink()
    if sh_user():
        run(["chown", "-R", "postgres", str(pg)])
    as_pg([pg_bin("pg_ctl"), "-D", str(pg / "data"), "-l", str(pg / "log"), "-w",
           "-o", f"-p {a.port} -k /tmp -c listen_addresses=localhost", "start"])

    pw = {r: secrets.token_urlsafe(24) for r in ("owner", "publisher", "app")}
    admin = f"postgresql://admin:{admin_pw}@localhost:{a.port}/postgres"
    with psycopg.connect(admin, autocommit=True) as c:
        c.execute("create database rr")
        for r in pw:
            c.execute(f"create role rr_{r} login nosuperuser nobypassrls nocreaterole nocreatedb password '{pw[r]}'")
        c.execute("alter database rr owner to rr_owner")
    owner = f"postgresql://rr_owner:{pw['owner']}@localhost:{a.port}/rr"
    # pgcrypto needs a superuser to install; do it as admin, then hand the schema to rr_owner.
    with psycopg.connect(f"postgresql://admin:{admin_pw}@localhost:{a.port}/rr", autocommit=True) as c:
        c.execute("create extension if not exists pgcrypto")
        c.execute("alter schema public owner to rr_owner")
    with psycopg.connect(owner, autocommit=True) as c:
        c.execute((ROOT / "schema/001_init.sql").read_text())
        c.execute("insert into stack_identity (firm_slug) values (%s)", (a.slug,))
        for f in sorted((ROOT / "schema").glob("0*.sql"))[1:]:   # 002 onward, after stack_identity
            c.execute(f.read_text())
        people = {}
        for spec in a.person or []:
            email, role = spec.rsplit(":", 1)
            seed = pyotp.random_base32()
            pid = c.execute("insert into person (email, role, totp_enrolled, invited_by, approved_by_josh_at) "
                            "values (%s, %s, true, 'local_stack', now()) returning id", (email, role)).fetchone()[0]
            c.execute("insert into person_factor (person_id, totp_secret) values (%s, %s)", (pid, seed))
            people[email] = {"role": role, "totp_seed": seed,
                             "otpauth": pyotp.TOTP(seed).provisioning_uri(name=email, issuer_name=f"Records Room ({a.name})")}

    key = d / "session.key"
    key.touch(mode=0o600)
    key.write_text(secrets.token_urlsafe(48))
    info = {"firm_slug": a.slug, "firm_name": a.name, "db_port": a.port,
            "db_url": {r: f"postgresql://rr_{r}:{pw[r]}@localhost:{a.port}/rr" for r in pw},
            "admin_url": f"postgresql://admin:{admin_pw}@localhost:{a.port}/rr",
            "people": people}
    sf = d / "secrets.json"
    sf.write_text(json.dumps(info, indent=1))
    os.chmod(sf, 0o600)
    print(f"stack {a.slug} ready at {d}")
    for email, p in people.items():
        print(f"  {email} ({p['role']}): add to an authenticator app: {p['otpauth']}")


def load(home, slug):
    return json.loads((stack_dir(home, slug) / "secrets.json").read_text())


def env_for(home, slug):
    d = stack_dir(home, slug)
    s = load(home, slug)
    return {"RR_FIRM_SLUG": slug, "RR_FIRM_NAME": s["firm_name"], "RR_DATABASE_URL": s["db_url"]["app"],
            "RR_STORAGE_DIR": str(d / "objects"), "RR_SECRET_FILE": str(d / "session.key"),
            "RR_KILL_FILE": str(d / "KILL"), "RR_COOKIE_SECURE": "0", "RR_LOCAL_FACTORS": "1"}


def start(a):
    d = stack_dir(a.home, a.slug)
    s = load(a.home, a.slug)
    pg = d / "pg"
    status = [pg_bin("pg_ctl"), "-D", str(pg / "data"), "status"]
    if sh_user():
        status = sh_user() + [" ".join(status)]
    if subprocess.run(status, capture_output=True).returncode != 0:
        as_pg([pg_bin("pg_ctl"), "-D", str(pg / "data"), "-l", str(pg / "log"), "-w",
               "-o", f"-p {s['db_port']} -k /tmp -c listen_addresses=localhost", "start"])
    env = {**os.environ, **env_for(a.home, a.slug)}
    log = open(d / "server.log", "a")
    p = subprocess.Popen([sys.executable, "-m", "uvicorn", "rr.app:app", "--host", a.host, "--port", str(a.web_port),
                          "--no-server-header", "--proxy-headers"],
                         cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
    (d / "web.pid").write_text(str(p.pid))
    for _ in range(40):
        time.sleep(0.25)
        try:
            import urllib.request
            urllib.request.urlopen(f"http://127.0.0.1:{a.web_port}/healthz", timeout=1)
            print(f"{a.slug} portal on http://{a.host}:{a.web_port}")
            return
        except Exception:
            if p.poll() is not None:
                sys.exit(f"portal exited; see {d / 'server.log'}")
    sys.exit(f"portal did not answer; see {d / 'server.log'}")


def stop(a):
    d = stack_dir(a.home, a.slug)
    pidf = d / "web.pid"
    if pidf.exists():
        try:
            os.killpg(int(pidf.read_text()), signal.SIGTERM)
        except ProcessLookupError:
            pass
        pidf.unlink()
    as_pg([pg_bin("pg_ctl"), "-D", str(d / "pg" / "data"), "-m", "fast", "stop"])


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("create")
    c.add_argument("--home", required=True); c.add_argument("--slug", required=True)
    c.add_argument("--name", required=True); c.add_argument("--port", type=int, required=True)
    c.add_argument("--person", action="append", help="email:viewer or email:firm_admin")
    s = sub.add_parser("start")
    s.add_argument("--home", required=True); s.add_argument("--slug", required=True)
    s.add_argument("--web-port", type=int, required=True); s.add_argument("--host", default="127.0.0.1")
    t = sub.add_parser("stop")
    t.add_argument("--home", required=True); t.add_argument("--slug", required=True)
    a = ap.parse_args()
    {"create": create, "start": start, "stop": stop}[a.cmd](a)


if __name__ == "__main__":
    main()
