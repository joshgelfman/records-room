"""Repo rules that hold from day one."""
import pathlib, re

ROOT = pathlib.Path(__file__).resolve().parents[1]
SKIP = {".git", "__pycache__", ".venv", ".pytest_cache"}   # .venv: installed packages, gitignored, not ours
FILES = [p for p in ROOT.rglob("*") if p.is_file() and not SKIP & set(p.relative_to(ROOT).parts)]


def test_no_employer_name_anywhere():
    """Josh, 2026-12-13: the employer's name never appears in the product, its code or its schema."""
    banned = re.compile(r"k\s*i\s*m\s*c\s*o", re.I)
    assert [str(p) for p in FILES if banned.search(p.read_text(errors="ignore"))] == []


def test_no_key_files_or_secrets():
    assert not [p for p in FILES if p.suffix in (".pem", ".p12", ".key") or p.name in (".env", "key.json")]
    pat = re.compile(r"(-----BEGIN [A-Z ]*PRIVATE KEY-----|\"private_key\"\s*:|AKIA[0-9A-Z]{16}|postgres(ql)?://[^:\s]+:[^@\s]{8,}@[^/\s]*neon)")
    assert [str(p) for p in FILES if pat.search(p.read_text(errors="ignore"))] == []
