#!/usr/bin/env python3
"""GUI-free core of IMCalFixer.

Inspects, patches and reverts the TIMS calibration model type in Bruker
``analysis.tdf`` SQLite databases (ModelType 4 -> 2) so that readers without
support for model 4 can process the data. Usable as a library, from the GUI in
``IMCalFixer.py``, or from the command line::

    python imcalfixer_core.py check  PATH [PATH ...]
    python imcalfixer_core.py fix    PATH [PATH ...]
    python imcalfixer_core.py revert PATH [PATH ...]

PATH may be a ``.d`` folder, an ``analysis.tdf`` file, or a parent folder that
is searched recursively for ``.d`` folders.
"""
from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import os
import sqlite3
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable

APP_NAME = "IMCalFixer"
APP_VERSION = "1.4.0"
DB_NAME = "analysis.tdf"
BACKUP_PREFIX = "analysis.tdf.backup_"
TMP_BACKUP_NAME = ".imcalfixer_backup_in_progress"
TARGET_ID = 1
OLD_MODEL_TYPE = 4
NEW_MODEL_TYPE = 2
# Files SQLite keeps next to an open or interrupted database. Their presence means
# another program has the file open, or a write was interrupted and must be
# recovered by that program first. Copying or patching in that state is unsafe.
SIDECAR_SUFFIXES = ("-journal", "-wal")

# Result codes
NEEDED = "needed"      # at least one referenced calibration row is ModelType 4
FIXED = "fixed"        # every referenced calibration row is already ModelType 2
OTHER = "other"        # a referenced row has a ModelType other than 2 or 4
MISSING = "missing"    # analysis.tdf not found
INVALID = "invalid"    # schema not as expected
BUSY = "busy"          # journal/WAL sidecar present
ERROR = "error"        # I/O or SQLite error
UPDATED = "updated"    # patch applied
REVERTED = "reverted"  # patch reverted
NOTHING = "nothing"    # revert found nothing to do


@dataclass
class Inspection:
    code: str
    status: str
    detail: str = ""
    ids_to_fix: tuple[int, ...] = field(default_factory=tuple)


@dataclass
class Result:
    code: str
    detail: str


def _q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def sidecars(db: Path) -> list[Path]:
    return [p for p in (db.with_name(db.name + s) for s in SIDECAR_SUFFIXES) if p.exists()]


def _connect(db: Path, timeout: float) -> sqlite3.Connection:
    # A plain filename (not a file: URI) so that UNC paths (\\server\share\...) work.
    # isolation_level=None: transactions are controlled explicitly.
    return sqlite3.connect(str(db), timeout=timeout, isolation_level=None)


def _schema(con: sqlite3.Connection) -> tuple[str, str, str, str | None] | str:
    """Return (table, id_col, model_col, frames_ref_sql) or an error string."""
    tables = {r[0].lower(): r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    table = tables.get("timscalibration")
    if not table:
        return "TimsCalibration missing"
    cols = {r[1].lower(): r[1] for r in con.execute(f"PRAGMA table_info({_q(table)})")}
    if "id" not in cols or "modeltype" not in cols:
        return "Required columns missing"
    frames_sql = None
    frames = tables.get("frames")
    if frames:
        fcols = {r[1].lower(): r[1] for r in con.execute(f"PRAGMA table_info({_q(frames)})")}
        if "timscalibration" in fcols:
            frames_sql = f"SELECT DISTINCT {_q(fcols['timscalibration'])} FROM {_q(frames)}"
    return table, cols["id"], cols["modeltype"], frames_sql


def _referenced_rows(con: sqlite3.Connection) -> tuple[str, str, str, dict[int, object]] | str:
    """Calibration rows that frames use, as {Id: ModelType}.

    Falls back to Id=1 when the Frames table does not reference calibrations.
    """
    sch = _schema(con)
    if isinstance(sch, str):
        return sch
    table, ic, mc, frames_sql = sch
    rows = dict(con.execute(f"SELECT {_q(ic)}, {_q(mc)} FROM {_q(table)}").fetchall())
    ref: set = set()
    if frames_sql:
        ref = {r[0] for r in con.execute(frames_sql) if r[0] is not None}
    if not ref:
        ref = {TARGET_ID}
    missing = sorted(i for i in ref if i not in rows)
    if missing:
        return f"Frames reference missing calibration Id(s): {', '.join(map(str, missing))}"
    return table, ic, mc, {i: rows[i] for i in sorted(ref)}


def _describe(rows: dict[int, object]) -> str:
    return "; ".join(f"Id={i}: ModelType={v}" for i, v in rows.items())


def inspect(db: Path) -> Inspection:
    """Read-only check of one analysis.tdf."""
    db = Path(db)
    if not db.is_file():
        return Inspection(MISSING, "analysis.tdf missing")
    sc = sidecars(db)
    if sc:
        return Inspection(BUSY, "In use or interrupted write; skipped",
                          "Found " + ", ".join(p.name for p in sc) + ". Close Bruker software and retry.")
    try:
        with contextlib.closing(_connect(db, timeout=10)) as con:
            con.execute("PRAGMA query_only=ON")
            ref = _referenced_rows(con)
            if isinstance(ref, str):
                return Inspection(INVALID, ref)
            _, _, _, rows = ref
            detail = _describe(rows)
            values = set(rows.values())
            if values == {NEW_MODEL_TYPE}:
                return Inspection(FIXED, "Already fixed; skipped", detail)
            if not values <= {OLD_MODEL_TYPE, NEW_MODEL_TYPE}:
                return Inspection(OTHER, "Unexpected ModelType; skipped", detail)
            ids = tuple(i for i, v in rows.items() if v == OLD_MODEL_TYPE)
            return Inspection(NEEDED, "Fix required", detail, ids)
    except (sqlite3.Error, OSError) as e:
        return Inspection(ERROR, "Read error", str(e))


def _new_backup_path(db: Path) -> Path:
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    return db.with_name(BACKUP_PREFIX + stamp)


def list_backups(folder: Path) -> list[Path]:
    """Backups in a .d folder, oldest first (timestamps sort lexically)."""
    return sorted((p for p in Path(folder).glob(BACKUP_PREFIX + "*") if p.is_file()), key=lambda p: p.name)


def apply_fix(db: Path) -> Result:
    """Back up and patch every referenced calibration row with ModelType 4 to 2.

    The database is locked (BEGIN IMMEDIATE) before the backup is taken, so no
    other process can write between backup and update. On any failure the
    transaction is rolled back; SQLite guarantees the file is then unchanged, so
    the backup is never copied over the live file.
    """
    db = Path(db)
    sc = sidecars(db)
    if sc:
        return Result(BUSY, "Found " + ", ".join(p.name for p in sc) + "; not modified")
    backup = _new_backup_path(db)
    tmp = db.with_name(TMP_BACKUP_NAME)
    try:
        con = _connect(db, timeout=30)
    except sqlite3.Error as e:
        return Result(ERROR, f"Open failed: {e}")
    with contextlib.closing(con):
        try:
            con.execute("BEGIN IMMEDIATE")
            ref = _referenced_rows(con)
            if isinstance(ref, str):
                raise RuntimeError(ref)
            table, ic, mc, rows = ref
            ids = [i for i, v in rows.items() if v == OLD_MODEL_TYPE]
            if not ids:
                raise RuntimeError("No ModelType 4 rows to fix (file changed since check)")
            check = con.execute("PRAGMA quick_check").fetchone()[0]
            if check != "ok":
                raise RuntimeError(f"Integrity check failed before update: {check}")
            # Consistent backup through the SQLite backup API from a second (reader)
            # connection while this connection holds the write lock.
            if tmp.exists():
                tmp.unlink()
            with contextlib.closing(_connect(db, timeout=30)) as src, \
                    contextlib.closing(sqlite3.connect(str(tmp))) as dst:
                src.backup(dst)
            os.replace(tmp, backup)
            marks = ",".join("?" * len(ids))
            cur = con.execute(
                f"UPDATE {_q(table)} SET {_q(mc)}=? WHERE {_q(ic)} IN ({marks}) AND {_q(mc)}=?",
                (NEW_MODEL_TYPE, *ids, OLD_MODEL_TYPE))
            if cur.rowcount != len(ids):
                raise RuntimeError(f"Expected {len(ids)} changed row(s); changed {cur.rowcount}")
            after = dict(con.execute(
                f"SELECT {_q(ic)}, {_q(mc)} FROM {_q(table)} WHERE {_q(ic)} IN ({marks})", ids).fetchall())
            if any(after.get(i) != NEW_MODEL_TYPE for i in ids):
                raise RuntimeError("Post-update verification failed")
            con.execute("COMMIT")
        except (sqlite3.Error, RuntimeError, OSError) as e:
            with contextlib.suppress(sqlite3.Error):
                if con.in_transaction:
                    con.execute("ROLLBACK")
            with contextlib.suppress(OSError):
                tmp.unlink(missing_ok=True)
            return Result(ERROR, f"Not modified: {e}")
    ids_txt = ", ".join(map(str, ids))
    return Result(UPDATED, f"Fixed calibration Id(s) {ids_txt}; backup: {backup.name}")


def revert(db: Path) -> Result:
    """Undo the patch using the oldest backup as reference.

    Only ModelType values that are 2 now and were 4 in the backup are set back
    to 4, inside one locked transaction. The backup file is never copied over the
    live database.
    """
    db = Path(db)
    backups = list_backups(db.parent)
    if not backups:
        return Result(NOTHING, "No IMCalFixer backup found")
    if sidecars(db):
        return Result(BUSY, "Journal/WAL file present; not modified")
    ref_backup = backups[0]
    try:
        with contextlib.closing(_connect(ref_backup, timeout=10)) as b:
            b.execute("PRAGMA query_only=ON")
            sch = _schema(b)
            if isinstance(sch, str):
                return Result(ERROR, f"Backup unusable: {sch}")
            table, ic, mc, _ = sch
            original = dict(b.execute(f"SELECT {_q(ic)}, {_q(mc)} FROM {_q(table)}").fetchall())
    except (sqlite3.Error, OSError) as e:
        return Result(ERROR, f"Backup unreadable: {e}")
    try:
        con = _connect(db, timeout=30)
    except sqlite3.Error as e:
        return Result(ERROR, f"Open failed: {e}")
    with contextlib.closing(con):
        try:
            con.execute("BEGIN IMMEDIATE")
            sch = _schema(con)
            if isinstance(sch, str):
                raise RuntimeError(sch)
            table, ic, mc, _ = sch
            current = dict(con.execute(f"SELECT {_q(ic)}, {_q(mc)} FROM {_q(table)}").fetchall())
            ids = [i for i, v in current.items() if v == NEW_MODEL_TYPE and original.get(i) == OLD_MODEL_TYPE]
            if not ids:
                con.execute("ROLLBACK")
                return Result(NOTHING, f"Nothing to revert (compared with {ref_backup.name})")
            marks = ",".join("?" * len(ids))
            cur = con.execute(
                f"UPDATE {_q(table)} SET {_q(mc)}=? WHERE {_q(ic)} IN ({marks}) AND {_q(mc)}=?",
                (OLD_MODEL_TYPE, *ids, NEW_MODEL_TYPE))
            if cur.rowcount != len(ids):
                raise RuntimeError(f"Expected {len(ids)} changed row(s); changed {cur.rowcount}")
            con.execute("COMMIT")
        except (sqlite3.Error, RuntimeError, OSError) as e:
            with contextlib.suppress(sqlite3.Error):
                if con.in_transaction:
                    con.execute("ROLLBACK")
            return Result(ERROR, f"Not modified: {e}")
    return Result(REVERTED, f"Reverted calibration Id(s) {', '.join(map(str, ids))} to ModelType {OLD_MODEL_TYPE}")


def discover(p: Path, on_error: Callable[[OSError], None] | None = None) -> list[Path]:
    """Find .d folders for a dropped/selected path."""
    p = Path(p)
    if p.is_file() and p.name.lower() == DB_NAME:
        return [p.parent] if p.parent.suffix.lower() == ".d" else []
    if p.is_dir() and p.suffix.lower() == ".d":
        return [p]
    if not p.is_dir():
        return []
    out = []
    for cur, dirs, _ in os.walk(p, onerror=on_error):
        out += [Path(cur) / n for n in dirs if n.lower().endswith(".d")]
        dirs[:] = [n for n in dirs if not n.lower().endswith(".d")]
    return out


def discover_all(paths: Iterable[Path], on_error: Callable[[OSError], None] | None = None) -> list[Path]:
    found: dict[str, Path] = {}
    for p in paths:
        try:
            for d in discover(p, on_error):
                found.setdefault(str(d).lower(), d)
        except OSError as e:
            if on_error:
                on_error(e)
    return sorted(found.values(), key=lambda v: str(v).lower())


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="imcalfixer", description=__doc__.split("\n\n")[0])
    ap.add_argument("--version", action="version", version=f"{APP_NAME} {APP_VERSION}")
    ap.add_argument("action", choices=("check", "fix", "revert"))
    ap.add_argument("paths", nargs="+", type=Path)
    a = ap.parse_args(argv)
    folders = discover_all(a.paths, lambda e: print(f"SCAN ERROR | {e}", file=sys.stderr))
    if not folders:
        print("No .d folders found.", file=sys.stderr)
        return 2
    failures = 0
    for d in folders:
        db = d / DB_NAME
        if a.action == "revert":
            r = revert(db)
            print(f"{r.code.upper()} | {d} | {r.detail}")
            failures += r.code in (ERROR, BUSY)
            continue
        ins = inspect(db)
        print(f"CHECK | {d} | {ins.status}" + (f" | {ins.detail}" if ins.detail else ""))
        if ins.code in (ERROR, BUSY):
            failures += 1
        if a.action == "fix" and ins.code == NEEDED:
            r = apply_fix(db)
            print(f"{r.code.upper()} | {d} | {r.detail}")
            failures += r.code != UPDATED
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
