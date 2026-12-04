# IMCalFixer

IMCalFixer is a Windows GUI utility for a narrowly defined correction in Bruker `analysis.tdf` SQLite databases inside `.d` folders:

- Table: `TimsCalibration`
- Row: `Id = 1`
- Required original value: `ModelType = 4`
- New value: `ModelType = 2`

## Version 1.3.0

- Runs database work on a background worker thread so the GUI remains responsive during large batches.
- Pre-checks each selected dataset before any write operation.
- Skips datasets already at `ModelType = 2` without creating another backup or opening a write transaction.
- Processes only datasets confirmed as `Id = 1 AND ModelType = 4`.
- Adds safe cancellation between datasets.
- Reports fixed, already fixed/skipped, invalid/skipped, and error counts separately.
- Retains drag and drop, checkbox selection, Dry Check, timestamped backups, verification, and controlled backup cleanup.

## Safety

Close timsControl, DataAnalysis, MetaboScape, ProteoScape, and other software using the data. Test on copied `.d` folders first. A timestamped backup is created immediately before each required change. Backup deletion is permanent and only targets files beginning with `analysis.tdf.backup_`.

## Source requirements

- Windows
- Python 3.12 recommended
- `tkinterdnd2` for drag and drop

```text
python -m pip install -r requirements.txt
python IMCalFixer.py
```

Packaged releases include Python and the drag-and-drop dependency, so end users do not need Python installed.

## Build and release

The included GitHub Actions workflow builds a standalone `IMCalFixer.exe` and an Inno Setup installer. Push a version tag such as `v1.3.0` to create a GitHub Release with both files attached.
