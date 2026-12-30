"""A full disk, said in plain words: the database's own error is SQL (spec §10.3)."""

import errno

FULL = "This computer's disk is full, so Enzo could not save this. Free some space, then try again."
#: Postgres "disk_full".
_SQLSTATE = "53100"


def is_full(exc: BaseException | None) -> bool:
    """Whether ``exc``, or what caused it, is the disk running out of space."""
    while exc is not None:
        if isinstance(exc, OSError) and exc.errno in (errno.ENOSPC, errno.EDQUOT):
            return True
        # SQLAlchemy keeps the driver's error, with Postgres' code, in ``orig``.
        if getattr(getattr(exc, "orig", exc), "sqlstate", None) == _SQLSTATE:
            return True
        exc = exc.__cause__
    return False
