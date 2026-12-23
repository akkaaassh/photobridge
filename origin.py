"""Where a photo or video came from, read from the file itself. Reads only; anything unclear is 'other'."""
from __future__ import annotations
import os

CAMERA,SCREENSHOT,OTHER,LIVE="camera","screenshot","other","live"
MAKE,MODEL,EXIF_IFD,COMMENT=271,272,34665,37510

def heif_support():
    try:
        import pillow_heif
        pillow_heif.register_heif_opener();return True
    except Exception:return False
HEIF=heif_support()

def _text(v):
    if isinstance(v,bytes):v=v.decode("utf-8","replace")
    return " ".join(str(v or "").replace("\x00"," ").split())[:80]

def _photo(p):
    from PIL import Image
    try:
        with Image.open(p) as im:
            ex=im.getexif();sub=ex.get_ifd(EXIF_IFD)
            make,model,comment=ex.get(MAKE),ex.get(MODEL),sub.get(COMMENT)
    except Exception:
        # RAW files Pillow cannot decode are still TIFF containers with readable tags.
        from PIL import TiffImagePlugin
        with open(p,"rb") as f:
            head=f.read(8)
            if head[:4] not in (b"II*\0",b"MM\0*"):return OTHER,""
            ifd=TiffImagePlugin.ImageFileDirectory_v2(head);f.seek(ifd.next);ifd.load(f)
            make,model,comment=ifd.get(MAKE),ifd.get(MODEL),None
    if "screenshot" in _text(comment).casefold():return SCREENSHOT,""
    make,model=_text(make),_text(model)
    return (CAMERA,model) if make and model else (OTHER,"")

def _boxes(data,start=0,end=None):
    end=len(data) if end is None else end
    while start+8<=end:
        size=int.from_bytes(data[start:start+4],"big");kind=data[start+4:start+8];skip=8
        if size==1:size=int.from_bytes(data[start+8:start+16],"big");skip=16
        elif size==0:size=end-start
        if size<skip or start+size>end:return
        yield kind,start+skip,start+size
        start+=size

def moov(p):
    """The movie header of a QuickTime/MP4 file, without reading the video itself."""
    with open(p,"rb") as f:
        end=os.fstat(f.fileno()).st_size;pos=0
        while pos+8<=end:
            f.seek(pos);head=f.read(16)
            if len(head)<8:return None
            size=int.from_bytes(head[:4],"big");kind=head[4:8];skip=8
            if size==1:size=int.from_bytes(head[8:16],"big");skip=16
            elif size==0:size=end-pos
            if size<skip:return None
            if kind==b"moov":
                f.seek(pos+skip);return f.read(min(size-skip,64*1024*1024))
            pos+=size
    return None

def _tags(data):
    """Movie-level metadata only: Apple's 'mdta' keys, and the older 'udta' entries."""
    found={}
    for kind,a,b in _boxes(data):
        if kind==b"udta":
            for k,x,y in _boxes(data,a,b):
                if k in (b"\xa9mak",b"\xa9mod"):found["make" if k==b"\xa9mak" else "model"]=_text(data[x+4:y])
        if kind!=b"meta":continue
        if data[a+4:a+8]!=b"hdlr":a+=4
        keys=[];values={}
        for k,x,y in _boxes(data,a,b):
            if k==b"keys":keys=[data[i:j] for _,i,j in _boxes(data,x+8,y)]
            elif k==b"ilst":
                for index,i,j in _boxes(data,x,y):
                    for d,m,n in _boxes(data,i,j):
                        if d==b"data":values[int.from_bytes(index,"big")]=data[m+8:n]
        for n,key in enumerate(keys,1):
            if key in (b"com.apple.quicktime.make",b"com.apple.quicktime.model",b"com.android.manufacturer",b"com.android.model") and n in values:
                found["model" if key.endswith(b"model") else "make"]=_text(values[n])
    return found

def _video(p):
    tags=_tags(moov(p) or b"")
    return (CAMERA,tags["model"]) if tags.get("make") and tags.get("model") else (OTHER,"")

def read_origin(p,kind):
    """(origin, camera model). An unreadable file raises OSError; one without camera details is 'other'."""
    with open(p,"rb"):pass
    try:return _video(p) if kind=="Video" else _photo(p) if kind=="Photo" else (OTHER,"")
    except Exception:return OTHER,""
