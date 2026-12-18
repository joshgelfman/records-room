"""Conflict deny list. Built only from public records; every entry proves where it came from
(source link, retrieval date, sha256 of the retrieved file). A hit anywhere in a matter blocks publishing."""
import re
from dataclasses import dataclass

REQUIRED = ("source_url", "retrieved_at", "sha256")
_SUFFIXES = [(r"\bLIMITED LIABILITY COMPANY\b", "LLC"), (r"\bL L C\b", "LLC"), (r"\bINCORPORATED\b", "INC"),
             (r"\bCORPORATION\b", "CORP"), (r"\bLIMITED PARTNERSHIP\b", "LP"), (r"\bCOMPANY\b", "CO")]


def norm_parcel(v: str) -> str:
    return re.sub(r"\D", "", v or "")


def norm_owner(v: str) -> str:
    s = (v or "").upper().replace(".", "")
    s = re.sub(r"[^A-Z0-9&]+", " ", s)
    for pat, rep in _SUFFIXES:
        s = re.sub(pat, rep, s)
    return re.sub(r"\s+", " ", s).strip()


class DenyList:
    def __init__(self, entries):
        self.entries = []
        for e in entries:
            missing = [k for k in REQUIRED if not e.get(k)]
            if missing:
                raise ValueError(f"deny-list entry without public provenance: missing {missing}")
            if not re.fullmatch(r"[0-9a-f]{64}", e["sha256"]):
                raise ValueError("deny-list entry sha256 must be 64 hex characters")
            if not (e.get("parcel") or e.get("owner")):
                raise ValueError("deny-list entry needs a parcel or an owner")
            self.entries.append(e)
        self._parcels = {norm_parcel(e["parcel"]) for e in self.entries if e.get("parcel")}
        self._owners = {norm_owner(e["owner"]) for e in self.entries if e.get("owner")}

    def hits_parcel(self, v: str) -> bool:
        return norm_parcel(v) in self._parcels

    def hits_owner(self, v: str) -> bool:
        return norm_owner(v) in self._owners


@dataclass
class Check:
    result: str            # 'clear' or 'hit'
    hits: list


def check_matter(dl: DenyList, matter: dict) -> Check:
    hits = [("parcel", p) for p in matter.get("parcel_ids", []) if dl.hits_parcel(p)]
    hits += [("owner", o) for o in matter.get("owners", []) if dl.hits_owner(o)]
    for rec in matter.get("records", []):
        hits += [("party", p) for p in rec.get("parties", []) if dl.hits_owner(p)]
    return Check("hit" if hits else "clear", hits)
