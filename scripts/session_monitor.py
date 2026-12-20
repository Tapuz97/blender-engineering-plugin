"""Display Blender session activity and an optional evaluated mesh preview."""
import argparse
import json
import os
from pathlib import Path
import sys
import time
import tkinter as tk
from tkinter import font as tkfont, ttk

from headless_session import cleanup_stopped_monitor, file_lock, process_alive, read_json, read_session, write_json
from monitor_shutdown import MonitorShutdown
from worker_log import read_terminal_log


ASSETS = Path(__file__).resolve().parents[1] / "assets"
PALETTES = {
    "light": dict(header="#fafafa", terminal="#ffffff", preview="#eef2f5", line="#d9dcde",
                  ink="#202327", secondary="#495158", hover="#e7e9eb", focus="#9d4b1b"),
    "dark": dict(header="#202123", terminal="#18191a", preview="#202427", line="#36383a",
                 ink="#e5e6e7", secondary="#bcc1c5", hover="#343638", focus="#e5a072"),
}


def system_theme(root):
    if os.name == "nt":
        import winreg
        key = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as prefs:
                return "light" if winreg.QueryValueEx(prefs, "AppsUseLightTheme")[0] else "dark"
        except OSError:
            pass
    r, g, b = root.winfo_rgb("SystemWindow" if os.name == "nt" else root.cget("background"))
    return "light" if (r + g + b) / 3 >= 32768 else "dark"


def native_title_theme(root, dark):
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        enabled = wintypes.BOOL(dark)
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
        ctypes.windll.dwmapi.DwmSetWindowAttribute(wintypes.HWND(hwnd), 20,
                                                   ctypes.byref(enabled), ctypes.sizeof(enabled))


class Monitor:
    def __init__(self, root, directory, token, pid, port, *, interactive=False):
        self.root = root
        self.interactive = interactive
        self.directory, self.token, self.pid = directory, token, pid
        self.show_preview = not self.path("preview-hidden").exists()
        self.theme = system_theme(root)
        self.follow_system = True
        self.theme_checked = time.monotonic()
        self.closed = False
        self.last_log = ""
        self.last_stamp = None
        self.original = self.scaled = self.scale = None
        self.layout_signature = None
        self.view = self.browser = None
        self.port = port
        self.fallback = self.loaded = False

        root.title("Blender Engineering")
        if os.name == "nt":
            icon_path = str(ASSETS / "monitor-icon.ico")
            root.iconbitmap(default=icon_path)
            # Set this window explicitly so Windows uses the dedicated small frame.
            root.iconbitmap(icon_path)
        else:
            self.brand = tk.PhotoImage(file=str(ASSETS / "monitor-icon.png"))
            root.iconphoto(True, self.brand)
        self.shutdown = MonitorShutdown(root, directory, token, pid, self.close, interactive=interactive)
        root.protocol("WM_DELETE_WINDOW", self.shutdown.request)
        root.geometry(f"{min(1100, root.winfo_screenwidth() - 32)}x{min(680, root.winfo_screenheight() - 80)}")
        root.minsize(320, 240)
        root.configure(bg=PALETTES[self.theme]["header"])
        root.update_idletasks()
        native_title_theme(root, self.theme == "dark")
        root.bind("<Configure>", self.on_resize)
        root.bind("<Map>", self.visibility)
        root.bind("<Unmap>", self.visibility)
        root.after_idle(self.start)
        self.poll()

    def start(self):
        if self.closed:
            return
        try:
            if os.name != "nt" or not read_json(self.path("ready")).get("workspace_protocol"):
                self.use_fallback("This worker has no 3D workspace.")
                return
            from workspace_app import HTML, MonitorWorkspace
            from workspace_browser import Browser
            from monitor_webview import WebView
            if not HTML.is_file():
                raise OSError("Missing workspace bundle")
            data = MonitorWorkspace(self.directory, self.token, self.pid, self.port, self.interactive)
            self.browser = Browser(data, HTML)
            url = self.browser.start() + ("#monitor" if self.show_preview else "#logs")
            self.view = WebView(self.root, url, self.directory.parent / "monitor-webview",
                                self.ready, self.use_fallback)
        except (OSError, ImportError, ValueError, KeyError, AttributeError) as error:
            self.use_fallback(str(error))
            return
        self.root.after(9500, lambda: self.use_fallback("WebView2 startup timed out") if not self.loaded else None)

    def ready(self):
        if not self.closed and not self.fallback:
            self.loaded = True
            write_json(self.path("monitor-ready"), {"pid": os.getpid(), "renderer": "webview2"})

    def visibility(self, event):
        if self.view and event.widget is self.root:
            self.view.visible(event.type == tk.EventType.Map)

    def dispose_view(self):
        if self.view:
            self.view.close()
            self.view = None
        if self.browser:
            self.browser.close()
            self.browser = None

    def use_fallback(self, reason):
        """Keep the logs and static preview available without a working WebView2 runtime."""
        if self.closed or self.fallback:
            return
        self.dispose_view()
        self.fallback = True
        root = self.root
        self.logs_pane, self.log_bar, self.log_title = self.pane("Verbose logs")
        families = set(tkfont.families(root))
        log_font = next((f for f in ("Cascadia Mono", "Consolas") if f in families), None)
        self.log = tk.Text(self.logs_pane, width=1, height=1, font=(log_font, 10) if log_font else "TkFixedFont",
                           borderwidth=0, highlightthickness=0, padx=16, pady=12,
                           spacing1=2, spacing3=2, wrap="word", state="disabled", takefocus=True)
        self.log.grid(row=1, column=0, sticky="nsew")
        self.style = ttk.Style(root)
        self.style.theme_use("clam")
        self.scroll = ttk.Scrollbar(self.logs_pane, orient="vertical", command=self.log.yview,
                                    style="Monitor.Vertical.TScrollbar", takefocus=False)
        self.scroll.grid(row=1, column=1, sticky="ns")
        self.log.configure(yscrollcommand=self.set_scroll)

        self.view_pane, self.view_bar, self.view_title = self.pane("Preview")
        self.picture = tk.Label(self.view_pane, width=1, height=1, highlightthickness=0, bd=0)
        self.picture.grid(row=1, column=0, sticky="nsew")
        self.picture.bind("<Configure>", lambda _: self.fit_preview())
        self.tools = tk.Frame(root, borderwidth=0)
        self.theme_button = self.icon_button("theme", self.toggle_theme)
        self.eye_button = self.icon_button("preview", self.toggle_preview)
        self.atlas = tk.PhotoImage(file=str(ASSETS / "monitor-controls.png"))
        self.icons = {}
        for row, theme in enumerate(("light", "dark")):
            for col, name in enumerate(("sun", "moon", "eye", "eye-off")):
                image = tk.PhotoImage(width=18, height=18)
                image.tk.call(str(image), "copy", str(self.atlas), "-from", col * 36, row * 36,
                              (col + 1) * 36, (row + 1) * 36, "-subsample", 2, 2)
                self.icons[theme, name] = image

        self.layout(root.winfo_width())
        self.apply_theme()
        write_json(self.path("monitor-ready"), {"pid": os.getpid(), "renderer": "tk", "detail": reason})

    def path(self, suffix):
        return self.directory / f"{self.token}.{suffix}"

    def pane(self, title):
        panel = tk.Frame(self.root, bd=0)
        panel.columnconfigure(0, weight=1)
        panel.rowconfigure(1, weight=1)
        bar = tk.Frame(panel, height=48, bd=0)
        bar.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 1))
        bar.grid_propagate(False)
        bar.columnconfigure(0, weight=1)
        bar.rowconfigure(0, weight=1)
        heading = tk.Label(bar, text=title, font=("Segoe UI Semibold", 11), bd=0, anchor="w")
        heading.grid(row=0, column=0, sticky="w", padx=(16, 0))
        return panel, bar, heading

    def icon_button(self, name, callback):
        button = tk.Button(self.tools, name=name, command=callback, relief="flat", overrelief="flat",
                           highlightthickness=1, bd=0, width=30, height=30, padx=0, pady=0,
                           cursor="hand2", takefocus=True, compound="none")
        button.pack(side="left", padx=2)
        button.bind("<Return>", lambda _: button.invoke())
        button.bind("<Enter>", lambda _: button.configure(bg=PALETTES[self.theme]["hover"]))
        button.bind("<Leave>", lambda _: button.configure(bg=PALETTES[self.theme]["header"]))
        return button

    def on_resize(self, event):
        if not self.fallback:
            if self.view and event.widget is self.root:
                self.view.resize()
            return
        if event.widget is self.root:
            self.layout(event.width)

    def layout(self, width):
        stacked = self.show_preview and width < 704
        signature = self.show_preview, stacked
        if signature == self.layout_signature:
            return
        self.layout_signature = signature
        self.root.columnconfigure(0, weight=1 if stacked or not self.show_preview else 12, uniform="panes")
        self.root.columnconfigure(1, weight=13 if self.show_preview and not stacked else 0,
                                  uniform="panes" if self.show_preview and not stacked else "")
        self.root.rowconfigure(0, weight=1)
        self.root.rowconfigure(1, weight=1 if stacked else 0)
        self.logs_pane.grid(row=0, column=0, sticky="nsew")
        if self.show_preview:
            self.view_pane.grid(row=1 if stacked else 0, column=0 if stacked else 1, sticky="nsew",
                                padx=(0 if stacked else 1, 0), pady=(1 if stacked else 0, 0))
        else:
            self.view_pane.grid_remove()
        bar = self.view_bar if self.show_preview and not stacked else self.log_bar
        self.tools.grid(in_=bar, row=0, column=1, sticky="e", padx=(8, 12))

    def set_scroll(self, start, end):
        self.scroll.set(start, end)
        if float(start) <= 0 and float(end) >= 1:
            self.scroll.grid_remove()
        else:
            self.scroll.grid()

    def apply_theme(self):
        c = PALETTES[self.theme]
        self.root.configure(bg=c["line"])
        for panel, bar, title in ((self.logs_pane, self.log_bar, self.log_title),
                                  (self.view_pane, self.view_bar, self.view_title)):
            panel.configure(bg=c["line"])
            bar.configure(bg=c["header"])
            title.configure(bg=c["header"], fg=c["ink"])
        self.log.configure(bg=c["terminal"], fg=c["ink"], selectbackground=c["secondary"],
                           selectforeground=c["header"], insertbackground=c["ink"])
        self.picture.configure(bg=c["preview"])
        self.tools.configure(bg=c["header"])
        self.style.configure("Monitor.Vertical.TScrollbar", troughcolor=c["terminal"], background=c["line"],
                             bordercolor=c["terminal"], darkcolor=c["line"], lightcolor=c["line"],
                             arrowcolor=c["secondary"], arrowsize=12)
        self.style.map("Monitor.Vertical.TScrollbar", background=[("active", c["secondary"])])
        for button in (self.theme_button, self.eye_button):
            button.configure(bg=c["header"], activebackground=c["hover"], highlightcolor=c["focus"],
                             highlightbackground=c["header"])
        dark = self.theme == "dark"
        self.theme_button.configure(image=self.icons[self.theme, "sun" if dark else "moon"],
                                    text="Use light theme" if dark else "Use dark theme")
        self.update_eye()
        self.root.after_idle(lambda: native_title_theme(self.root, dark))
        self.request_preview()

    def toggle_theme(self):
        self.follow_system = False
        self.theme = "light" if self.theme == "dark" else "dark"
        self.apply_theme()

    def update_eye(self):
        self.eye_button.configure(image=self.icons[self.theme, "eye" if self.show_preview else "eye-off"],
                                  text="Hide preview" if self.show_preview else "Show preview")

    def toggle_preview(self):
        self.show_preview = not self.show_preview
        if self.show_preview:
            self.path("preview-hidden").unlink(missing_ok=True)
        else:
            self.path("preview-hidden").touch()
        self.layout(self.root.winfo_width())
        self.update_eye()
        self.request_preview()

    def request_preview(self):
        self.clear_image()
        marker = self.path("preview-enabled")
        if self.show_preview:
            marker.write_text(self.theme, encoding="ascii")
            self.request_stamp = marker.stat().st_mtime_ns
        else:
            marker.unlink(missing_ok=True)

    def update_log(self):
        if self.interactive:
            from interactive_activity import read_activity
            value = read_activity(self.directory, self.token)
        else:
            value = read_terminal_log(self.directory, self.token)
        if value == self.last_log:
            return
        pos = self.log.yview()
        follow = not self.last_log or not pos or pos[1] >= 0.999
        self.log.configure(state="normal")
        if value.startswith(self.last_log):
            self.log.insert("end", value[len(self.last_log):])
        else:
            self.log.delete("1.0", "end")
            self.log.insert("1.0", value)
            if not follow and pos:
                self.log.yview_moveto(pos[0])
        self.log.configure(state="disabled")
        if follow:
            self.log.see("end")
        self.last_log = value

    def clear_image(self):
        self.picture.configure(image="")
        self.original = self.scaled = self.last_stamp = self.scale = None

    def draw_preview(self):
        if not self.show_preview:
            return
        state = json.loads(self.path("monitor.json").read_text(encoding="utf-8"))
        if state.get("preview_status") not in ("ready", "limited", "updating"):
            if self.original is not None:
                self.clear_image()
            return
        image_path = self.path("preview.png")
        stamp = image_path.stat().st_mtime_ns
        if stamp >= self.request_stamp and stamp != self.last_stamp:
            self.original = tk.PhotoImage(file=str(image_path))
            self.last_stamp, self.scale = stamp, None
            self.fit_preview()

    def fit_preview(self):
        if self.original is None or not self.show_preview:
            return
        ratio = min(self.picture.winfo_width() / self.original.width(),
                    self.picture.winfo_height() / self.original.height())
        steps = ((2, 1), (3, 2), (1, 1), (4, 5), (3, 4), (2, 3), (1, 2), (1, 3), (1, 4))
        scale = next((v for v in steps if v[0] / v[1] <= ratio), steps[-1])
        if scale != self.scale:
            up, down = scale
            self.scaled = self.original if scale == (1, 1) else self.original.zoom(up).subsample(down)
            self.picture.configure(image=self.scaled)
            self.scale = scale

    def poll(self):
        if not process_alive(self.pid) or (self.interactive and not self.path("ready").exists()):
            self.close()
            return
        show = self.path("show-monitor")
        if show.exists():
            show.unlink(missing_ok=True)
            self.root.deiconify()
            self.root.lift()
        if self.follow_system and time.monotonic() - self.theme_checked >= 2:
            self.theme_checked = time.monotonic()
            theme = system_theme(self.root)
            if theme != self.theme:
                self.theme = theme
                native_title_theme(self.root, theme == "dark")
                if self.fallback:
                    self.apply_theme()
        try:
            if self.fallback:
                self.update_log()
                self.draw_preview()
        except (OSError, ValueError, tk.TclError):
            pass  # A frame or log can be replaced while the monitor is reading it.
        self.root.after(250, self.poll)

    def close(self):
        if not self.closed:
            self.closed = True
            self.dispose_view()
            self.root.destroy()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("token")
    parser.add_argument("--pid", required=True, type=int)
    parser.add_argument("--port", required=True, type=int)
    args = parser.parse_args()
    if len(args.token) != 32 or any(ch not in "0123456789abcdef" for ch in args.token):
        parser.error("Invalid session token")
    if os.name == "nt":
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("BlenderEngineering.SessionMonitor")
    state = read_session(args.directory)
    if not state or (state['token'], state['pid']) != (args.token, args.pid):
        return
    interactive = state.get('mode') == 'interactive'
    with file_lock(args.directory / f"{args.token}.monitor.lease"):
        ready = args.directory / f"{args.token}.monitor-ready"
        enabled = args.directory / f"{args.token}.preview-enabled"
        ready.unlink(missing_ok=True)
        enabled.unlink(missing_ok=True)
        try:
            root = tk.Tk()
            Monitor(root, args.directory, args.token, args.pid, args.port, interactive=interactive)
            root.mainloop()
        finally:
            enabled.unlink(missing_ok=True)
            ready.unlink(missing_ok=True)
    if interactive:
        from interactive_monitor import cleanup
        cleanup(args.directory, args.token)
    else:
        cleanup_stopped_monitor(args.directory, args.token)


if __name__ == "__main__":
    sys.exit(main())
