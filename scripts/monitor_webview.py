"""Host the bundled workspace inside Tk on Windows, on its STA event thread.

Only the WebView2 SDK loader is shipped. The system runtime supplies the
browser. Method slots below follow the base (unversioned) interfaces in
WebView2.h, including the three IUnknown methods.
"""
import ctypes as c
from ctypes import wintypes as w
from pathlib import Path
import sysconfig
import uuid


PTR = c.c_void_p
HR = c.c_long
UNKNOWN = uuid.UUID("00000000-0000-0000-c000-000000000046").bytes_le
ENVIRONMENT_CREATED = "4e8a3389-c9d8-4bd2-b6b5-124fee6cc14d"
CONTROLLER_CREATED = "6c4819f3-c9b7-4260-8127-c9f5bde7f68c"
NAVIGATING = "9adbe429-f36d-432b-9ddc-f8881fbd76e3"
NAVIGATED = "d33a35bf-1c49-4f98-93ab-006e0533fe1c"


def check(result):
    if result < 0:
        raise OSError(f"WebView2 failed with HRESULT 0x{result & 0xffffffff:08x}")


def call(obj, slot, types=(), *args):
    table = c.cast(obj, c.POINTER(c.POINTER(PTR))).contents
    method = c.WINFUNCTYPE(HR, PTR, *types)(table[slot])
    check(method(obj, *args))


class Handler:
    """Keep the callback and its COM vtable alive for the controller's lifetime."""
    def __init__(self, iid, callback, failure, *, event=False):
        self.iid = uuid.UUID(iid).bytes_le
        self.refs = 1

        def query(this, requested, out):
            if c.string_at(requested, 16) not in (self.iid, UNKNOWN):
                out[0] = None
                return -2147467262  # E_NOINTERFACE
            out[0] = this
            add_ref(this)
            return 0

        def add_ref(this):
            self.refs += 1
            return self.refs

        def release(this):
            self.refs -= 1
            return self.refs

        def invoke(this, sender_or_result, value):
            try:
                if not event:
                    check(sender_or_result)
                if not value:
                    raise OSError("WebView2 returned no interface")
                callback(value)
            except Exception as error:
                failure(error)
            return 0

        self.methods = (
            c.WINFUNCTYPE(HR, PTR, PTR, c.POINTER(PTR))(query),
            c.WINFUNCTYPE(w.ULONG, PTR)(add_ref),
            c.WINFUNCTYPE(w.ULONG, PTR)(release),
            c.WINFUNCTYPE(HR, PTR, PTR if event else HR, PTR)(invoke),
        )
        self.table = (PTR * 4)(*[c.cast(fn, PTR) for fn in self.methods])
        self.interface = c.pointer(c.cast(self.table, PTR))


class WebView:
    def __init__(self, root, url, profile, loaded, failed):
        self.root, self.url = root, url
        self.loaded, self.failed = loaded, failed
        self.handlers = []
        # COM callbacks run inside Tk's native message dispatch. Re-entering
        # Tcl there can corrupt _tkinter's saved Python thread state. Hand
        # results back to the regular Tk timer instead.
        self.pending = []
        self.controller = self.view = None
        self.closed = False
        self.hwnd = root.winfo_id()
        arch = {"win32": "x86", "win-amd64": "x64", "win-arm64": "arm64"}[sysconfig.get_platform()]
        path = Path(__file__).resolve().parents[1] / "vendor" / "webview2" / arch / "WebView2Loader.dll"
        self.loader = c.WinDLL(str(path))
        create = self.loader.CreateCoreWebView2EnvironmentWithOptions
        create.argtypes = (w.LPCWSTR, w.LPCWSTR, PTR, PTR)
        create.restype = HR
        check(c.windll.ole32.CoInitializeEx(None, 2))  # COINIT_APARTMENTTHREADED
        try:
            check(create(None, str(profile), None, self.handler(ENVIRONMENT_CREATED, self.environment)))
            root.after(80, self.dispatch)
        except Exception:
            c.windll.ole32.CoUninitialize()
            raise

    def dispatch(self):
        while self.pending and not self.closed:
            callback, args = self.pending.pop(0)
            callback(*args)
        if not self.closed:
            self.root.after(150, self.dispatch)

    def handler(self, iid, callback, *, event=False):
        def notify(value):
            if not self.closed:
                callback(value)

        def fail(error):
            if not self.closed:
                self.pending.append((self.failed, (str(error),)))

        handler = Handler(iid, notify, fail, event=event)
        self.handlers.append(handler)
        return handler.interface

    def environment(self, env):
        call(env, 3, (w.HWND, PTR), self.hwnd, self.handler(CONTROLLER_CREATED, self.attach))

    def attach(self, controller):
        call(controller, 1)  # AddRef on the borrowed controller
        self.controller = controller
        view = PTR()
        call(controller, 25, (PTR,), c.byref(view))  # get_CoreWebView2
        self.view = view
        settings = PTR()
        call(view, 3, (PTR,), c.byref(settings))
        try:
            # No host objects, developer tools, context menus, status bar,
            # script dialogs, built-in zoom, web messages or error pages.
            for slot in (6, 8, 10, 12, 14, 16, 18, 20):
                call(settings, slot, (w.BOOL,), False)
        finally:
            call(settings, 2)
        for slot, iid, fn in [(7, NAVIGATING, self.navigating), (15, NAVIGATED, self.navigated)]:
            cookie = c.c_longlong()
            call(view, slot, (PTR, PTR), self.handler(iid, fn, event=True), c.byref(cookie))
        self.resize()
        call(controller, 4, (w.BOOL,), True)
        call(view, 5, (w.LPCWSTR,), self.url)

    def navigating(self, args):
        uri = PTR()
        call(args, 3, (PTR,), c.byref(uri))
        try:
            if c.wstring_at(uri) != self.url:
                call(args, 8, (w.BOOL,), True)
        finally:
            c.windll.ole32.CoTaskMemFree(uri)

    def navigated(self, args):
        success = w.BOOL()
        call(args, 3, (PTR,), c.byref(success))
        if not success.value:
            raise OSError("The local monitor page did not load")
        self.pending.append((self.loaded, ()))

    def resize(self):
        if self.controller:
            bounds = w.RECT()
            c.windll.user32.GetClientRect(w.HWND(self.hwnd), c.byref(bounds))
            call(self.controller, 6, (w.RECT,), bounds)
            call(self.controller, 23)  # NotifyParentWindowPositionChanged

    def visible(self, show):
        if self.controller:
            call(self.controller, 4, (w.BOOL,), show)

    def close(self):
        if self.closed:
            return
        self.closed = True
        if self.controller:
            try:
                call(self.controller, 24)  # Close
            except OSError:
                pass  # The runtime may already have exited.
            if self.view:
                call(self.view, 2)
            call(self.controller, 2)
            self.controller = self.view = None
        c.windll.ole32.CoUninitialize()
