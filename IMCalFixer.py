#!/usr/bin/env python3
"""IMCalFixer: safely update one TIMS calibration record in Bruker .d folders."""
from __future__ import annotations
import datetime as dt
import os, queue, re, shutil, sqlite3, threading, tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

APP_NAME="IMCalFixer"; APP_VERSION="1.3.0"; DB_NAME="analysis.tdf"
BACKUP_PREFIX="analysis.tdf.backup_"; TARGET_ID=1; OLD_MODEL_TYPE=4; NEW_MODEL_TYPE=2
try:
    from tkinterdnd2 import DND_FILES, TkinterDnD
    DND_AVAILABLE=True; BaseWindow=TkinterDnD.Tk
except ImportError:
    DND_AVAILABLE=False; DND_FILES=None; BaseWindow=tk.Tk

class IMCalFixer(BaseWindow):
    def __init__(self):
        super().__init__(); self.title(f"{APP_NAME} v{APP_VERSION}"); self.geometry("1080x720"); self.minsize(840,580)
        self.items={}; self.messages=queue.Queue(); self.cancel_event=threading.Event(); self.worker=None; self.job_kind=None
        self._style(); self._ui(); self.after(100,self._poll)
    def _style(self):
        s=ttk.Style(self)
        try:s.theme_use("vista")
        except tk.TclError:pass
        s.configure("Title.TLabel",font=("Segoe UI",17,"bold")); s.configure("Sub.TLabel",foreground="#4b5563")
        s.configure("Primary.TButton",font=("Segoe UI",10,"bold"),padding=(12,7)); s.configure("Treeview",rowheight=27)
    def _ui(self):
        o=ttk.Frame(self,padding=16); o.pack(fill="both",expand=True)
        h=ttk.Frame(o); h.pack(fill="x"); ttk.Label(h,text=APP_NAME,style="Title.TLabel").pack(side="left"); ttk.Label(h,text=f"Version {APP_VERSION}",style="Sub.TLabel").pack(side="left",padx=10,pady=(7,0))
        ttk.Label(o,text="Pre-checks selected datasets, skips ModelType 2, and safely changes only TimsCalibration Id=1 from ModelType 4 to 2.",style="Sub.TLabel").pack(anchor="w",pady=(2,12))
        t=ttk.Frame(o); t.pack(fill="x",pady=(0,8)); self.selection_controls=[]
        for text,cmd in [("Scan parent folder...",self.scan_parent),("Add .d folders...",self.add_folders),("Remove",self.remove_selected),("Clear",self.clear_items),("Select all",lambda:self.set_all(True)),("Deselect all",lambda:self.set_all(False))]:
            b=ttk.Button(t,text=text,command=cmd); b.pack(side="left",padx=(0,5)); self.selection_controls.append(b)
        ttk.Separator(t,orient="vertical").pack(side="left",fill="y",padx=5)
        self.delete_btn=ttk.Button(t,text="Delete backups...",command=self.delete_backups); self.delete_btn.pack(side="left")
        txt="Drag and drop multiple .d folders, analysis.tdf files, or parent folders here" if DND_AVAILABLE else "Drag and drop unavailable. Install tkinterdnd2 to enable it."
        self.drop=tk.Label(o,text=txt,bg="#eef6ff" if DND_AVAILABLE else "#f3f4f6",fg="#174ea6" if DND_AVAILABLE else "#6b7280",relief="groove",pady=11); self.drop.pack(fill="x",pady=(0,8))
        if DND_AVAILABLE:self.drop.drop_target_register(DND_FILES); self.drop.dnd_bind("<<Drop>>",self.on_drop)
        f=ttk.Frame(o); f.pack(fill="both",expand=True); cols=("use","dataset","status","path")
        self.tree=ttk.Treeview(f,columns=cols,show="headings",selectmode="extended")
        for c,txt,w in [("use","Use",55),("dataset","Dataset",300),("status","Status",220),("path","Location",430)]:self.tree.heading(c,text=txt); self.tree.column(c,width=w,anchor="center" if c=="use" else "w")
        y=ttk.Scrollbar(f,orient="vertical",command=self.tree.yview); x=ttk.Scrollbar(f,orient="horizontal",command=self.tree.xview); self.tree.configure(yscrollcommand=y.set,xscrollcommand=x.set)
        self.tree.grid(row=0,column=0,sticky="nsew"); y.grid(row=0,column=1,sticky="ns"); x.grid(row=1,column=0,sticky="ew"); f.rowconfigure(0,weight=1); f.columnconfigure(0,weight=1)
        self.tree.bind("<Button-1>",self.on_click)
        a=ttk.Frame(o); a.pack(fill="x",pady=(10,7)); self.dry_btn=ttk.Button(a,text="Dry Check",command=self.start_dry,style="Primary.TButton"); self.dry_btn.pack(side="left")
        self.fix_btn=ttk.Button(a,text="Pre-check and apply fix",command=self.start_fix,style="Primary.TButton"); self.fix_btn.pack(side="left",padx=8)
        self.cancel_btn=ttk.Button(a,text="Cancel",command=self.cancel_job,state="disabled"); self.cancel_btn.pack(side="left")
        self.progress=ttk.Progressbar(a,mode="determinate",length=220); self.progress.pack(side="right")
        self.status=tk.StringVar(value="Add one or more .d folders to begin."); ttk.Label(o,textvariable=self.status).pack(anchor="w")
        lh=ttk.Frame(o); lh.pack(fill="x",pady=(8,2)); ttk.Label(lh,text="Activity log",font=("Segoe UI",10,"bold")).pack(side="left"); ttk.Button(lh,text="Clear log",command=self.clear_log).pack(side="right")
        self.log=tk.Text(o,height=9,state="disabled",font=("Consolas",9),wrap="word"); self.log.pack(fill="x")
        ttk.Label(o,text="Cancellation occurs safely between datasets. Close Bruker software using the data before applying fixes.",foreground="#8a3b12").pack(anchor="w",pady=(7,0))
    def log_line(self,text):
        self.log.configure(state="normal"); self.log.insert("end",f"[{dt.datetime.now():%H:%M:%S}] {text}\n"); self.log.see("end"); self.log.configure(state="disabled")
    def clear_log(self):self.log.configure(state="normal"); self.log.delete("1.0","end"); self.log.configure(state="disabled")
    def norm(self,p):return Path(str(p).strip().strip('{}"')).expanduser().resolve()
    def discover(self,p):
        if p.is_file() and p.name.lower()==DB_NAME:return [p.parent] if p.parent.suffix.lower()==".d" else []
        if p.is_dir() and p.suffix.lower()==".d":return [p]
        if not p.is_dir():return []
        out=[]
        for cur,dirs,_ in os.walk(p):
            ds=[n for n in dirs if n.lower().endswith(".d")]; out += [Path(cur)/n for n in ds]; dirs[:]=[n for n in dirs if not n.lower().endswith(".d")]
        return out
    def add_paths(self,paths):
        found=[]
        for p in paths:
            try:found+=self.discover(p)
            except OSError as e:self.log_line(f"Scan error | {p} | {e}")
        added=0
        for p in sorted(set(found),key=lambda v:str(v).lower()):
            k=str(p).lower()
            if k in self.items:continue
            iid=self.tree.insert("","end",values=("☑",p.name,"Ready" if (p/DB_NAME).is_file() else "analysis.tdf missing",str(p.parent)))
            self.items[k]={"path":p,"checked":True,"iid":iid}; added+=1
        self.summary(); self.log_line(f"Added {added} new .d folder(s).")
    def scan_parent(self):
        p=filedialog.askdirectory(title="Select parent folder")
        if p:self.add_paths([self.norm(p)])
    def add_folders(self):
        while True:
            p=filedialog.askdirectory(title="Select .d or parent folder (Cancel when finished)")
            if not p:break
            self.add_paths([self.norm(p)])
    def on_drop(self,e):
        try:raw=self.tk.splitlist(e.data)
        except tk.TclError:raw=re.findall(r"\{[^}]+\}|\S+",e.data)
        self.add_paths([self.norm(v) for v in raw])
    def on_click(self,e):
        if self.tree.identify_region(e.x,e.y)=="cell" and self.tree.identify_column(e.x)=="#1":
            iid=self.tree.identify_row(e.y)
            if iid:self.toggle(iid); return "break"
    def toggle(self,iid):
        for r in self.items.values():
            if r["iid"]==iid:
                r["checked"]=not r["checked"]; v=list(self.tree.item(iid,"values")); v[0]="☑" if r["checked"] else "☐"; self.tree.item(iid,values=v); break
        self.summary()
    def set_all(self,val):
        for r in self.items.values():r["checked"]=val; v=list(self.tree.item(r["iid"],"values")); v[0]="☑" if val else "☐"; self.tree.item(r["iid"],values=v)
        self.summary()
    def remove_selected(self):
        ids=set(self.tree.selection())
        for k,r in list(self.items.items()):
            if r["iid"] in ids:self.tree.delete(r["iid"]); del self.items[k]
        self.summary()
    def clear_items(self):
        for r in self.items.values():self.tree.delete(r["iid"])
        self.items.clear(); self.summary()
    def summary(self):self.status.set(f"{sum(r['checked'] for r in self.items.values())} of {len(self.items)} dataset(s) selected.")
    def checked(self):return [r for r in self.items.values() if r["checked"]]
    @staticmethod
    def q(name):return '"'+name.replace('"','""')+'"'
    @classmethod
    def inspect(cls,db):
        if not db.is_file():return "missing","analysis.tdf missing",""
        try:
            with sqlite3.connect(db.resolve().as_uri()+"?mode=ro",uri=True,timeout=10) as con:
                tables=[r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")]; table=next((x for x in tables if x.lower()=="timscalibration"),None)
                if not table:return "invalid","TimsCalibration missing",""
                tq=cls.q(table); cols=con.execute(f"PRAGMA table_info({tq})").fetchall(); ic=next((r[1] for r in cols if r[1].lower()=="id"),None); mc=next((r[1] for r in cols if r[1].lower()=="modeltype"),None)
                if not ic or not mc:return "invalid","Required columns missing",""
                rows=con.execute(f"SELECT {cls.q(mc)} FROM {tq} WHERE {cls.q(ic)}=?",(TARGET_ID,)).fetchall()
                if len(rows)!=1:return "invalid",f"Expected one Id={TARGET_ID} row; found {len(rows)}",""
                val=rows[0][0]
                if val==OLD_MODEL_TYPE:return "needed","Fix required",f"ModelType={val}"
                if val==NEW_MODEL_TYPE:return "fixed","Already fixed; skipped",f"ModelType={val}"
                return "other","Unexpected value; skipped",f"ModelType={val}"
        except (sqlite3.Error,OSError) as e:return "error","Read error",str(e)
    @classmethod
    def apply_fix(cls,db):
        stamp=dt.datetime.now().strftime("%Y%m%d_%H%M%S_%f"); backup=db.parent/f"{BACKUP_PREFIX}{stamp}"
        try:shutil.copy2(db,backup)
        except OSError as e:return "error",f"Backup failed: {e}"
        try:
            with sqlite3.connect(db,timeout=30) as con:
                con.execute("BEGIN IMMEDIATE"); cur=con.execute('UPDATE "TimsCalibration" SET "ModelType"=? WHERE "Id"=? AND "ModelType"=?',(NEW_MODEL_TYPE,TARGET_ID,OLD_MODEL_TYPE))
                if cur.rowcount!=1:raise RuntimeError(f"Expected one changed row; changed {cur.rowcount}")
                val=con.execute('SELECT "ModelType" FROM "TimsCalibration" WHERE "Id"=?',(TARGET_ID,)).fetchone()
                if not val or val[0]!=NEW_MODEL_TYPE:raise RuntimeError("Post-update verification failed")
                con.commit()
            return "updated",f"Fixed; backup: {backup.name}"
        except (sqlite3.Error,RuntimeError,OSError) as e:
            try:shutil.copy2(backup,db); return "error",f"Update failed; original restored: {e}"
            except OSError as r:return "error",f"Update failed: {e}; restore failed: {r}; backup: {backup}"
    def set_status(self,r,text):
        v=list(self.tree.item(r["iid"],"values")); v[2]=text; self.tree.item(r["iid"],values=v); self.tree.see(r["iid"])
    def busy(self,on,total=1):
        state="disabled" if on else "normal"
        for b in self.selection_controls+[self.dry_btn,self.fix_btn,self.delete_btn]:b.configure(state=state)
        self.cancel_btn.configure(state="normal" if on else "disabled"); self.progress.configure(maximum=max(total,1),value=0)
    def start_dry(self):self._start("dry")
    def start_fix(self):
        n=len(self.checked())
        if not n:messagebox.showinfo(APP_NAME,"Select at least one dataset first."); return
        if not messagebox.askyesno(APP_NAME,f"Pre-check {n} selected dataset(s) and fix only those with ModelType 4?\n\nDatasets already at ModelType 2 will be skipped without backup or write operations.",icon=messagebox.WARNING):return
        self._start("fix")
    def _start(self,kind):
        recs=self.checked()
        if not recs:messagebox.showinfo(APP_NAME,"Select at least one dataset first."); return
        if self.worker and self.worker.is_alive():return
        self.cancel_event.clear(); self.job_kind=kind; self.busy(True,len(recs)); self.log_line(("Dry Check" if kind=="dry" else "Pre-check and fix")+" started in background.")
        self.worker=threading.Thread(target=self._worker,args=(kind,recs),daemon=True); self.worker.start()
    def _worker(self,kind,recs):
        counts={"needed":0,"fixed":0,"updated":0,"other":0,"missing":0,"invalid":0,"error":0}; cancelled=False
        for i,r in enumerate(recs,1):
            if self.cancel_event.is_set():cancelled=True; break
            path=r["path"]; code,status,detail=self.inspect(path/DB_NAME); counts[code]=counts.get(code,0)+1
            self.messages.put(("item",r,status)); self.messages.put(("log",f"CHECK | {path} | {status}"+(f" | {detail}" if detail else "")))
            if kind=="fix" and code=="needed":
                if self.cancel_event.is_set():cancelled=True; break
                ucode,udetail=self.apply_fix(path/DB_NAME); counts[ucode]=counts.get(ucode,0)+1; self.messages.put(("item",r,"Fixed" if ucode=="updated" else "Error")); self.messages.put(("log",f"{ucode.upper()} | {path} | {udetail}"))
            self.messages.put(("progress",i,len(recs)))
        self.messages.put(("done",kind,counts,cancelled))
    def cancel_job(self):self.cancel_event.set(); self.cancel_btn.configure(state="disabled"); self.status.set("Cancellation requested. Finishing the current dataset safely..."); self.log_line("Cancellation requested.")
    def _poll(self):
        try:
            while True:
                m=self.messages.get_nowait(); typ=m[0]
                if typ=="item":self.set_status(m[1],m[2])
                elif typ=="log":self.log_line(m[1])
                elif typ=="progress":self.progress.configure(value=m[1]); self.status.set(f"Processed {m[1]} of {m[2]} selected dataset(s)...")
                elif typ=="done":self._done(*m[1:])
        except queue.Empty:pass
        self.after(100,self._poll)
    def _done(self,kind,c,cancelled):
        self.busy(False); checked=sum(c.get(k,0) for k in ("needed","fixed","other","missing","invalid","error")); updated=c.get("updated",0); already=c.get("fixed",0); errors=c.get("error",0)
        if kind=="fix":msg=f"Checked: {checked}\nFixed: {updated}\nAlready ModelType 2, skipped: {already}\nOther skipped/invalid: {c.get('other',0)+c.get('missing',0)+c.get('invalid',0)}\nErrors: {errors}"
        else:msg=f"Checked: {checked}\nFix required: {c.get('needed',0)}\nAlready ModelType 2: {already}\nOther skipped/invalid: {c.get('other',0)+c.get('missing',0)+c.get('invalid',0)}\nErrors: {errors}"
        title="Cancelled" if cancelled else "Complete"; self.status.set(title+": "+msg.replace("\n"," | ")); self.log_line(title+" | "+msg.replace("\n"," | ")); messagebox.showinfo(APP_NAME,title+".\n\n"+msg)
    def delete_backups(self):
        recs=self.checked()
        if not recs:messagebox.showinfo(APP_NAME,"Select at least one dataset first."); return
        files=[p for r in recs for p in r["path"].glob(f"{BACKUP_PREFIX}*") if p.is_file()]
        if not files:messagebox.showinfo(APP_NAME,"No IMCalFixer backup files found in selected datasets."); return
        if not messagebox.askyesno(APP_NAME,f"Permanently delete {len(files)} backup file(s)?\n\nOnly files beginning with '{BACKUP_PREFIX}' will be deleted. Active analysis.tdf files are not touched.",icon=messagebox.WARNING):return
        deleted=errors=0
        for p in files:
            try:p.unlink(); deleted+=1; self.log_line(f"DELETED BACKUP | {p}")
            except OSError as e:errors+=1; self.log_line(f"DELETE FAILED | {p} | {e}")
        messagebox.showinfo(APP_NAME,f"Backup cleanup complete.\n\nDeleted: {deleted}\nErrors: {errors}")

def main():IMCalFixer().mainloop()
if __name__=="__main__":main()
