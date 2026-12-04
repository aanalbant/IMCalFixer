#!/usr/bin/env python3
"""IMCalFixer: safely update one TIMS calibration record in Bruker .d folders."""

from __future__ import annotations

import datetime as dt
import os
import re
import shutil
import sqlite3
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

APP_NAME = "IMCalFixer"
APP_VERSION = "1.2.0"
DB_NAME = "analysis.tdf"
BACKUP_PREFIX = "analysis.tdf.backup_"
TARGET_ID = 1
OLD_MODEL_TYPE = 4
NEW_MODEL_TYPE = 2

try:
    from tkinterdnd2 import DND_FILES, TkinterDnD
    DND_AVAILABLE = True
    BaseWindow = TkinterDnD.Tk
except ImportError:
    DND_AVAILABLE = False
    DND_FILES = None
    BaseWindow = tk.Tk


class IMCalFixer(BaseWindow):
    def __init__(self) -> None:
        super().__init__()
        self.title(f"{APP_NAME} v{APP_VERSION}")
        self.geometry("1040x700")
        self.minsize(820, 560)
        self.items: dict[str, dict[str, object]] = {}
        self._configure_style()
        self._build_ui()

    def _configure_style(self) -> None:
        style = ttk.Style(self)
        try:
            style.theme_use("vista")
        except tk.TclError:
            pass
        style.configure("Title.TLabel", font=("Segoe UI", 17, "bold"))
        style.configure("Subtitle.TLabel", foreground="#4b5563")
        style.configure("Primary.TButton", font=("Segoe UI", 10, "bold"), padding=(12, 7))
        style.configure("Treeview", rowheight=27, font=("Segoe UI", 9))
        style.configure("Treeview.Heading", font=("Segoe UI", 9, "bold"))

    def _build_ui(self) -> None:
        outer = ttk.Frame(self, padding=16)
        outer.pack(fill=tk.BOTH, expand=True)

        header = ttk.Frame(outer)
        header.pack(fill=tk.X)
        ttk.Label(header, text=APP_NAME, style="Title.TLabel").pack(side=tk.LEFT)
        ttk.Label(header, text=f"Version {APP_VERSION}", style="Subtitle.TLabel").pack(side=tk.LEFT, padx=(10, 0), pady=(7, 0))
        ttk.Label(
            outer,
            text="Safely changes TimsCalibration Id=1, ModelType 4 to 2. Every update is backed up and verified.",
            style="Subtitle.TLabel",
        ).pack(anchor=tk.W, pady=(2, 12))

        toolbar = ttk.Frame(outer)
        toolbar.pack(fill=tk.X, pady=(0, 8))
        ttk.Button(toolbar, text="Scan parent folder...", command=self.scan_parent).pack(side=tk.LEFT)
        ttk.Button(toolbar, text="Add .d folders...", command=self.add_folders).pack(side=tk.LEFT, padx=5)
        ttk.Button(toolbar, text="Remove", command=self.remove_highlighted).pack(side=tk.LEFT)
        ttk.Button(toolbar, text="Clear", command=self.clear_items).pack(side=tk.LEFT, padx=5)
        ttk.Separator(toolbar, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=8)
        ttk.Button(toolbar, text="Select all", command=lambda: self.set_all_checked(True)).pack(side=tk.LEFT)
        ttk.Button(toolbar, text="Deselect all", command=lambda: self.set_all_checked(False)).pack(side=tk.LEFT, padx=5)
        ttk.Separator(toolbar, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=8)
        self.delete_button = ttk.Button(toolbar, text="Delete backups...", command=self.delete_backups)
        self.delete_button.pack(side=tk.LEFT)

        drop_text = (
            "Drag and drop multiple .d folders, analysis.tdf files, or parent folders here"
            if DND_AVAILABLE
            else "Drag and drop is unavailable. Install tkinterdnd2:  pip install tkinterdnd2"
        )
        self.drop_zone = tk.Label(
            outer,
            text=drop_text,
            bg="#eef6ff" if DND_AVAILABLE else "#f3f4f6",
            fg="#174ea6" if DND_AVAILABLE else "#6b7280",
            relief=tk.GROOVE,
            bd=1,
            padx=12,
            pady=11,
            font=("Segoe UI", 10),
        )
        self.drop_zone.pack(fill=tk.X, pady=(0, 8))
        if DND_AVAILABLE:
            self.drop_zone.drop_target_register(DND_FILES)
            self.drop_zone.dnd_bind("<<Drop>>", self.on_drop)

        table_frame = ttk.Frame(outer)
        table_frame.pack(fill=tk.BOTH, expand=True)
        columns = ("selected", "dataset", "status", "path")
        self.tree = ttk.Treeview(table_frame, columns=columns, show="headings", selectmode="extended")
        self.tree.heading("selected", text="Use")
        self.tree.heading("dataset", text="Dataset")
        self.tree.heading("status", text="Status")
        self.tree.heading("path", text="Location")
        self.tree.column("selected", width=55, minwidth=55, anchor=tk.CENTER, stretch=False)
        self.tree.column("dataset", width=300, minwidth=180)
        self.tree.column("status", width=190, minwidth=140)
        self.tree.column("path", width=420, minwidth=200)
        ybar = ttk.Scrollbar(table_frame, orient=tk.VERTICAL, command=self.tree.yview)
        xbar = ttk.Scrollbar(table_frame, orient=tk.HORIZONTAL, command=self.tree.xview)
        self.tree.configure(yscrollcommand=ybar.set, xscrollcommand=xbar.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        ybar.grid(row=0, column=1, sticky="ns")
        xbar.grid(row=1, column=0, sticky="ew")
        table_frame.rowconfigure(0, weight=1)
        table_frame.columnconfigure(0, weight=1)
        self.tree.bind("<Button-1>", self.on_tree_click)
        self.tree.bind("<space>", lambda _e: self.toggle_highlighted())

        action = ttk.Frame(outer)
        action.pack(fill=tk.X, pady=(10, 7))
        self.dry_button = ttk.Button(action, text="Dry Check", command=self.run_dry_check, style="Primary.TButton")
        self.dry_button.pack(side=tk.LEFT)
        self.fix_button = ttk.Button(action, text="Back up and apply fix", command=self.run_update, style="Primary.TButton")
        self.fix_button.pack(side=tk.LEFT, padx=8)
        self.progress = ttk.Progressbar(action, mode="determinate", length=180)
        self.progress.pack(side=tk.RIGHT)
        self.status_var = tk.StringVar(value="Add one or more .d folders to begin.")
        ttk.Label(outer, textvariable=self.status_var).pack(anchor=tk.W)

        log_header = ttk.Frame(outer)
        log_header.pack(fill=tk.X, pady=(8, 2))
        ttk.Label(log_header, text="Activity log", font=("Segoe UI", 10, "bold")).pack(side=tk.LEFT)
        ttk.Button(log_header, text="Clear log", command=self.clear_log).pack(side=tk.RIGHT)
        self.log = tk.Text(outer, height=9, state=tk.DISABLED, font=("Consolas", 9), wrap=tk.WORD)
        self.log.pack(fill=tk.X)

        footer = ttk.Frame(outer)
        footer.pack(fill=tk.X, pady=(7, 0))
        ttk.Label(footer, text="Close Bruker software that may be using the selected data before applying the fix.", foreground="#8a3b12").pack(side=tk.LEFT)
        ttk.Label(footer, text=f"{APP_NAME} v{APP_VERSION}", foreground="#6b7280").pack(side=tk.RIGHT)

    def write_log(self, text: str) -> None:
        stamp = dt.datetime.now().strftime("%H:%M:%S")
        self.log.configure(state=tk.NORMAL)
        self.log.insert(tk.END, f"[{stamp}] {text}\n")
        self.log.see(tk.END)
        self.log.configure(state=tk.DISABLED)
        self.update_idletasks()

    def clear_log(self) -> None:
        self.log.configure(state=tk.NORMAL)
        self.log.delete("1.0", tk.END)
        self.log.configure(state=tk.DISABLED)

    def normalise_path(self, raw: str | Path) -> Path:
        return Path(str(raw).strip().strip("{}\"")).expanduser().resolve()

    def discover_d_folders(self, path: Path) -> list[Path]:
        # Accept either .d directories or analysis.tdf files dragged from Explorer.
        if path.is_file() and path.name.lower() == DB_NAME:
            return [path.parent] if path.parent.suffix.lower() == ".d" else []
        if path.is_dir() and path.suffix.lower() == ".d":
            return [path]
        if not path.is_dir():
            return []
        found: list[Path] = []
        try:
            for current, dirs, _files in os.walk(path):
                current_path = Path(current)
                d_names = [name for name in dirs if name.lower().endswith(".d")]
                found.extend(current_path / name for name in d_names)
                dirs[:] = [name for name in dirs if not name.lower().endswith(".d")]
        except OSError as exc:
            self.write_log(f"Could not scan {path}: {exc}")
        return found

    def add_paths(self, paths: list[Path]) -> None:
        discovered: list[Path] = []
        for path in paths:
            discovered.extend(self.discover_d_folders(path))
        added = 0
        for folder in sorted(set(discovered), key=lambda p: str(p).lower()):
            key = str(folder).lower()
            if key in self.items:
                continue
            valid = (folder / DB_NAME).is_file()
            item_id = self.tree.insert("", tk.END, values=("☑", folder.name, "Ready" if valid else "analysis.tdf missing", str(folder.parent)))
            self.items[key] = {"path": folder, "checked": True, "item_id": item_id}
            added += 1
        self.update_summary()
        self.write_log(f"Added {added} new .d folder(s).")

    def scan_parent(self) -> None:
        selected = filedialog.askdirectory(title="Select a parent folder containing .d folders")
        if selected:
            self.add_paths([self.normalise_path(selected)])

    def add_folders(self) -> None:
        # Native Windows directory dialogs select one folder at a time. Re-open until cancelled.
        count_before = len(self.items)
        while True:
            selected = filedialog.askdirectory(title="Select a .d or parent folder (Cancel when finished)")
            if not selected:
                break
            self.add_paths([self.normalise_path(selected)])
        if len(self.items) == count_before:
            self.update_summary()

    def parse_drop_paths(self, data: str) -> list[Path]:
        try:
            raw_paths = list(self.tk.splitlist(data))
        except tk.TclError:
            raw_paths = re.findall(r"\{[^}]+\}|\S+", data)
        paths: list[Path] = []
        for raw in raw_paths:
            try:
                paths.append(self.normalise_path(raw))
            except OSError:
                self.write_log(f"Ignored invalid dropped path: {raw}")
        return paths

    def on_drop(self, event) -> None:
        self.add_paths(self.parse_drop_paths(event.data))

    def on_tree_click(self, event) -> None:
        region = self.tree.identify_region(event.x, event.y)
        column = self.tree.identify_column(event.x)
        item_id = self.tree.identify_row(event.y)
        if region == "cell" and column == "#1" and item_id:
            self.toggle_item(item_id)
            return "break"
        return None

    def toggle_item(self, item_id: str) -> None:
        for record in self.items.values():
            if record["item_id"] == item_id:
                record["checked"] = not bool(record["checked"])
                values = list(self.tree.item(item_id, "values"))
                values[0] = "☑" if record["checked"] else "☐"
                self.tree.item(item_id, values=values)
                break
        self.update_summary()

    def toggle_highlighted(self) -> None:
        for item_id in self.tree.selection():
            self.toggle_item(item_id)

    def set_all_checked(self, checked: bool) -> None:
        for record in self.items.values():
            record["checked"] = checked
            values = list(self.tree.item(record["item_id"], "values"))
            values[0] = "☑" if checked else "☐"
            self.tree.item(record["item_id"], values=values)
        self.update_summary()

    def remove_highlighted(self) -> None:
        selected_ids = set(self.tree.selection())
        for key, record in list(self.items.items()):
            if record["item_id"] in selected_ids:
                self.tree.delete(record["item_id"])
                del self.items[key]
        self.update_summary()

    def clear_items(self) -> None:
        for record in self.items.values():
            self.tree.delete(record["item_id"])
        self.items.clear()
        self.update_summary()

    def update_summary(self) -> None:
        total = len(self.items)
        selected = sum(bool(record["checked"]) for record in self.items.values())
        self.status_var.set(f"{selected} of {total} dataset(s) selected.")

    @staticmethod
    def quote_identifier(name: str) -> str:
        return '"' + name.replace('"', '""') + '"'

    def inspect_database(self, db_path: Path) -> tuple[str, str, str]:
        if not db_path.is_file():
            return "missing", "analysis.tdf missing", ""
        try:
            uri = db_path.resolve().as_uri() + "?mode=ro"
            with sqlite3.connect(uri, uri=True, timeout=10) as connection:
                tables = connection.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
                table = next((r[0] for r in tables if r[0].lower() == "timscalibration"), None)
                if not table:
                    return "invalid", "TimsCalibration missing", ""
                table_q = self.quote_identifier(table)
                cols = connection.execute(f"PRAGMA table_info({table_q})").fetchall()
                id_col = next((r[1] for r in cols if r[1].lower() == "id"), None)
                model_col = next((r[1] for r in cols if r[1].lower() == "modeltype"), None)
                if not id_col or not model_col:
                    return "invalid", "Required columns missing", ""
                id_q, model_q = self.quote_identifier(id_col), self.quote_identifier(model_col)
                rows = connection.execute(f"SELECT {model_q} FROM {table_q} WHERE {id_q} = ?", (TARGET_ID,)).fetchall()
                if len(rows) != 1:
                    return "invalid", f"Expected one Id={TARGET_ID} row; found {len(rows)}", ""
                value = rows[0][0]
                if value == OLD_MODEL_TYPE:
                    return "needed", "Fix required", f"ModelType={value}"
                if value == NEW_MODEL_TYPE:
                    return "fixed", "Already fixed", f"ModelType={value}"
                return "other", "Not changed", f"ModelType={value}"
        except sqlite3.Error as exc:
            return "error", "Database error", str(exc)
        except OSError as exc:
            return "error", "File error", str(exc)

    def checked_records(self) -> list[dict[str, object]]:
        return [record for record in self.items.values() if record["checked"]]

    def set_item_status(self, record: dict[str, object], status: str) -> None:
        item_id = record["item_id"]
        values = list(self.tree.item(item_id, "values"))
        values[2] = status
        self.tree.item(item_id, values=values)
        self.tree.see(item_id)

    def set_busy(self, busy: bool, maximum: int = 1) -> None:
        state = tk.DISABLED if busy else tk.NORMAL
        self.dry_button.configure(state=state)
        self.fix_button.configure(state=state)
        self.delete_button.configure(state=state)
        self.progress.configure(maximum=max(maximum, 1), value=0)
        self.update_idletasks()

    def run_dry_check(self) -> None:
        records = self.checked_records()
        if not records:
            messagebox.showinfo(APP_NAME, "Select at least one dataset first.")
            return
        self.set_busy(True, len(records))
        counts: dict[str, int] = {}
        try:
            self.write_log("Dry Check started. No files will be modified.")
            for index, record in enumerate(records, 1):
                path = record["path"]
                code, status, detail = self.inspect_database(path / DB_NAME)
                counts[code] = counts.get(code, 0) + 1
                self.set_item_status(record, status)
                self.write_log(f"DRY CHECK | {path} | {status}" + (f" | {detail}" if detail else ""))
                self.progress.configure(value=index)
                self.update_idletasks()
        finally:
            self.set_busy(False)
        needed = counts.get("needed", 0)
        self.status_var.set(f"Dry Check complete: {needed} dataset(s) require the fix.")
        messagebox.showinfo(APP_NAME, f"Dry Check complete.\n\n{needed} selected dataset(s) require the fix.\nNo files were changed.")

    def apply_fix(self, db_path: Path) -> tuple[str, str]:
        code, status, detail = self.inspect_database(db_path)
        if code != "needed":
            return code, status + (f": {detail}" if detail else "")
        if not os.access(db_path, os.R_OK | os.W_OK):
            return "error", "analysis.tdf is not readable and writable"

        timestamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        backup = db_path.parent / f"{BACKUP_PREFIX}{timestamp}"
        try:
            shutil.copy2(db_path, backup)
        except OSError as exc:
            return "error", f"Backup failed: {exc}"

        try:
            with sqlite3.connect(db_path, timeout=30) as connection:
                table_q = self.quote_identifier("TimsCalibration")
                connection.execute("BEGIN IMMEDIATE")
                cursor = connection.execute(
                    f"UPDATE {table_q} SET {self.quote_identifier('ModelType')} = ? "
                    f"WHERE {self.quote_identifier('Id')} = ? AND {self.quote_identifier('ModelType')} = ?",
                    (NEW_MODEL_TYPE, TARGET_ID, OLD_MODEL_TYPE),
                )
                if cursor.rowcount != 1:
                    raise RuntimeError(f"Expected one changed row; changed {cursor.rowcount}")
                value = connection.execute(
                    f"SELECT {self.quote_identifier('ModelType')} FROM {table_q} WHERE {self.quote_identifier('Id')} = ?",
                    (TARGET_ID,),
                ).fetchone()
                if not value or value[0] != NEW_MODEL_TYPE:
                    raise RuntimeError("Post-update verification failed")
                connection.commit()
            return "updated", f"Fixed; backup: {backup.name}"
        except (sqlite3.Error, RuntimeError, OSError) as exc:
            try:
                shutil.copy2(backup, db_path)
                return "error", f"Update failed; original restored: {exc}"
            except OSError as restore_exc:
                return "error", f"Update failed: {exc}; restore failed: {restore_exc}; backup: {backup}"

    def delete_backups(self) -> None:
        records = self.checked_records()
        if not records:
            messagebox.showinfo(APP_NAME, "Select at least one dataset first.")
            return

        found: list[Path] = []
        per_dataset: dict[Path, list[Path]] = {}
        for record in records:
            folder = record["path"]
            backups = sorted(
                (p for p in folder.glob(f"{BACKUP_PREFIX}*") if p.is_file()),
                key=lambda p: p.name.lower(),
            )
            if backups:
                per_dataset[folder] = backups
                found.extend(backups)

        if not found:
            messagebox.showinfo(
                APP_NAME,
                "No IMCalFixer analysis.tdf backup files were found in the selected datasets.",
            )
            return

        dataset_count = len(per_dataset)
        if not messagebox.askyesno(
            APP_NAME,
            f"Permanently delete {len(found)} backup file(s) from {dataset_count} selected dataset(s)?\n\n"
            f"Only files beginning with '{BACKUP_PREFIX}' will be deleted. "
            "The active analysis.tdf files will not be touched. This cannot be undone.",
            icon=messagebox.WARNING,
        ):
            return

        deleted = errors = 0
        self.set_busy(True, len(found))
        try:
            self.write_log(f"Backup cleanup started for {dataset_count} dataset(s).")
            index = 0
            for folder, backups in per_dataset.items():
                folder_errors = 0
                for backup in backups:
                    index += 1
                    try:
                        backup.unlink()
                        deleted += 1
                        self.write_log(f"DELETED BACKUP | {backup}")
                    except OSError as exc:
                        errors += 1
                        folder_errors += 1
                        self.write_log(f"DELETE FAILED | {backup} | {exc}")
                    self.progress.configure(value=index)
                    self.update_idletasks()
                self.set_item_status(
                    next(r for r in records if r["path"] == folder),
                    "Backups deleted" if not folder_errors else "Backup cleanup error",
                )
        finally:
            self.set_busy(False)

        self.status_var.set(f"Backup cleanup complete: {deleted} deleted, {errors} error(s).")
        box = messagebox.showwarning if errors else messagebox.showinfo
        box(
            APP_NAME,
            f"Backup cleanup complete.\n\nDeleted: {deleted}\nErrors: {errors}\n\n"
            "The active analysis.tdf files were not modified.",
        )

    def run_update(self) -> None:
        records = self.checked_records()
        if not records:
            messagebox.showinfo(APP_NAME, "Select at least one dataset first.")
            return
        if not messagebox.askyesno(
            APP_NAME,
            f"Back up and process {len(records)} selected dataset(s)?\n\n"
            "Only TimsCalibration Id=1 with ModelType=4 will be changed. "
            "Close any Bruker software using the data before continuing.",
            icon=messagebox.WARNING,
        ):
            return
        self.set_busy(True, len(records))
        updated = errors = 0
        try:
            self.write_log("Fix operation started.")
            for index, record in enumerate(records, 1):
                path = record["path"]
                code, detail = self.apply_fix(path / DB_NAME)
                status = "Fixed" if code == "updated" else detail.split(":", 1)[0]
                self.set_item_status(record, status)
                self.write_log(f"{code.upper()} | {path} | {detail}")
                updated += code == "updated"
                errors += code == "error"
                self.progress.configure(value=index)
                self.update_idletasks()
        finally:
            self.set_busy(False)
        self.status_var.set(f"Complete: {updated} fixed, {errors} error(s).")
        box = messagebox.showwarning if errors else messagebox.showinfo
        box(APP_NAME, f"Operation complete.\n\nFixed: {updated}\nErrors: {errors}\n\nSee the activity log for details.")


def main() -> None:
    IMCalFixer().mainloop()


if __name__ == "__main__":
    main()
