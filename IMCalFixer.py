#!/usr/bin/env python3
"""IMCalFixer: Tkinter GUI for patching TIMS calibration ModelType 4 -> 2 in Bruker .d folders."""
from __future__ import annotations

import datetime as dt
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import imcalfixer_core as core
from imcalfixer_core import APP_NAME, APP_VERSION, BACKUP_PREFIX, DB_NAME

try:
    from tkinterdnd2 import DND_FILES, TkinterDnD

    DND_AVAILABLE = True
    BaseWindow = TkinterDnD.Tk
except ImportError:
    DND_AVAILABLE = False
    DND_FILES = None
    BaseWindow = tk.Tk

SKIPPED_CODES = (core.OTHER, core.MISSING, core.INVALID, core.BUSY)


class IMCalFixer(BaseWindow):
    def __init__(self):
        super().__init__()
        self.title(f"{APP_NAME} v{APP_VERSION}")
        self.geometry("1080x720")
        self.minsize(840, 580)
        self.items = {}
        self.messages = queue.Queue()
        self.cancel_event = threading.Event()
        self.worker = None
        self.closing = False
        self._style()
        self._ui()
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.after(100, self._poll)

    # ----------------------------------------------------------------- UI setup
    def _style(self):
        s = ttk.Style(self)
        try:
            s.theme_use("vista")
        except tk.TclError:
            pass
        s.configure("Title.TLabel", font=("Segoe UI", 17, "bold"))
        s.configure("Sub.TLabel", foreground="#4b5563")
        s.configure("Primary.TButton", font=("Segoe UI", 10, "bold"), padding=(12, 7))
        s.configure("Treeview", rowheight=27)

    def _ui(self):
        o = ttk.Frame(self, padding=16)
        o.pack(fill="both", expand=True)
        h = ttk.Frame(o)
        h.pack(fill="x")
        ttk.Label(h, text=APP_NAME, style="Title.TLabel").pack(side="left")
        ttk.Label(h, text=f"Version {APP_VERSION}", style="Sub.TLabel").pack(side="left", padx=10, pady=(7, 0))
        ttk.Label(o, text="Pre-checks selected datasets, skips ModelType 2, and changes the TimsCalibration rows used by "
                          "the frames from ModelType 4 to 2.", style="Sub.TLabel").pack(anchor="w", pady=(2, 12))

        t = ttk.Frame(o)
        t.pack(fill="x", pady=(0, 8))
        self.selection_controls = []
        for text, cmd in [("Scan parent folder...", self.scan_parent), ("Add .d folders...", self.add_folders),
                          ("Remove", self.remove_selected), ("Clear", self.clear_items),
                          ("Select all", lambda: self.set_all(True)), ("Deselect all", lambda: self.set_all(False))]:
            b = ttk.Button(t, text=text, command=cmd)
            b.pack(side="left", padx=(0, 5))
            self.selection_controls.append(b)
        ttk.Separator(t, orient="vertical").pack(side="left", fill="y", padx=5)
        self.revert_btn = ttk.Button(t, text="Revert fix...", command=self.start_revert)
        self.revert_btn.pack(side="left", padx=(0, 5))
        self.delete_btn = ttk.Button(t, text="Delete backups...", command=self.delete_backups)
        self.delete_btn.pack(side="left")

        txt = ("Drag and drop multiple .d folders, analysis.tdf files, or parent folders here" if DND_AVAILABLE
               else "Drag and drop unavailable. Install tkinterdnd2 to enable it.")
        self.drop = tk.Label(o, text=txt, bg="#eef6ff" if DND_AVAILABLE else "#f3f4f6",
                             fg="#174ea6" if DND_AVAILABLE else "#6b7280", relief="groove", pady=11)
        self.drop.pack(fill="x", pady=(0, 8))
        if DND_AVAILABLE:
            self.drop.drop_target_register(DND_FILES)
            self.drop.dnd_bind("<<Drop>>", self.on_drop)

        f = ttk.Frame(o)
        f.pack(fill="both", expand=True)
        cols = ("use", "dataset", "status", "path")
        self.tree = ttk.Treeview(f, columns=cols, show="headings", selectmode="extended")
        for c, txt, w in [("use", "Use", 55), ("dataset", "Dataset", 300), ("status", "Status", 220),
                          ("path", "Location", 430)]:
            self.tree.heading(c, text=txt)
            self.tree.column(c, width=w, anchor="center" if c == "use" else "w")
        y = ttk.Scrollbar(f, orient="vertical", command=self.tree.yview)
        x = ttk.Scrollbar(f, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=y.set, xscrollcommand=x.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        y.grid(row=0, column=1, sticky="ns")
        x.grid(row=1, column=0, sticky="ew")
        f.rowconfigure(0, weight=1)
        f.columnconfigure(0, weight=1)
        self.tree.bind("<Button-1>", self.on_click)

        a = ttk.Frame(o)
        a.pack(fill="x", pady=(10, 7))
        self.dry_btn = ttk.Button(a, text="Dry Check", command=self.start_dry, style="Primary.TButton")
        self.dry_btn.pack(side="left")
        self.fix_btn = ttk.Button(a, text="Pre-check and apply fix", command=self.start_fix, style="Primary.TButton")
        self.fix_btn.pack(side="left", padx=8)
        self.cancel_btn = ttk.Button(a, text="Cancel", command=self.cancel_job, state="disabled")
        self.cancel_btn.pack(side="left")
        self.progress = ttk.Progressbar(a, mode="determinate", length=220)
        self.progress.pack(side="right")
        self.status = tk.StringVar(value="Add one or more .d folders to begin.")
        ttk.Label(o, textvariable=self.status).pack(anchor="w")

        lh = ttk.Frame(o)
        lh.pack(fill="x", pady=(8, 2))
        ttk.Label(lh, text="Activity log", font=("Segoe UI", 10, "bold")).pack(side="left")
        ttk.Button(lh, text="Clear log", command=self.clear_log).pack(side="right")
        self.log = tk.Text(o, height=9, state="disabled", font=("Consolas", 9), wrap="word")
        self.log.pack(fill="x")
        ttk.Label(o, text="Cancellation occurs safely between datasets. Close Bruker software using the data before "
                          "applying fixes. Prefer local copies over network shares.",
                  foreground="#8a3b12").pack(anchor="w", pady=(7, 0))

    # ------------------------------------------------------------------ helpers
    def log_line(self, text):
        self.log.configure(state="normal")
        self.log.insert("end", f"[{dt.datetime.now():%H:%M:%S}] {text}\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def clear_log(self):
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")

    @staticmethod
    def norm(p):
        return Path(str(p).strip()).expanduser()

    def busy_now(self):
        return self.worker is not None and self.worker.is_alive()

    # ------------------------------------------------------------ dataset list
    def add_paths(self, paths):
        if self.busy_now():
            messagebox.showinfo(APP_NAME, "Please wait until the current job has finished.")
            return
        self._start("scan", paths, total=0)

    def _add_found(self, found):
        added = 0
        for p in found:
            k = str(p).lower()
            if k in self.items:
                continue
            ready = "Ready" if (p / DB_NAME).is_file() else "analysis.tdf missing"
            iid = self.tree.insert("", "end", values=("☑", p.name, ready, str(p.parent)))
            self.items[k] = {"path": p, "checked": True, "iid": iid}
            added += 1
        self.summary()
        self.log_line(f"Added {added} new .d folder(s).")

    def scan_parent(self):
        p = filedialog.askdirectory(title="Select parent folder")
        if p:
            self.add_paths([self.norm(p)])

    def add_folders(self):
        picked = []
        while True:
            p = filedialog.askdirectory(title="Select .d or parent folder (Cancel when finished)")
            if not p:
                break
            picked.append(self.norm(p))
        if picked:
            self.add_paths(picked)

    def on_drop(self, e):
        try:
            raw = self.tk.splitlist(e.data)
        except tk.TclError:
            import re
            raw = [v[1:-1] if v.startswith("{") and v.endswith("}") else v
                   for v in re.findall(r"\{[^}]+\}|\S+", e.data)]
        self.add_paths([self.norm(v) for v in raw])

    def on_click(self, e):
        if self.tree.identify_region(e.x, e.y) == "cell" and self.tree.identify_column(e.x) == "#1":
            iid = self.tree.identify_row(e.y)
            if iid:
                self.toggle(iid)
                return "break"

    def _set_mark(self, r):
        v = list(self.tree.item(r["iid"], "values"))
        v[0] = "☑" if r["checked"] else "☐"
        self.tree.item(r["iid"], values=v)

    def toggle(self, iid):
        for r in self.items.values():
            if r["iid"] == iid:
                r["checked"] = not r["checked"]
                self._set_mark(r)
                break
        self.summary()

    def set_all(self, val):
        for r in self.items.values():
            r["checked"] = val
            self._set_mark(r)
        self.summary()

    def remove_selected(self):
        ids = set(self.tree.selection())
        for k, r in list(self.items.items()):
            if r["iid"] in ids:
                self.tree.delete(r["iid"])
                del self.items[k]
        self.summary()

    def clear_items(self):
        for r in self.items.values():
            self.tree.delete(r["iid"])
        self.items.clear()
        self.summary()

    def summary(self):
        n = sum(r["checked"] for r in self.items.values())
        self.status.set(f"{n} of {len(self.items)} dataset(s) selected.")

    def checked(self):
        return [r for r in self.items.values() if r["checked"]]

    def set_status(self, r, text):
        if self.tree.exists(r["iid"]):
            v = list(self.tree.item(r["iid"], "values"))
            v[2] = text
            self.tree.item(r["iid"], values=v)
            self.tree.see(r["iid"])

    # --------------------------------------------------------------- jobs
    def busy(self, on, total=1):
        state = "disabled" if on else "normal"
        for b in self.selection_controls + [self.dry_btn, self.fix_btn, self.delete_btn, self.revert_btn]:
            b.configure(state=state)
        self.cancel_btn.configure(state="normal" if on else "disabled")
        if not on:
            self.progress.stop()
            self.progress.configure(mode="determinate")
        elif total:
            self.progress.configure(mode="determinate", maximum=max(total, 1), value=0)
        else:  # folder scan: size unknown
            self.progress.configure(mode="indeterminate")
            self.progress.start(15)

    def start_dry(self):
        self._start_records("dry")

    def start_fix(self):
        n = len(self.checked())
        if not n:
            messagebox.showinfo(APP_NAME, "Select at least one dataset first.")
            return
        if not messagebox.askyesno(
                APP_NAME, f"Pre-check {n} selected dataset(s) and fix only those with ModelType 4?\n\n"
                          "Datasets already at ModelType 2 are skipped without backup or write operations.",
                icon=messagebox.WARNING):
            return
        self._start_records("fix")

    def start_revert(self):
        n = len(self.checked())
        if not n:
            messagebox.showinfo(APP_NAME, "Select at least one dataset first.")
            return
        if not messagebox.askyesno(
                APP_NAME, f"Revert the fix in {n} selected dataset(s)?\n\nCalibration rows that are ModelType 2 now "
                          "and were ModelType 4 in the oldest IMCalFixer backup are set back to 4. "
                          "Backups are kept.", icon=messagebox.WARNING):
            return
        self._start_records("revert")

    def _start_records(self, kind):
        recs = self.checked()
        if not recs:
            messagebox.showinfo(APP_NAME, "Select at least one dataset first.")
            return
        self._start(kind, recs, total=len(recs))

    def _start(self, kind, payload, total):
        if self.busy_now():
            return
        self.cancel_event.clear()
        self.busy(True, total)
        names = {"dry": "Dry Check", "fix": "Pre-check and fix", "revert": "Revert", "scan": "Folder scan"}
        self.log_line(f"{names[kind]} started in background.")
        target = self._scan_worker if kind == "scan" else self._worker
        self.worker = threading.Thread(target=target, args=(kind, payload), daemon=True)
        self.worker.start()

    def _scan_worker(self, kind, paths):
        found = []
        try:
            found = core.discover_all(paths, lambda e: self.messages.put(("log", f"Scan error | {e}")))
        except Exception as e:  # noqa: BLE001 - report anything, never leave the GUI locked
            self.messages.put(("log", f"Scan failed | {type(e).__name__}: {e}"))
        finally:
            self.messages.put(("scanned", found))

    def _worker(self, kind, recs):
        counts = {}
        cancelled = False
        try:
            for i, r in enumerate(recs, 1):
                if self.cancel_event.is_set():
                    cancelled = True
                    break
                path = r["path"]
                db = path / DB_NAME
                if kind == "revert":
                    res = core.revert(db)
                    counts[res.code] = counts.get(res.code, 0) + 1
                    self.messages.put(("item", r, {core.REVERTED: "Reverted", core.NOTHING: "Nothing to revert"}
                                       .get(res.code, "Error")))
                    self.messages.put(("log", f"{res.code.upper()} | {path} | {res.detail}"))
                else:
                    ins = core.inspect(db)
                    counts[ins.code] = counts.get(ins.code, 0) + 1
                    self.messages.put(("item", r, ins.status))
                    self.messages.put(("log", f"CHECK | {path} | {ins.status}" + (f" | {ins.detail}" if ins.detail else "")))
                    if kind == "fix" and ins.code == core.NEEDED:
                        res = core.apply_fix(db)
                        key = "fix_" + res.code
                        counts[key] = counts.get(key, 0) + 1
                        self.messages.put(("item", r, "Fixed" if res.code == core.UPDATED else "Error"))
                        self.messages.put(("log", f"{res.code.upper()} | {path} | {res.detail}"))
                self.messages.put(("progress", i, len(recs)))
        except Exception as e:  # noqa: BLE001 - report anything, never leave the GUI locked
            counts["crash"] = counts.get("crash", 0) + 1
            self.messages.put(("log", f"UNEXPECTED ERROR | {type(e).__name__}: {e}"))
        finally:
            self.messages.put(("done", kind, counts, cancelled))

    def cancel_job(self):
        self.cancel_event.set()
        self.cancel_btn.configure(state="disabled")
        self.status.set("Cancellation requested. Finishing the current dataset safely...")
        self.log_line("Cancellation requested.")

    def _poll(self):
        try:
            while True:
                m = self.messages.get_nowait()
                typ = m[0]
                if typ == "item":
                    self.set_status(m[1], m[2])
                elif typ == "log":
                    self.log_line(m[1])
                elif typ == "progress":
                    self.progress.configure(value=m[1])
                    self.status.set(f"Processed {m[1]} of {m[2]} selected dataset(s)...")
                elif typ == "scanned":
                    self.busy(False)
                    self._add_found(m[1])
                elif typ == "done":
                    self._done(*m[1:])
        except queue.Empty:
            pass
        if self.closing and not self.busy_now() and self.messages.empty():
            self.destroy()
            return
        self.after(100, self._poll)

    def _done(self, kind, c, cancelled):
        self.busy(False)
        if self.closing:
            return
        g = c.get
        errors = g(core.ERROR, 0) + g("fix_" + core.ERROR, 0) + g("fix_" + core.BUSY, 0) + g("crash", 0)
        skipped = sum(g(k, 0) for k in SKIPPED_CODES)
        if kind == "revert":
            msg = (f"Reverted: {g(core.REVERTED, 0)}\nNothing to revert: {g(core.NOTHING, 0)}\n"
                   f"Skipped (in use): {g(core.BUSY, 0)}\nErrors: {g(core.ERROR, 0) + g('crash', 0)}")
        else:
            checked = sum(g(k, 0) for k in (core.NEEDED, core.FIXED, core.ERROR, *SKIPPED_CODES))
            if kind == "fix":
                msg = (f"Checked: {checked}\nFixed: {g('fix_' + core.UPDATED, 0)}\n"
                       f"Already ModelType 2, skipped: {g(core.FIXED, 0)}\nOther skipped/invalid/in use: {skipped}\n"
                       f"Errors: {errors}")
            else:
                msg = (f"Checked: {checked}\nFix required: {g(core.NEEDED, 0)}\nAlready ModelType 2: {g(core.FIXED, 0)}\n"
                       f"Other skipped/invalid/in use: {skipped}\nErrors: {errors}")
        title = "Cancelled" if cancelled else "Complete"
        self.status.set(title + ": " + msg.replace("\n", " | "))
        self.log_line(title + " | " + msg.replace("\n", " | "))
        messagebox.showinfo(APP_NAME, title + ".\n\n" + msg)

    def on_close(self):
        if not self.busy_now():
            self.destroy()
            return
        if not messagebox.askyesno(APP_NAME, "A job is running. Cancel it after the current dataset and close?",
                                   icon=messagebox.WARNING):
            return
        self.closing = True
        self.cancel_job()

    # ---------------------------------------------------------- backup cleanup
    def delete_backups(self):
        recs = self.checked()
        if not recs:
            messagebox.showinfo(APP_NAME, "Select at least one dataset first.")
            return
        per_ds = [core.list_backups(r["path"]) for r in recs]
        total = sum(len(b) for b in per_ds)
        if not total:
            messagebox.showinfo(APP_NAME, "No IMCalFixer backup files found in selected datasets.")
            return
        size_mb = sum(p.stat().st_size for b in per_ds for p in b) / 1e6
        keep = messagebox.askyesnocancel(
            APP_NAME, f"Found {total} backup file(s), {size_mb:.1f} MB, in {len(recs)} dataset(s).\n\n"
                      "Keep the oldest backup of each dataset (the original, unpatched file)?\n\n"
                      "Yes: delete all except the oldest per dataset\nNo: delete all backups permanently\n"
                      "Cancel: delete nothing", icon=messagebox.WARNING)
        if keep is None:
            return
        files = [p for b in per_ds for p in (b[1:] if keep else b)]
        if not files:
            messagebox.showinfo(APP_NAME, "Nothing to delete: each dataset has only its oldest backup.")
            return
        if not keep and not messagebox.askyesno(
                APP_NAME, f"Permanently delete all {len(files)} backup file(s)? Reverting will no longer be possible.",
                icon=messagebox.WARNING):
            return
        deleted = errors = 0
        for p in files:
            if not p.name.startswith(BACKUP_PREFIX):
                continue
            try:
                p.unlink()
                deleted += 1
                self.log_line(f"DELETED BACKUP | {p}")
            except OSError as e:
                errors += 1
                self.log_line(f"DELETE FAILED | {p} | {e}")
        messagebox.showinfo(APP_NAME, f"Backup cleanup complete.\n\nDeleted: {deleted}\nErrors: {errors}")


def main():
    IMCalFixer().mainloop()


if __name__ == "__main__":
    main()
