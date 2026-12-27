"""Sandook (formerly PhotoBridge) desktop shell — bundled HTML interface, existing SQLite archive."""
from __future__ import annotations
import json, os, sys, threading, queue, time, subprocess, shutil
from datetime import datetime
from pathlib import Path
import base64, io, re
import updater
from single import Single,to_front
from recycle import to_bin
from gateway import Gateway
from ui_render import render_html
from thumbs import Thumbs
from core import Engine, canonical, overlap

APP=Path(os.getenv("LOCALAPPDATA",str(Path.home()/".local/share")))/"PhotoBridge"
APP.mkdir(parents=True,exist_ok=True)
ROOT=Path(getattr(sys,"_MEIPASS",Path(__file__).parent))
ASSETS=ROOT/"assets"
RELEASE=json.loads((ROOT/"release_config.json").read_text(encoding="utf-8"))
BUILD=int(RELEASE.get("build",0))
CONFIG=APP/"settings.json"
DEFAULT={"source":"","library":"","theme":"System","monitor":True,"shortcuts":False,"startup":False,"awake":False,"repository":RELEASE.get("repository","")}
def load_config():
    try:
        data={**DEFAULT,**json.loads(CONFIG.read_text(encoding="utf-8"))}
        if not data.get("repository") or str(data["repository"]).lower()=="owner/repo":data["repository"]=DEFAULT["repository"]
        return data
    except (OSError,ValueError): return DEFAULT.copy()
def save_config(c):
    tmp=CONFIG.with_suffix(".tmp")
    tmp.write_text(json.dumps(c,indent=2),encoding="utf-8")
    os.replace(tmp,CONFIG)
def size(n):
    for u in ("B","KB","MB","GB","TB"):
        if n<1000 or u=="TB": return f"{n:.1f} {u}" if u!="B" else f"{int(n)} B"
        n/=1000
def nice_time(s):
    if not s:return "Not yet"
    try:return datetime.fromisoformat(s).strftime("%d %b %Y, %I:%M %p")
    except ValueError:return s
def open_path(p):
    if os.name=="nt":os.startfile(str(p))
    else:subprocess.Popen(["xdg-open",str(p)])
def system_dark():
    if os.name!="nt":return False
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            return winreg.QueryValueEx(k,"AppsUseLightTheme")[0]==0
    except OSError:return False
def transparency():
    """False when Windows' transparency effects are turned off."""
    if os.name!="nt":return True
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            return winreg.QueryValueEx(k,"EnableTransparency")[0]!=0
    except OSError:return True
def startup(enabled):
    if os.name!="nt":raise RuntimeError("Startup registration is Windows-only.")
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER,r"Software\Microsoft\Windows\CurrentVersion\Run") as k:
        if enabled:
            if getattr(sys,"frozen",False):argv=[sys.executable,"--minimized"]
            else:
                exe=Path(sys.executable)
                win=exe.with_name("pythonw.exe")
                argv=[str(win if win.exists() else exe),str(Path(__file__).resolve()),"--minimized"]
            winreg.SetValueEx(k,"PhotoBridge",0,winreg.REG_SZ,subprocess.list2cmdline(argv))
        else:
            try:winreg.DeleteValue(k,"PhotoBridge")
            except FileNotFoundError:pass
class Bridge:
    def __init__(self):
        self._config=load_config();self._engine=Engine(APP/"library.sqlite3");self._thumbs=Thumbs(self._engine,APP/"thumbs");self._gateway=Gateway(self._engine,APP/"gateway",lambda:self._config["library"],self._thumbs)
        self._stop=threading.Event();self._cancel=threading.Event();self._task="";self._commands=queue.Queue();self._lock=threading.RLock()
        self._busy=False;self._updating=False;self._status="Ready";self._window=None;self._tray=None;self._single=None;self._exit_requested=False
        self._index_status={"count":0,"updated":None,"error":""};self._candidate=None;self._update_status="";self._update_progress=0;self._checking=False;self._worker_thread=threading.Thread(target=self._worker,daemon=True)
    def state(self):
        cfg=dict(self._config);s=self._engine.stats();disk=None
        if cfg["library"]:
            try:
                d=shutil.disk_usage(cfg["library"]);disk={"total":d.total,"used":d.used,"free":d.free}
            except OSError:pass
        return dict(config=cfg,stats=s,disk=disk,busy=self._busy or self._updating,status=self._status,version=RELEASE["version"],system_dark=system_dark(),transparency=transparency(),task=self._task if self._busy else "",last_check=self._engine.last_check(),backups=self._engine.backups(),update_status=self._update_status,build=BUILD,update_candidate=self._candidate,update_progress=self._update_progress,update_checking=self._checking,cameras=self._engine.cameras(),old_backups=self._engine.old_backups(),deleted=self._engine.deleted_count(),gone=len(self._engine.gone),update_installing=self._updating,gateway=self._gateway.status(),shortcuts=dict(self._index_status))
    def _dark(self):return self._config["theme"]=="Dark" or self._config["theme"]=="System" and system_dark()
    def media(self,query="",state=None,offset=0):
        if state not in (None,"queued","held","delivered"):raise ValueError("Invalid filter.")
        return self._engine.list_media(str(query)[:250],state,limit=251,offset=max(0,int(offset)))
    def photos(self,show="all",group=None,query="",offset=0,limit=120):
        limit=max(1,min(500,int(limit)));x=self._engine.photos(show,group,str(query)[:250],limit+1,max(0,int(offset)))
        x["more"]=len(x["files"])>limit;x["files"]=x["files"][:limit];return x
    def choices(self,group=None,offset=0):return self._engine.choices(group,limit=61,offset=max(0,int(offset)))
    def set_camera(self,model,mine):
        if not isinstance(model,str) or not isinstance(mine,bool):raise ValueError("Invalid value.")
        self._engine.set_camera(model,mine)
    def thumbs(self,hashes):
        """Previews for the photos on screen. Empty when no picture can be made."""
        out={}
        for sha in self._hashes(hashes)[:12]:
            raw=self._thumbs.get(sha);out[sha]="data:image/jpeg;base64,"+base64.b64encode(raw).decode() if raw else ""
        return out
    def activity(self):return self._engine.events()
    def gateway_start(self,host):
        self._gateway.start(host)
        self._config["gateway_host"]=host;self._config["gateway_enabled"]=True;save_config(self._config)
    def gateway_stop(self):
        self._gateway.stop()
        self._config["gateway_enabled"]=False;save_config(self._config)
    def gateway_pair(self,role="pixel"):
        import qrcode
        if role=="iphone" and not self._config["library"]:raise ValueError("Choose a master library in Settings first.")
        code=self._gateway.pair_code(role)
        img=qrcode.make(code).convert("RGB");stream=io.BytesIO();img.save(stream,format="PNG")
        return {"code":code,"qr":"data:image/png;base64,"+base64.b64encode(stream.getvalue()).decode()}
    def gateway_revoke(self,device=None):self._gateway.revoke(device)
    def choose_folder(self):
        import webview
        folder=getattr(getattr(webview,"FileDialog",None),"FOLDER",None)
        if folder is None:folder=webview.FOLDER_DIALOG
        result=self._window.create_file_dialog(folder)
        if not result:return ""
        return str(canonical(result[0] if isinstance(result,(tuple,list)) else result))
    def save_folder(self,key,folder):
        if key not in ("source","library"):raise ValueError("Invalid setting.")
        with self._lock:
            if self._busy or self._updating:raise ValueError("Wait until the current operation finishes.")
            p=canonical(folder);other=self._config["library" if key=="source" else "source"]
            if not p.is_dir() or overlap(p,APP) or other and overlap(p,other):raise ValueError("Choose an existing folder separate from the other backup folder and application data.")
            self._config[key]=str(p);save_config(self._config)
    def preference(self,key,value):
        if key=="repository" and (self._updating or self._checking):raise ValueError("Wait for the update to finish before changing the repository.")
        if key=="theme":
            if value not in ("System","Light","Dark"):raise ValueError("Invalid appearance.")
        elif key in ("monitor","startup","shortcuts","awake"):
            if not isinstance(value,bool):raise ValueError("Invalid value.")
            if key=="startup":startup(value)
            if key=="shortcuts" and value and (not self._config["source"] or not self._config["library"]):raise ValueError("Choose separate incoming and master folders first.")
        elif key=="repository":
            value=updater.repository(value) if str(value).strip() else RELEASE.get("repository","")
            self._candidate=None;self._update_status=""
        else:raise ValueError("Unknown preference.")
        with self._lock:self._config[key]=value;save_config(self._config)
    def _submit(self,task,*args):
        with self._lock:
            if self._busy or self._updating:raise ValueError("A backup or update is already running.")
            self._cancel.clear();self._busy=True;self._task=task;self._commands.put((task,args));self._status="Working…"
    def stop_task(self):
        """Stops a scan, import or check between files. Finished files stay archived."""
        if self._busy:self._cancel.set();self._status="Stopping…"
    def _halt(self):return self._stop.is_set() or self._cancel.is_set()
    def scan(self):
        if not self._config["source"] or not self._config["library"]:raise ValueError("Choose both backup folders in Settings first.")
        self._submit("scan",self._config["source"],self._config["library"])
    def import_files(self,path,hold):
        if not self._config["library"]:raise ValueError("Choose a master library in Settings first.")
        lib=self._config["library"];p=canonical(path)
        if not p.is_dir() or overlap(p,lib) or overlap(p,APP) or self._config["source"] and overlap(p,self._config["source"]):raise ValueError("Choose a historical folder separate from the master library, Resilio and app data.")
        self._submit("import",str(p),lib,bool(hold))
    def add_old_backup(self,path):
        if not self._config["library"]:raise ValueError("Choose a master library in Settings first.")
        lib=self._config["library"];p=canonical(path)
        if not p.is_dir() or overlap(p,lib) or overlap(p,APP) or self._config["source"] and overlap(p,self._config["source"]):raise ValueError("Choose a backup folder outside your library, the incoming folder and app data.")
        self._submit("old",str(p),lib)
    def forget_old_backup(self,folder):
        if self._busy:raise ValueError("Wait until the current operation finishes.")
        self._engine.forget_old_backup(str(folder))
    def verify(self):self._submit("verify")
    def set_queue(self,hashes,state):
        self._engine.set_queue(self._hashes(hashes),state)
    def delete(self,hashes):
        if not self._config["library"]:raise ValueError("Choose a master library in Settings first.")
        if self._updating:raise ValueError("Wait until the update finishes.")
        x=self._engine.delete(self._hashes(hashes),self._config["library"],to_bin);self._drop_previews(x["deleted"]);return x
    def answer_gone(self,deleted):self._drop_previews(self._engine.answer_gone(self._config["library"],bool(deleted)))
    def allow_again(self):self._engine.allow_again()
    def _drop_previews(self,hashes):
        for sha in hashes:
            try:self._thumbs.cached(sha).unlink(missing_ok=True)
            except OSError:pass
    def cloud(self,hashes,confirmed):self._engine.set_cloud(self._hashes(hashes),bool(confirmed))
    def _hashes(self,hashes):
        if not isinstance(hashes,list) or len(hashes)>250 or any(not isinstance(x,str) or not re.fullmatch(r"[0-9a-f]{64}",x) for x in hashes):raise ValueError("Invalid file selection.")
        return hashes
    def _entry(self,sha):
        self._hashes([sha])
        with self._engine.db() as c:
            x=c.execute("SELECT * FROM media WHERE sha=?",(sha,)).fetchone()
        if not x:raise ValueError("File is not indexed.")
        return dict(x)
    def detail(self,sha):
        x=self._entry(sha);x["thumbnail"]=""
        if x["kind"]=="Photo":
            try:
                from PIL import Image,ImageOps
                with Image.open(x["path"]) as im:
                    im.draft("RGB",(1800,1800));im=ImageOps.exif_transpose(im);im.thumbnail((1500,1500));buf=io.BytesIO();im.convert("RGB").save(buf,format="JPEG",quality=85);x["thumbnail"]="data:image/jpeg;base64,"+base64.b64encode(buf.getvalue()).decode()
            except Exception:pass
        return x
    def open_location(self,kind,sha=None):
        if kind=="master":p=self._config["library"]
        elif kind=="data":p=APP
        elif kind in ("file","parent"):
            p=Path(self._entry(sha)["path"])
            if kind=="parent":p=p.parent
        else:raise ValueError("Unknown location.")
        if not p or not Path(p).exists():raise ValueError("The path is not available.")
        open_path(p)
    def check_update(self):
        with self._lock:
            if self._updating or self._checking:raise ValueError("An update check or installation is already running.")
            repo=self._config.get("repository") or RELEASE.get("repository","")
            if not repo:raise ValueError("Set your public GitHub repository first.")
            self._checking=True;self._update_status="Checking GitHub…"
        try:
            candidate=updater.check(repo,BUILD)
            with self._lock:
                if repo!=(self._config.get("repository") or RELEASE.get("repository","")):raise ValueError("Repository changed during check.")
                self._candidate=candidate
                self._update_status=f"Update available · build-{candidate['build']}" if candidate else "You’re up to date (no newer compatible Windows build)."
            return candidate
        except Exception as e:
            self._candidate=None;self._update_status="Update check failed: "+str(e);raise
        finally:
            with self._lock:self._checking=False
    def _auto_update_check(self):
        if self._stop.is_set():return
        try:self.check_update()
        except Exception as e:self._engine.log("Automatic update check: "+str(e),"Warning")
    def install_update(self):
        with self._lock:
            if self._busy or self._updating or self._checking:raise ValueError("Wait for the current operation to finish.")
            if not self._candidate:raise ValueError("Check for updates first.")
            candidate=dict(self._candidate);self._updating=True;self._update_progress=0
            self._update_status="Verifying latest release…"
        stage=None
        try:
            repo=self._config.get("repository") or RELEASE["repository"]
            latest=updater.check(repo,BUILD)
            if not latest or latest!=candidate:raise ValueError("Release changed. Check for updates again.")
            def progress(n,total):
                self._update_progress=n/total;self._update_status=f"Downloading installer · {n*100//total}%"
            stage,installer=updater.download(latest,repo,progress)
            self._engine.backup(f"before-build-{latest['build']}")
            self._update_status="Installer verified. Closing Sandook for the update…"
            updater.launch_install(stage,installer,ROOT/"apply_update.ps1",latest["build"],latest["digest"])
            timer=threading.Timer(0.8,self._quit);timer.daemon=True;timer.start()
            return True
        except Exception as e:
            if stage:shutil.rmtree(stage,ignore_errors=True)
            self._updating=False;self._update_status="Update failed: "+str(e);self._update_progress=0
            raise
    def _watch(self):
        """Keeps the server reachable and, if asked, the PC awake. Separate from long scans."""
        awake=False
        while not self._stop.wait(15):
            try:self._engine.check_origins(stop=self._stop.is_set)
            except Exception as exc:self._engine.log_once("origins","Checking where files came from: "+str(exc),"Warning")
            enabled=self._config.get("gateway_enabled") and self._config.get("gateway_host")
            if enabled and not self._updating:
                try:self._gateway.watch(self._config["gateway_host"])
                except Exception as exc:self._engine.log_once("gateway","Server could not start: "+str(exc))
            want=bool(enabled and self._config.get("awake"))
            if os.name=="nt" and want!=awake:
                import ctypes
                # ES_CONTINUOUS, plus ES_SYSTEM_REQUIRED while wanted. The screen may still turn off.
                ctypes.windll.kernel32.SetThreadExecutionState(ctypes.c_uint(0x80000001 if want else 0x80000000))
            awake=want
    def _follow(self):
        """Keeps the app in step with what the owner deletes, moves or restores in the library folder."""
        while not self._stop.wait(4 if self._engine._gone and not self._engine.gone else 10):
            if self._updating or not self._config["library"]:continue
            try:self._drop_previews(self._engine.notice_removed(self._config["library"]))
            except Exception as exc:self._engine.log_once("follow","Following the library folder: "+str(exc),"Warning")
    def _previews(self):
        """Fills in missing previews quietly, a little at a time, and only while nothing else is running."""
        while not self._stop.wait(30):
            try:
                for sha in self._thumbs.missing():
                    if self._stop.wait(.15) or self._busy or self._updating:break
                    self._thumbs.get(sha)
            except Exception as exc:self._engine.log_once("previews","Previews: "+str(exc),"Warning")
    def _maintain(self):
        self._engine.backup()
        if self._config["library"] and Path(self._config["library"]).is_dir():
            self._engine.recheck_errors(self._stop.is_set);self._engine.clean_parts(self._config["library"])
    def _worker(self):
        due=0;maintain=0
        while not self._stop.is_set():
            try:task,args=self._commands.get(timeout=1)
            except queue.Empty:
                with self._lock:
                    cfg=dict(self._config)
                    if self._busy or self._updating or time.monotonic()<due or not cfg["monitor"] or not cfg["source"] or not cfg["library"]:continue
                    due=time.monotonic()+15
                    if time.monotonic()>=maintain:
                        maintain=time.monotonic()+600
                        try:self._maintain()
                        except Exception as exc:self._engine.log_once("maintain","Maintenance: "+str(exc),"Warning")
                    if not Path(cfg["source"]).is_dir() or not Path(cfg["library"]).is_dir():
                        self._status="Waiting for backup folders";continue
                    self._cancel.clear();self._busy=True;self._task="auto";task,args="auto",(cfg["source"],cfg["library"])
            try:
                self._status="Scanning…" if task!="verify" else "Verifying…"
                progress=lambda text:setattr(self,"_status",text)
                if task=="verify":
                    ok,bad=self._engine.verify(progress,self._halt);self._status=f"Verification: {ok} passed, {bad} failed."
                elif task=="old":
                    n,bad=self._engine.add_old_backup(args[0],args[1],progress,self._halt);self._status=f"Old backup: {n} files recognised"+(f", {bad} errors" if bad else "")+"."
                else:
                    src,lib=args[:2]
                    result=self._engine.scan(src,lib,"Import" if task=="import" else "Shortcuts" if self._config["shortcuts"] else "Resilio",bool(args[2]) if task=="import" else False,0 if task=="import" else 30,progress,self._halt)
                    if task!="import" and self._config["shortcuts"]:
                        managed=self._engine.scan_shortcuts(src,lib,progress,self._halt)
                        for k in result:result[k]+=managed[k]
                    self._status=f"{result['added']} new · {result['duplicate']} duplicates · {result['waiting']} waiting · {result['errors']} errors"+(f" · {result['mismatch']} not matching, see Activity" if result['mismatch'] else "")+(f" · {result['repaired']} repaired" if result['repaired'] else "")
                if self._config["shortcuts"] and self._config["source"] and not self._halt():
                    try:
                        n=self._engine.export_index(self._config["source"],progress,self._halt)
                        self._index_status={"count":n,"updated":datetime.now().astimezone().isoformat(timespec="seconds"),"error":""}
                    except Exception as exc:
                        self._index_status={"count":0,"updated":None,"error":str(exc)}
                        self._engine.log("Shortcuts index: "+str(exc),"Error")
                if self._cancel.is_set():self._status="Stopped"
            except Exception as exc:
                self._engine.log(f"{task}: {exc}","Error");self._status="Error: "+str(exc)
            finally:
                with self._lock:self._busy=False
    def _start_tray(self):
        if os.name!="nt":return
        try:
            import pystray
            from PIL import Image
            self._tray=pystray.Icon("PhotoBridge",Image.open(ASSETS/"icon-small.png"),"Sandook",menu=pystray.Menu(
                pystray.MenuItem("Open Sandook",lambda *_:self._open(),default=True),
                pystray.MenuItem("Check for photos now",lambda *_:self._tray_scan()),
                pystray.MenuItem("Exit",lambda *_:self._quit())))
            threading.Thread(target=self._tray.run,daemon=True).start()
        except Exception:self._tray=None
    def _open(self):
        try:to_front(self._window)
        except Exception as exc:self._engine.log_once("open","Opening the window: "+str(exc),"Warning")
    def _listen(self):
        """Opens the window when Sandook is started again from the desktop or the Start menu."""
        while not self._stop.is_set():
            if self._single.wait() and not self._stop.is_set():self._open()
    def _tray_scan(self):
        try:self.scan()
        except Exception as exc:self._status=str(exc)
    def _closing(self):
        if self._exit_requested:return True
        if self._tray:self._window.hide();return False
        self._stop.set();return True
    def _quit(self):
        self._exit_requested=True;self._stop.set();self._gateway.stop()
        if self._tray:self._tray.stop()
        if self._window:self._window.destroy()
    def _start(self):
        self._engine.log("Sandook started.")
        self._worker_thread.start();self._start_tray()
        timer=threading.Timer(20,self._auto_update_check);timer.daemon=True;timer.start()
        if self._config.get("gateway_enabled") and self._config.get("gateway_host"):
            try:self._gateway.watch(self._config["gateway_host"])
            except Exception as exc:self._engine.log_once("gateway","Server could not start: "+str(exc))
        threading.Thread(target=self._watch,daemon=True,name="PhotoBridge watch").start()
        threading.Thread(target=self._follow,daemon=True,name="PhotoBridge library").start()
        threading.Thread(target=self._previews,daemon=True,name="PhotoBridge previews").start()
        if "--minimized" in sys.argv and self._tray:self._window.hide()
        if self._single:threading.Thread(target=self._listen,daemon=True,name="PhotoBridge open").start()

def self_test():
    """Run by the release build on the packaged app, so a broken bundle is never published."""
    import tempfile,webview,qrcode,zeroconf,pillow_heif
    from PIL import Image
    from core import file_date,HEIF
    from origin import read_origin
    if not HEIF:raise RuntimeError("HEIC support missing")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        d=Path(d);im=Image.new("RGB",(320,320),"green");ex=Image.Exif();ex[306]="2020:02:03 04:05:06";ex[271]="Apple";ex[272]="iPhone Test"
        pillow_heif.from_pillow(im).save(d/"a.heic",exif=ex.tobytes())
        if file_date(d/"a.heic")[0].year!=2020:raise RuntimeError("HEIC date failed")
        if read_origin(d/"a.heic","Photo")!=("camera","iPhone Test"):raise RuntimeError("HEIC camera failed")
        (d/"in").mkdir();(d/"in"/"IMG_1.HEIC").write_bytes((d/"a.heic").read_bytes())
        e=Engine(d/"t.sqlite3");e.scan(d/"in",d/"lib",settle=0)
        if not (d/"lib"/"2020"/"02"/"IMG_1.HEIC").is_file():raise RuntimeError("Archive failed")
        sha=e.photos()["files"][0]["sha"]
        if not Thumbs(e,d/"thumbs").get(sha):raise RuntimeError("HEIC preview failed")
        g=Gateway(e,d/"id",lambda:str(d/"lib"));g.start("127.0.0.1",0,test=True);g.pair_code("iphone");g.stop();e.backup()
    render_html(ROOT)

def main():
    if "--self-test" in sys.argv:
        try:self_test()
        except BaseException as exc:
            import traceback
            (Path(os.getenv("TEMP","/tmp"))/"PhotoBridge-self-test.log").write_text(traceback.format_exc(),encoding="utf-8");sys.exit(1)
        sys.exit(0)
    import webview
    single=None
    if os.name=="nt":
        single=Single(show="--minimized" not in sys.argv)
        if not single.first:
            if not single.answered:
                import ctypes
                ctypes.windll.user32.MessageBoxW(None,"Sandook is already running. Open it from its icon near the clock.","Sandook",0)
            return
    app=Bridge();app._single=single
    # A strictly self-contained local document; no remote site gets access to the Python bridge.
    app._window=webview.create_window("Sandook",html=render_html(ROOT),js_api=app,width=1110,height=760,min_size=(850,600),background_color="#121110" if app._dark() else "#FFFFFF",text_select=True)
    app._window.events.closing+=app._closing
    try:webview.start(app._start,gui="edgechromium" if os.name=="nt" else None,debug=False,private_mode=True)
    finally:
        app._stop.set();app._gateway.stop()
        if app._tray:app._tray.stop()
        # The listening thread may still be using the handles; Windows closes them when the program ends.
if __name__=="__main__":main()
