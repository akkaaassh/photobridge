"""PhotoBridge build-number installer updater. HTTPS release assets, verified digest, no auto-install."""
from __future__ import annotations
import hashlib,json,os,re,shutil,subprocess,sys,tempfile,urllib.request,urllib.parse,urllib.error
from pathlib import Path
REPO_RE=re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100}$")
TAG_RE=re.compile(r"^build-([1-9][0-9]{0,9})$")
MIN_SIZE=100*1024
MAX_SIZE=1_000_000_000
ASSET_HOSTS=frozenset({"github.com","objects.githubusercontent.com","release-assets.githubusercontent.com"})
API_HOSTS=frozenset({"api.github.com"})
def repository(value):
    value=value.strip().removeprefix("https://github.com/").rstrip("/").removesuffix(".git")
    if not REPO_RE.fullmatch(value) or value.split("/")[1] in (".",".."):raise ValueError("Enter a GitHub repository as owner/repository.")
    return value.lower()
def validate_url(url,hosts):
    u=urllib.parse.urlsplit(url)
    if u.scheme!="https" or u.hostname not in hosts or u.username is not None or u.password is not None or u.port not in (None,443) or u.fragment or any(ord(c)<32 for c in url):raise ValueError("Untrusted HTTPS update URL")
    return u
class RedirectGuard(urllib.request.HTTPRedirectHandler):
    def __init__(self,hosts):self.hosts=hosts
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        validate_url(newurl,self.hosts)
        return super().redirect_request(req,fp,code,msg,headers,newurl)
def request(url,hosts=API_HOSTS):
    validate_url(url,hosts)
    opener=urllib.request.build_opener(RedirectGuard(hosts))
    return opener.open(urllib.request.Request(url,headers={"User-Agent":"PhotoBridge-Windows-Updater","Accept":"application/vnd.github+json" if hosts==API_HOSTS else "application/octet-stream"}),timeout=40)
def release_candidate(rel,repo,current):
    repo=repository(repo)
    if not isinstance(rel,dict) or rel.get("draft") or rel.get("prerelease"):return None
    match=TAG_RE.fullmatch(str(rel.get("tag_name","")))
    if not match:return None
    build=int(match.group(1))
    if build<=int(current):return None
    tag=f"build-{build}";name=f"PhotoBridge-Windows-Setup-{tag}.exe"
    result=[]
    for a in rel.get("assets",[]):
        expected=f"https://github.com/{repo}/releases/download/{tag}/{name}"
        url=a.get("browser_download_url","")
        digest=a.get("digest") or ""
        size=a.get("size")
        if a.get("name")!=name or not isinstance(url,str) or url.lower()!=expected.lower():continue
        if type(size)!=int or not MIN_SIZE<=size<=MAX_SIZE or not re.fullmatch(r"sha256:[a-fA-F0-9]{64}",digest):continue
        validate_url(url,ASSET_HOSTS)
        result.append(dict(build=build,version=f"build-{build}",tag=tag,url=url,digest=digest[7:].lower(),size=size,notes=str(rel.get("body") or "")[:12000]))
    if len(result)!=1:raise ValueError("New build has no unique verified PhotoBridge installer. Wait for GitHub to finish publishing.")
    return result[0]
def read_json(response):
    raw=response.read(4*1024*1024+1)
    if len(raw)>4*1024*1024:raise ValueError("Release response too large")
    return json.loads(raw)
def check(repo,current):
    repo=repository(repo)
    try:
        with request(f"https://api.github.com/repos/{repo}/releases/latest") as response:
            validate_url(response.geturl(),API_HOSTS);rel=read_json(response)
    except urllib.error.HTTPError as e:
        if e.code==404:raise ValueError("No public GitHub release found. Publish the first Windows build.") from e
        raise
    if not isinstance(rel,dict):raise ValueError("Invalid GitHub release response")
    if TAG_RE.fullmatch(str(rel.get("tag_name",""))):return release_candidate(rel,repo,current)
    # Older Android releases may have been marked latest before this change.
    with request(f"https://api.github.com/repos/{repo}/releases?per_page=100") as response:
        validate_url(response.geturl(),API_HOSTS);rels=read_json(response)
    if not isinstance(rels,list):raise ValueError("Invalid GitHub releases response")
    windows=[r for r in rels if isinstance(r,dict) and TAG_RE.fullmatch(str(r.get("tag_name",""))) and not r.get("draft") and not r.get("prerelease")]
    if not windows:return None
    latest=max(windows,key=lambda r:int(TAG_RE.fullmatch(r["tag_name"]).group(1)))
    return release_candidate(latest,repo,current)
def download(candidate,repo,progress,base=None):
    repo=repository(repo);base=Path(base or tempfile.gettempdir());base.mkdir(parents=True,exist_ok=True)
    expected=f"https://github.com/{repo}/releases/download/build-{candidate['build']}/PhotoBridge-Windows-Setup-build-{candidate['build']}.exe"
    if candidate["url"].lower()!=expected.lower() or not MIN_SIZE<=candidate["size"]<=MAX_SIZE or not re.fullmatch("[a-f0-9]{64}",candidate["digest"]):raise ValueError("Invalid installer identity")
    stage=Path(tempfile.mkdtemp(prefix="PhotoBridge-update-",dir=base));path=stage/"PhotoBridge-Setup.exe"
    try:
        n=0;h=hashlib.sha256()
        with request(candidate["url"],ASSET_HOSTS) as response,path.open("xb") as out:
            validate_url(response.geturl(),ASSET_HOSTS)
            while True:
                chunk=response.read(1024*1024)
                if not chunk:break
                n+=len(chunk)
                if n>candidate["size"]:raise ValueError("Unexpected installer size")
                h.update(chunk);out.write(chunk);progress(n,candidate["size"])
            out.flush();os.fsync(out.fileno())
        if n!=candidate["size"] or n<MIN_SIZE or h.hexdigest()!=candidate["digest"]:raise ValueError("Installer integrity check failed")
        with path.open("rb") as f:
            if f.read(2)!=b"MZ":raise ValueError("Downloaded file is not a Windows executable")
        return stage,path
    except Exception:
        shutil.rmtree(stage,ignore_errors=True);raise
def launch_install(stage,installer,helper,build,digest):
    if os.name!="nt" or not getattr(sys,"frozen",False):raise RuntimeError("Install updates from the packaged Windows application.")
    current=Path(sys.executable).resolve()
    expected=Path(os.environ["LOCALAPPDATA"])/"Programs"/"PhotoBridge"/"PhotoBridge.exe"
    if current!=expected.resolve():raise RuntimeError("Install PhotoBridge in its standard user folder first.")
    script=Path(stage)/"apply_update.ps1";shutil.copyfile(helper,script)
    subprocess.Popen(["powershell.exe","-NoProfile","-NonInteractive","-WindowStyle","Hidden","-ExecutionPolicy","Bypass","-File",str(script),"-WaitPid",str(os.getpid()),"-Installer",str(installer),"-TargetBuild",str(build),"-Digest",digest],cwd=str(stage),creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0)|getattr(subprocess,"CREATE_NEW_PROCESS_GROUP",0),stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,close_fds=True)
