"""One running Sandook on Windows. Starting it again brings the running window to the front."""
import ctypes,os
EXISTS=183
def _kernel():
    k=ctypes.WinDLL("kernel32",use_last_error=True);h=ctypes.c_void_p
    k.CreateMutexW.restype=k.CreateEventW.restype=h
    k.CreateMutexW.argtypes=[h,ctypes.c_int,ctypes.c_wchar_p];k.CreateEventW.argtypes=[h,ctypes.c_int,ctypes.c_int,ctypes.c_wchar_p]
    k.SetEvent.argtypes=k.CloseHandle.argtypes=[h];k.WaitForSingleObject.argtypes=[h,ctypes.c_uint32]
    return k
class Single:
    """first: this is the only copy. answered: the running copy was asked to open its window."""
    def __init__(self,show=True,name="PhotoBridgeDesktopV1"):
        self.k=k=_kernel();self.answered=False
        # The event comes first, so whoever finds the mutex taken can also reach the copy that holds it.
        self.event=k.CreateEventW(None,0,0,f"Local\\{name}Show");known=ctypes.get_last_error()==EXISTS
        self.mutex=k.CreateMutexW(None,0,f"Local\\{name}");self.first=ctypes.get_last_error()!=EXISTS
        if not self.first:
            if show and known:
                # Windows lets only the program the owner just clicked take the front. Pass that right on.
                ctypes.windll.user32.AllowSetForegroundWindow(ctypes.c_uint32(0xFFFFFFFF))
                k.SetEvent(self.event)
            self.answered=known or not show
            self.close()
    def wait(self,seconds=1):return self.k.WaitForSingleObject(self.event,int(seconds*1000))==0
    def close(self):
        for h in (self.event,self.mutex):
            if h:self.k.CloseHandle(h)
        self.event=self.mutex=None
def to_front(window):
    """Show a hidden or minimised window above the others. A maximised one stays maximised."""
    window.show()
    if os.name!="nt":return
    u=ctypes.windll.user32;h=ctypes.c_void_p(window.native.Handle.ToInt64())
    if u.IsIconic(h):u.ShowWindow(h,9)
    u.SetForegroundWindow(h)
