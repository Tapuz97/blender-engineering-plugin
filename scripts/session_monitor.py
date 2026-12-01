"""Native monitor for a single headless Blender worker. Closing it detaches the view."""
import argparse
import json
import os
from pathlib import Path
import sys
import time
import tkinter as tk
from tkinter import ttk

from headless_session import file_lock, process_alive, write_json


PAPER = "#ffffff"
BACK = "#f3f5f6"
INK = "#18282e"
MUTED = "#52656c"
BORDER = "#d7dfe1"
PREVIEW = "#eef2f5"
FONT = "Segoe UI" if os.name == "nt" else "TkDefaultFont"


def label(parent, text, size=10, *, bold=False, color=INK, bg=PAPER, **options):
    return tk.Label(parent, text=text, font=(FONT, size, "bold" if bold else "normal"),
                    fg=color, bg=bg, anchor="w", **options)


class Monitor:
    def __init__(self, root, directory, token, pid, port):
        self.root = root
        self.directory, self.token, self.pid = directory, token, pid
        self.started = time.monotonic()
        self.state = {}
        self.events = None
        self.last_state = self.last_image = None
        self.image = self.original = None
        self.scale = None
        self.show_preview = not self.path("preview-hidden").exists()
        self.closed = False

        root.title("Blender Engineering — Headless session")
        root.configure(bg=BACK)
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.columnconfigure(0, weight=1)
        root.rowconfigure(2, weight=1)

        header = tk.Frame(root, bg=PAPER, padx=20, pady=11)
        header.grid(row=0, column=0, sticky="ew")
        header.columnconfigure(1, weight=1)
        icon = tk.PhotoImage(file=str(Path(__file__).resolve().parents[1] / "assets" / "monitor-icon.png"))
        root.iconphoto(True, icon)
        self.brand = icon.subsample(max(1, round(icon.width() / 44)))
        tk.Label(header, image=self.brand, bg=PAPER).grid(row=0, column=0, rowspan=2, padx=(0, 10))
        label(header, "Blender Engineering", 14, bold=True).grid(row=0, column=1, sticky="sw")
        label(header, "Headless session", 9, color=MUTED).grid(row=1, column=1, sticky="nw")
        self.toggle = tk.Button(header, command=self.toggle_preview, font=(FONT, 10),
                                bg="#e8eff1", fg="#194558", activebackground="#d9e7eb",
                                activeforeground=INK, relief="flat", bd=0, padx=12, pady=6,
                                cursor="hand2", highlightthickness=1, highlightcolor="#327999")
        self.toggle.grid(row=0, column=2, rowspan=2)

        summary = tk.Frame(root, bg=BACK)
        summary.grid(row=1, column=0, sticky="ew", padx=20, pady=(17, 13))
        summary.columnconfigure(0, weight=1)
        self.scene = label(summary, "Connecting to Blender…", 19, bold=True, bg=BACK)
        self.scene.grid(row=0, column=0, sticky="ew")
        self.file = label(summary, "", 10, color=MUTED, bg=BACK)
        self.file.grid(row=1, column=0, sticky="ew")
        self.badge = label(summary, "Connecting", 10, bold=True, padx=9, pady=4)
        self.badge.grid(row=0, column=1, rowspan=2, padx=(8, 0))

        self.body = tk.Frame(root, bg=BACK)
        self.body.grid(row=2, column=0, sticky="nsew", padx=20)
        self.body.rowconfigure(0, weight=1)
        self.body.columnconfigure(0, weight=1)
        activity = self.card("Activity", 0)
        self.timeline = tk.Canvas(activity, width=260, height=170, bg=PAPER,
                                  highlightthickness=0, yscrollincrement=14)
        self.timeline.grid(row=1, column=0, sticky="nsew", padx=(15, 3), pady=(0, 12))
        self.scrollbar = ttk.Scrollbar(activity, command=self.timeline.yview)
        self.scrollbar.grid(row=1, column=1, sticky="ns", pady=(0, 12))
        self.timeline.configure(yscrollcommand=self.set_scrollbar)
        self.timeline.bind("<Configure>", lambda _: self.draw_events())
        self.timeline.bind("<MouseWheel>", self.scroll)
        self.timeline.bind("<Button-4>", lambda _: self.timeline.yview_scroll(-3, "units"))
        self.timeline.bind("<Button-5>", lambda _: self.timeline.yview_scroll(3, "units"))

        self.preview = self.card("Scene preview", 1)
        self.picture = tk.Label(self.preview, bg=PREVIEW, fg=MUTED,
                                font=(FONT, 10), wraplength=360, anchor="center")
        self.picture.grid(row=1, column=0, sticky="nsew", padx=10, pady=(0, 4))
        self.picture.bind("<Configure>", lambda _: self.fit_image())
        self.caption = label(self.preview, "", 9, color=MUTED, wraplength=450)
        self.caption.grid(row=2, column=0, sticky="ew", padx=12, pady=(0, 6))

        footer = tk.Frame(root, bg=BACK)
        footer.grid(row=3, column=0, sticky="ew", padx=20, pady=9)
        label(footer, f"Local session  ·  Port {port}", 9, color=MUTED, bg=BACK).pack(side="left")
        label(footer, "Blender keeps running when this window closes.", 9,
              color=MUTED, bg=BACK).pack(side="right")

        self.apply_layout()
        self.poll()
        if not self.closed:
            root.after_idle(lambda: write_json(self.path("monitor-ready"), {"pid": os.getpid()}))

    def path(self, suffix):
        return self.directory / f"{self.token}.{suffix}"

    def card(self, heading, column):
        frame = tk.Frame(self.body, bg=PAPER, highlightthickness=1, highlightbackground=BORDER)
        frame.grid(row=0, column=column, sticky="nsew", padx=(12 if column else 0, 0))
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(1, weight=1)
        label(frame, heading, 12, bold=True).grid(row=0, column=0, sticky="w", padx=14, pady=(12, 9))
        return frame

    def apply_layout(self):
        if self.show_preview:
            self.preview.grid()
            self.body.columnconfigure(1, weight=0, minsize=516)
            self.path("preview-enabled").touch()
            self.toggle.configure(text="Hide preview")
            self.root.minsize(820, 445)
            self.root.geometry(f"932x{min(655, max(445, self.root.winfo_screenheight() - 90))}")
        else:
            self.path("preview-enabled").unlink(missing_ok=True)
            self.preview.grid_remove()
            self.body.columnconfigure(1, weight=0, minsize=0)
            self.picture.configure(image="")
            self.image = self.original = self.last_image = self.scale = None
            self.toggle.configure(text="Show preview")
            self.root.minsize(510, 340)
            self.root.geometry("584x440")

    def toggle_preview(self):
        self.show_preview = not self.show_preview
        if self.show_preview:
            self.path("preview-hidden").unlink(missing_ok=True)
        else:
            self.path("preview-hidden").touch()
        self.apply_layout()
        self.draw_preview()

    def scroll(self, event):
        self.timeline.yview_scroll(-1 if event.delta > 0 else 1, "units")

    def set_scrollbar(self, start, end):
        self.scrollbar.set(start, end)
        if float(start) <= 0 and float(end) >= 1:
            self.scrollbar.grid_remove()
        else:
            self.scrollbar.grid()

    def draw_events(self):
        c = self.timeline
        c.delete("all")
        y = 6
        for entry in reversed(self.events or []):
            color = {"success": "#21915f", "error": "#ba441c"}.get(entry.get("kind"), "#487487")
            c.create_oval(1, y + 6, 9, y + 14, fill=color, outline="")
            item = c.create_text(20, y, text=entry.get("text", ""), anchor="nw", fill=INK,
                                 width=max(100, c.winfo_width() - 27), font=(FONT, 10))
            y = c.bbox(item)[3] + 1
            c.create_text(20, y, text=entry.get("time", ""), anchor="nw", fill=MUTED, font=(FONT, 9))
            y += 31
        if not self.events:
            c.create_text(2, 8, anchor="nw", text="Waiting for activity…", fill=MUTED, font=(FONT, 10))
        c.configure(scrollregion=(0, 0, c.winfo_width(), max(y, c.winfo_height())))

    def draw_preview(self):
        if not self.show_preview:
            return
        state = self.state.get("preview_status", "updating")
        detail = self.state.get("preview_detail", "")
        if state in ("ready", "limited", "updating") and self.state.get("preview_version", 0):
            path = self.path("preview.png")
            try:
                stamp = path.stat().st_mtime_ns
                if self.last_image != stamp:
                    self.original = tk.PhotoImage(file=str(path))
                    self.last_image, self.scale = stamp, None
                    self.fit_image()
                self.caption.configure(text=detail or "Evaluated mesh geometry")
                return
            except (OSError, tk.TclError):
                pass
        message = {"empty": "No mesh geometry in this scene.", "unavailable": "Preview unavailable."}
        self.picture.configure(image="", text=detail or message.get(state, "Preparing preview…"))
        self.image = self.original = self.last_image = self.scale = None
        self.caption.configure(text="")

    def fit_image(self):
        if self.original is None or not self.show_preview:
            return
        ratio = min(self.picture.winfo_width() / self.original.width(),
                    self.picture.winfo_height() / self.original.height())
        steps = ((1, 1), (4, 5), (3, 4), (2, 3), (1, 2), (1, 3), (1, 4))
        scale = next((step for step in steps if step[0] / step[1] <= ratio), steps[-1])
        if scale != self.scale:
            up, down = scale
            img = self.original if scale == (1, 1) else self.original.zoom(up).subsample(down)
            self.picture.configure(image=img, text="")
            self.image, self.scale = img, scale

    def update(self, state):
        self.state = state
        self.scene.configure(text=state.get("scene") or "Blender scene")
        file = state.get("file", "")
        self.file.configure(text=Path(file).name if file else "Unsaved Blender scene")
        status = state.get("status", "ready")
        badge = {"ready": ("●  Ready", "#dcefe5", "#14663d"),
                 "working": ("●  Working", "#fff0d7", "#865015"),
                 "stopped": ("●  Stopped", "#eaeeee", MUTED)}
        text, bg, fg = badge.get(status, (status.title(), "#eaeeee", MUTED))
        self.badge.configure(text=text, bg=bg, fg=fg)
        if self.events != state.get("events", []):
            self.events = state.get("events", [])
            self.draw_events()
        self.draw_preview()

    def poll(self):
        if not process_alive(self.pid):
            self.close()
            return
        show = self.path("show-monitor")
        if show.exists():
            show.unlink(missing_ok=True)
            self.root.deiconify()
            self.root.lift()
        try:
            path = self.path("monitor.json")
            stamp = path.stat().st_mtime_ns
            if stamp != self.last_state:
                self.update(json.loads(path.read_text(encoding="utf-8")))
                self.last_state = stamp
        except (OSError, ValueError):
            if self.last_state is None and time.monotonic() - self.started > 6:
                self.file.configure(text="Waiting for activity from the worker")
        self.root.after(400, self.poll)

    def close(self):
        if not self.closed:
            self.closed = True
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
    with file_lock(args.directory / f"{args.token}.monitor.lease"):
        ready = args.directory / f"{args.token}.monitor-ready"
        enabled = args.directory / f"{args.token}.preview-enabled"
        ready.unlink(missing_ok=True)
        enabled.unlink(missing_ok=True)
        try:
            root = tk.Tk()
            Monitor(root, args.directory, args.token, args.pid, args.port)
            root.mainloop()
        finally:
            enabled.unlink(missing_ok=True)
            ready.unlink(missing_ok=True)


if __name__ == "__main__":
    sys.exit(main())
