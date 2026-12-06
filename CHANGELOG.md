# Changelog

## 1.4.0

- Backups are taken with the SQLite backup API while holding the write lock (`BEGIN IMMEDIATE`), instead of a raw file copy before locking.
- Removed the copy-back of the backup over the live database after a failed update. SQLite rollback already leaves the file unchanged, and the copy could corrupt a file that another program had open.
- Datasets with an `analysis.tdf-journal` or `-wal` file are skipped as "in use".
- `PRAGMA quick_check` runs before patching.
- Fixed "Read error" for every dataset on UNC network paths (read-only check used a `file://host/...` URI that SQLite rejects).
- All calibration rows referenced by `Frames.TimsCalibration` are checked and patched, not only `Id = 1`.
- Added Revert fix (GUI) and `revert` (CLI).
- Backup cleanup can keep the oldest backup per dataset and shows the total size.
- Folder discovery runs on the worker thread and reports unreadable folders.
- The worker always reports completion, so an unexpected exception no longer leaves the GUI disabled.
- Closing the window during a job asks for confirmation and waits for the current dataset.
- Dropped paths no longer lose a trailing `}` from folder names.
- Core logic moved to `imcalfixer_core.py` with a command-line interface. Added a pytest suite, a CI workflow, a `.gitignore`, pinned build dependencies, and a tag/version consistency check in the release workflow.

## 1.3.0

- Moved batch inspection, backup, SQLite update, and verification to a worker thread.
- Added thread-safe GUI updates through `queue.Queue` and Tkinter `after()` polling.
- Added automatic pre-checking before fix operations.
- Datasets already at ModelType 2 are skipped without backup or database write.
- Added safe cancellation between datasets.
- Added clearer completion counters and per-dataset status.
- Updated GitHub Actions dependencies to current Node 24-compatible major versions.

## 1.2.0

- Added controlled backup deletion, Windows packaging, installer configuration, release automation, and GitHub Pages files.
