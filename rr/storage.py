"""Object storage for one firm. Objects are immutable once written: each write makes a new generation,
and every read names the generation it expects (the same contract as a versioned GCS bucket).

LocalStore is for local and prototype stacks. The cloud stack swaps in the firm's private GCS bucket
behind the same three methods."""
import hashlib
import pathlib
import re
import time

_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,250}$")


class NotFound(Exception):
    pass


class LocalStore:
    def __init__(self, root):
        self.root = pathlib.Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _dir(self, name: str) -> pathlib.Path:
        if not _NAME.match(name) or ".." in name.split("/"):
            raise NotFound(name)
        d = (self.root / name).resolve()
        if self.root not in d.parents:
            raise NotFound(name)
        return d

    def put(self, name: str, data: bytes, if_md5: str | None = None) -> int:
        """Write a new generation. if_md5 is the precondition: refuse bytes that aren't the expected file."""
        if if_md5 is not None and hashlib.md5(data).hexdigest() != if_md5:
            raise ValueError(f"md5 precondition failed for {name}")
        d = self._dir(name)
        d.mkdir(parents=True, exist_ok=True)
        gen = time.time_ns()
        tmp = d / f".{gen}.tmp"
        tmp.write_bytes(data)
        tmp.rename(d / str(gen))
        return gen

    def get(self, name: str, generation: int) -> bytes:
        p = self._dir(name) / str(int(generation))
        if not p.is_file():
            raise NotFound(f"{name}#{generation}")
        return p.read_bytes()

    def exists(self, name: str, generation: int) -> bool:
        try:
            return (self._dir(name) / str(int(generation))).is_file()
        except NotFound:
            return False
