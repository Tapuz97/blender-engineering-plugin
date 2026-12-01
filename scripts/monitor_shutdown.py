"""Handle a monitor's X without blocking Tk while the headless worker finishes."""
from tkinter import messagebox

from headless_session import file_lock, process_alive, read_session, write_json


class MonitorShutdown:
    def __init__(self, root, directory, token, pid, close_window, *, interactive=False):
        self.interactive = interactive
        self.root = root
        self.directory = directory
        self.token = token
        self.pid = pid
        self.close_window = close_window
        self.pending = False

    def request(self):
        if not self.pending:
            self.pending = True
            self._send(discard=False)

    def _send(self, discard):
        try:
            with file_lock(self.directory / 'manager.lock'):
                state = read_session(self.directory)
                if (not state or state['token'] != self.token
                        or state['pid'] != self.pid or not process_alive(self.pid)):
                    self.close_window()
                    return
                (self.directory / f'{self.token}.refused').unlink(missing_ok=True)
                write_json(self.directory / f'{self.token}.stop', {'discard': discard})
        except TimeoutError:
            self.root.after(150, self._send, discard)
            return
        except (ValueError, OSError) as error:
            self.pending = False
            messagebox.showerror("Close Blender", f"Could not request shutdown.\n\n{error}", parent=self.root)
            return
        self.root.after(150, self._wait)

    def _wait(self):
        if not process_alive(self.pid) or (self.interactive and not (self.directory / f'{self.token}.ready').exists()):
            self.close_window()
            return
        if (self.directory / f'{self.token}.refused').is_file():
            discard = messagebox.askyesno(
                "Close Blender",
                "Discard possible unsaved changes and close this headless Blender session?",
                default=messagebox.NO, icon=messagebox.WARNING, parent=self.root,
            )
            if discard:
                self._send(discard=True)
            else:
                self.pending = False
            return
        # The worker consumes the stop request between MCP operations. Never
        # kill an active Blender operation or block the UI waiting for it.
        self.root.after(150, self._wait)
