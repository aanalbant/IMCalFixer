"""Tests for imcalfixer_core on synthetic analysis.tdf files."""
import sqlite3
import sys
from pathlib import Path, PureWindowsPath


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import imcalfixer_core as core  # noqa: E402


def make_tdf(folder: Path, calib=((1, 4),), frame_refs=(1,), frames=True, table=True) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    db = folder / core.DB_NAME
    con = sqlite3.connect(db)
    if table:
        con.execute("CREATE TABLE TimsCalibration (Id INTEGER PRIMARY KEY, ModelType INTEGER, C0 REAL, C1 REAL)")
        con.executemany("INSERT INTO TimsCalibration VALUES (?,?,0.5,1.5)", calib)
    if frames:
        con.execute("CREATE TABLE Frames (Id INTEGER PRIMARY KEY, TimsCalibration INTEGER)")
        con.executemany("INSERT INTO Frames VALUES (?,?)", list(enumerate(frame_refs, 1)))
    con.commit()
    con.close()
    return db


def model_types(db):
    with sqlite3.connect(db) as con:
        return dict(con.execute("SELECT Id, ModelType FROM TimsCalibration"))


def test_needed_then_fixed(tmp_path):
    db = make_tdf(tmp_path / "a.d")
    ins = core.inspect(db)
    assert ins.code == core.NEEDED and ins.ids_to_fix == (1,)
    res = core.apply_fix(db)
    assert res.code == core.UPDATED, res.detail
    assert model_types(db) == {1: 2}
    assert core.inspect(db).code == core.FIXED
    backups = core.list_backups(db.parent)
    assert len(backups) == 1 and model_types(backups[0]) == {1: 4}
    assert not (db.parent / core.TMP_BACKUP_NAME).exists()


def test_coefficients_untouched(tmp_path):
    db = make_tdf(tmp_path / "a.d")
    core.apply_fix(db)
    with sqlite3.connect(db) as con:
        assert con.execute("SELECT C0, C1 FROM TimsCalibration").fetchone() == (0.5, 1.5)


def test_all_referenced_rows_patched(tmp_path):
    db = make_tdf(tmp_path / "a.d", calib=((1, 4), (2, 4), (3, 4)), frame_refs=(1, 1, 2))
    ins = core.inspect(db)
    assert ins.ids_to_fix == (1, 2)
    assert core.apply_fix(db).code == core.UPDATED
    assert model_types(db) == {1: 2, 2: 2, 3: 4}  # unreferenced row 3 untouched


def test_mixed_state_is_completed(tmp_path):
    db = make_tdf(tmp_path / "a.d", calib=((1, 2), (2, 4)), frame_refs=(1, 2))
    assert core.inspect(db).ids_to_fix == (2,)
    assert core.apply_fix(db).code == core.UPDATED
    assert model_types(db) == {1: 2, 2: 2}


def test_no_frames_table_falls_back_to_id1(tmp_path):
    db = make_tdf(tmp_path / "a.d", calib=((1, 4), (2, 4)), frames=False)
    assert core.inspect(db).ids_to_fix == (1,)


def test_unexpected_model_type_skipped(tmp_path):
    db = make_tdf(tmp_path / "a.d", calib=((1, 7),))
    assert core.inspect(db).code == core.OTHER


def test_missing_and_invalid(tmp_path):
    assert core.inspect(tmp_path / "x.d" / core.DB_NAME).code == core.MISSING
    db = make_tdf(tmp_path / "b.d", table=False, frames=False)
    assert core.inspect(db).code == core.INVALID
    db = make_tdf(tmp_path / "c.d", calib=((1, 4),), frame_refs=(9,))
    assert core.inspect(db).code == core.INVALID


def test_sidecar_blocks(tmp_path):
    db = make_tdf(tmp_path / "a.d")
    (db.parent / (db.name + "-journal")).write_bytes(b"")
    assert core.inspect(db).code == core.BUSY
    assert core.apply_fix(db).code == core.BUSY
    assert model_types(db) == {1: 4}
    assert core.list_backups(db.parent) == []


def test_locked_database_left_untouched(tmp_path, monkeypatch):
    db = make_tdf(tmp_path / "a.d")
    other = sqlite3.connect(db, isolation_level=None)
    other.execute("BEGIN IMMEDIATE")  # write lock held, no journal written yet
    real_connect = core._connect
    monkeypatch.setattr(core, "_connect", lambda p, timeout: real_connect(p, 0.2))
    res = core.apply_fix(db)
    assert res.code == core.ERROR and "Not modified" in res.detail
    other.execute("UPDATE TimsCalibration SET C0=99")
    other.execute("COMMIT")
    other.close()
    # The other writer's commit survives; nothing was copied over the file.
    with sqlite3.connect(db) as con:
        assert con.execute("SELECT ModelType, C0 FROM TimsCalibration").fetchone() == (4, 99.0)
    assert core.list_backups(db.parent) == []


def test_open_writer_with_journal_is_busy(tmp_path):
    db = make_tdf(tmp_path / "a.d")
    other = sqlite3.connect(db, isolation_level=None)
    other.execute("BEGIN IMMEDIATE")
    other.execute("UPDATE TimsCalibration SET C0=99")
    assert core.apply_fix(db).code == core.BUSY
    other.execute("ROLLBACK")
    other.close()
    assert model_types(db) == {1: 4}


def test_revert(tmp_path):
    db = make_tdf(tmp_path / "a.d", calib=((1, 4), (2, 2)), frame_refs=(1, 2))
    assert core.revert(db).code == core.NOTHING  # no backup yet
    assert core.apply_fix(db).code == core.UPDATED
    assert model_types(db) == {1: 2, 2: 2}
    res = core.revert(db)
    assert res.code == core.REVERTED, res.detail
    assert model_types(db) == {1: 4, 2: 2}  # row 2 was already 2 originally
    assert core.revert(db).code == core.NOTHING


def test_discover(tmp_path):
    make_tdf(tmp_path / "p" / "run1.d")
    make_tdf(tmp_path / "p" / "sub" / "RUN2.D")
    (tmp_path / "p" / "run1.d" / "nested.d").mkdir()
    found = core.discover_all([tmp_path / "p"])
    assert [p.name for p in found] == ["run1.d", "RUN2.D"]
    assert core.discover(tmp_path / "p" / "run1.d" / core.DB_NAME) == [tmp_path / "p" / "run1.d"]


def test_unc_path_not_turned_into_uri_authority():
    # Regression for v1.3.0: file: URIs built from UNC paths have a host authority that SQLite rejects.
    import inspect as pyinspect
    src = pyinspect.getsource(core._connect)
    assert "as_uri" not in src and "uri=True" not in src
    assert str(PureWindowsPath(r"\\nas\share\run.d\analysis.tdf")).startswith("\\\\")


def test_cli(tmp_path, capsys):
    make_tdf(tmp_path / "a.d")
    assert core.main(["check", str(tmp_path)]) == 0
    assert core.main(["fix", str(tmp_path)]) == 0
    assert "UPDATED" in capsys.readouterr().out
    assert model_types(tmp_path / "a.d" / core.DB_NAME) == {1: 2}
    assert core.main(["revert", str(tmp_path)]) == 0
    assert model_types(tmp_path / "a.d" / core.DB_NAME) == {1: 4}
