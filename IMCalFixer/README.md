# IMCalFixer

IMCalFixer is a small Windows Python utility for applying a specific correction to the `analysis.tdf` SQLite database inside Bruker `.d` analysis folders.

The tool provides a graphical interface for selecting datasets, creates a backup of each `analysis.tdf`, and changes one specific calibration value:

- Table: `TimsCalibration`
- Row: `Id = 1`
- Column: `ModelType`
- Required original value: `4`
- New value: `2`

It does **not** perform a general replacement of every `ModelType = 4` value in the database.

## Important

This utility directly modifies `analysis.tdf`. Use it only when the above calibration change is specifically required.

Before using IMCalFixer:

1. Keep an independent copy of important raw data.
2. Close timsControl, DataAnalysis, MetaboScape, ProteoScape, and other software that may have the `.d` folder open.
3. Test the utility on copied data before applying it to original datasets.

IMCalFixer is an independent utility and is provided without warranty. It is not a substitute for an official software update or support procedure.

## Requirements

- Windows
- Python 3
- Tkinter and SQLite support in the Python installation

No third-party Python packages are required. The script uses Python standard-library modules including `tkinter`, `sqlite3`, `shutil`, and `pathlib`.

## Installation

1. Install Python 3 from [python.org](https://www.python.org/downloads/) if required.
2. Download `IMCalFixer.py` from this repository.
3. No `pip install` step is required.

## Usage

Run the script by double-clicking `IMCalFixer.py` if `.py` files are associated with Python, or from Command Prompt:

```text
python IMCalFixer.py
```

### Selecting data

The interface provides two ways to add datasets:

**Scan parent folder**

Select a directory containing multiple `.d` folders. IMCalFixer searches beneath the selected directory for `.d` folders and adds them to the list. It does not descend into the internal contents of an identified `.d` folder.

**Add one .d folder**

Adds an individual `.d` directory manually.

Selected datasets are displayed before processing. Entries can be removed or the list can be cleared before making any changes.

### Applying the fix

Click **Create backups and change ModelType 4 to 2**.

For each selected `.d` directory, IMCalFixer:

1. Checks that `analysis.tdf` exists.
2. Opens the database read-only first and verifies the required table, columns, row, and current value.
3. Requires exactly one matching record where `TimsCalibration.Id = 1` and `ModelType = 4`.
4. Creates a timestamped backup inside the original `.d` directory.
5. Changes only that record from `ModelType = 4` to `ModelType = 2`.
6. Verifies the change before committing it.
7. Reports the result in the application log.

Conceptually, the database modification is equivalent to:

```sql
UPDATE TimsCalibration
SET ModelType = 2
WHERE Id = 1 AND ModelType = 4;
```

## Backups

A backup is created before the database is modified. It remains in the same `.d` directory and has a timestamped name similar to:

```text
analysis.tdf.backup_20261204_150600_123456
```

If the update operation fails after a backup has been created, IMCalFixer attempts to restore the original `analysis.tdf` automatically.

Do not delete the backup until the modified dataset has been checked successfully.

## Safety behaviour

IMCalFixer is deliberately conservative:

- Missing `analysis.tdf`: dataset is skipped.
- Missing `TimsCalibration` table: no modification is made.
- Missing `Id` or `ModelType` column: no modification is made.
- `Id = 1` does not currently have `ModelType = 4`: no modification is made.
- More or fewer than exactly one expected matching record: the update is not performed.
- Backup creation failure: the update is not performed.
- Database update or verification failure: the transaction is not accepted and restoration from the backup is attempted.

## Restoring a backup manually

If restoration is required:

1. Close all software using the `.d` dataset.
2. Preserve the current files until the issue has been assessed.
3. Rename or move the modified `analysis.tdf`.
4. Copy the appropriate `analysis.tdf.backup_...` file and rename the copy to `analysis.tdf`.

Do not overwrite files unless you are certain which backup belongs to the intended processing attempt.

## Scope

IMCalFixer intentionally performs one narrowly defined database change. If another calibration field or database record needs modification, review and modify the script rather than assuming this tool is appropriate.

## License

No license is included by default. Add an appropriate `LICENSE` file before public distribution if you intend others to reuse or modify the code.

## Version 1.1.0 interface

Version 1.1.0 adds:

- A visible version number in the title, header, and footer.
- A **Dry Check** button that inspects selected datasets without changing or backing up files.
- Checkbox-style dataset selection with **Select all** and **Deselect all** controls.
- Per-dataset status results such as `Fix required`, `Already fixed`, and `Not changed`.
- Drag and drop support for multiple `.d` folders, individual `analysis.tdf` files, and parent folders.
- A progress indicator and timestamped activity log.

### Drag and drop dependency

All core database and folder-selection functions use the Python standard library. Drag and drop additionally uses `tkinterdnd2`:

```text
python -m pip install tkinterdnd2
```

If `tkinterdnd2` is not installed, IMCalFixer still opens and all browse, scan, checkbox, Dry Check, backup, and fix functions remain available. The interface displays an installation message in place of the drag-and-drop target.

## Version 1.2.0

Version 1.2.0 adds a controlled **Delete backups...** action. It operates only on checked datasets, discovers only regular files beginning with `analysis.tdf.backup_`, previews the file and dataset counts in a confirmation dialog, and never targets the active `analysis.tdf`. Deletion is permanent.

## Windows executable and installer

Users do not need Python when downloading the packaged release. The GitHub Actions release workflow builds:

- `IMCalFixer.exe`, a standalone PyInstaller executable.
- `IMCalFixer-Setup-v1.2.0.exe`, an Inno Setup installer with an uninstaller and optional desktop shortcut.

To build locally on Windows, run `build_windows.bat`, then compile `installer/IMCalFixer.iss` with Inno Setup 6. The packaged application includes the optional drag-and-drop dependency.

## Publishing a release

1. Commit the repository files to the `main` branch.
2. Create and push a tag, for example `v1.2.0`.
3. The `Build Windows release` workflow builds the executable and installer and attaches them to a GitHub Release.
4. Test both artifacts on a Windows computer before sharing the release publicly.

## GitHub Pages

The static project site is in `docs/index.html`. In repository **Settings > Pages**, set **Source** to **GitHub Actions**. The included Pages workflow publishes the site after changes to `docs/` reach `main`.
