# Changelog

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
