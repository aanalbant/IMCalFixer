# IMCalFixer

IMCalFixer is a Windows GUI utility (with a cross-platform command line) for one narrowly defined change in Bruker `analysis.tdf` SQLite databases inside `.d` folders:

- Table: `TimsCalibration`
- Rows: every calibration row referenced by `Frames.TimsCalibration` (falls back to `Id = 1` when the Frames table has no such reference)
- Required original value: `ModelType = 4`
- New value: `ModelType = 2`
- Calibration coefficients are not changed.

It is a stopgap that lets downstream tools without support for TIMS calibration model 4 process the data (see [FragPipe #2932](https://github.com/Nesvilab/FragPipe/issues/2932)) until they support it natively. Use **Revert fix** to restore the original model type afterwards.

## Version 1.4.0

- Takes the backup through the SQLite backup API while holding the database write lock, so no other program can write between backup and update.
- A failed update is rolled back by SQLite and leaves the file unchanged. The backup is no longer copied over the live database, which could corrupt a file that another program had open.
- Skips datasets with an `analysis.tdf-journal` or `-wal` file present (file open elsewhere, or an interrupted write).
- Runs `PRAGMA quick_check` before patching.
- Works on network (UNC) paths such as `\\server\share\run.d`.
- Patches all calibration rows the frames use, not only `Id = 1`.
- New **Revert fix** action: sets rows back to `ModelType = 4` where the oldest backup had 4.
- Backup cleanup can keep the oldest (original) backup per dataset.
- Folder scanning runs in the background. An unexpected error no longer leaves the window locked. Closing the window during a batch now asks first and finishes the current dataset.
- New command line: `python imcalfixer_core.py check|fix|revert PATH...`.
- Automated tests run in CI and before every release build.

## Instructions

Close timsControl, DataAnalysis, MetaboScape, ProteoScape and other software using the data. Test on copied `.d` folders first, and prefer local copies over network shares, since SQLite locking on network file systems is unreliable. A timestamped backup is created immediately before each change. Backup deletion is permanent and only targets files beginning with `analysis.tdf.backup_`.

## Source requirements

- Python 3.12 recommended
- `tkinterdnd2` for drag and drop (GUI only)

```text
python -m pip install -r requirements.txt
python IMCalFixer.py                         # GUI
python imcalfixer_core.py check D:\data      # command line: check | fix | revert
```

Packaged releases include Python and the drag-and-drop dependency, so end users do not need Python installed.

## Development

```text
python -m pip install -r requirements-build.txt
python -m pytest -q tests
```

## Build and release

The GitHub Actions workflow runs the tests, checks that the tag matches the version in `imcalfixer_core.py`, `installer/IMCalFixer.iss` and `docs/index.html`, then builds a standalone `IMCalFixer.exe` and an Inno Setup installer. Push a version tag such as `v1.4.0` to create a GitHub Release with both files attached.

## Disclaimer

AI tools were used in the development of IMCalFixer. The code has been audited manually and tested with real data for bugs and issues. As with any tool that modifies raw data, keep backups and verify results on copies of your data first.
