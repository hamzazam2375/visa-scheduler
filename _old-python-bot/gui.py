"""Small control window for the visa slot bot.

Start it by double-clicking "Start Bot 1.bat" (browsers 2-4: "Start Bot 2.bat" ... "Start Bot 4.bat").
  1. Open Chrome   -> log in and open the schedule page yourself
  2. Run bot       -> starts checking
  3. Stop          -> stops (never submits after Stop is pressed)
"""

import logging
import os
import queue
import socket
import subprocess
import threading
import tkinter as tk
from tkinter import messagebox, ttk
from tkinter.scrolledtext import ScrolledText
from urllib.parse import urlparse

try:
    import bot
except ImportError as e:  # most likely Playwright / PyYAML not installed
    root = tk.Tk()
    root.withdraw()
    messagebox.showerror(
        "Visa Slot Bot",
        f"A required package is missing:\n{e}\n\n"
        "Open PowerShell in the bot folder and run:\n"
        ".\\venv\\Scripts\\python.exe -m pip install -r requirements.txt",
    )
    raise SystemExit(1)

MAX_LOG_LINES = 500


# ---------------------------------------------------------------- Chrome
def find_chrome() -> str | None:
    candidates = [
        os.path.join(os.environ.get("ProgramFiles", ""), r"Google\Chrome\Application\chrome.exe"),
        os.path.join(os.environ.get("ProgramFiles(x86)", ""), r"Google\Chrome\Application\chrome.exe"),
        os.path.join(os.environ.get("LOCALAPPDATA", ""), r"Google\Chrome\Application\chrome.exe"),
    ]
    return next((c for c in candidates if os.path.isfile(c)), None)


def port_open(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


# ------------------------------------------------------------- logging
class QueueHandler(logging.Handler):
    def __init__(self, q: queue.Queue):
        super().__init__()
        self.q = q

    def emit(self, record: logging.LogRecord) -> None:
        self.q.put(("log", self.format(record)))


# ---------------------------------------------------------------- window
class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.q: queue.Queue = queue.Queue()
        self.thread: threading.Thread | None = None
        self.stop_event: threading.Event | None = None

        self.config_path = bot.config_path_from_argv()
        try:
            self.cfg = bot.load_config(path=self.config_path)
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("Visa Slot Bot", f"Could not read {self.config_path}:\n{e}")
            raise SystemExit(1)

        bot.setup_logging(self.cfg["instance_name"])
        bot.set_label(self.cfg["instance_name"])
        qh = QueueHandler(self.q)
        qh.setFormatter(logging.Formatter("%(asctime)s  %(message)s", "%H:%M:%S"))
        bot.log.addHandler(qh)

        self._build()
        self.root.after(200, self._poll)

    # -------------------------------------------------------------- UI
    def _build(self) -> None:
        r = self.root
        proxy = self.cfg.get("proxy_host") or "no proxy"
        r.title(f"Visa Slot Bot - Browser {self.cfg['instance_name']} ({proxy})")
        r.geometry("380x320" + self._bot_window_offset())
        r.minsize(380, 320)
        r.protocol("WM_DELETE_WINDOW", self._on_close)

        pad = {"padx": 10, "pady": 4}
        frm = ttk.Frame(r, padding=8)
        frm.pack(fill="both", expand=True)

        self.btn_chrome = ttk.Button(frm, text="1.  Open Chrome", command=self.open_chrome)
        self.btn_chrome.pack(fill="x", **pad)

        row = ttk.Frame(frm)
        row.pack(fill="x", **pad)
        self.btn_run = ttk.Button(row, text="2.  ▶  Run bot", command=self.run_bot)
        self.btn_run.pack(side="left", fill="x", expand=True, padx=(0, 4))
        self.btn_stop = ttk.Button(row, text="■  Stop", command=self.stop_bot, state="disabled")
        self.btn_stop.pack(side="left", fill="x", expand=True, padx=(4, 0))

        opts = ttk.Frame(frm)
        opts.pack(fill="x", **pad)
        self.dry_var = tk.BooleanVar(value=bool(self.cfg["dry_run"]))
        self.chk_dry = ttk.Checkbutton(opts, text="Dry run (don't click Submit)", variable=self.dry_var)
        self.chk_dry.pack(side="left")
        self.top_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(opts, text="Keep on top", variable=self.top_var,
                        command=self._apply_topmost).pack(side="right")
        self._apply_topmost()

        info = (f"{self.cfg['location']}  |  month open in calendar  |  "
                f"every {self.cfg['check_interval_min'] // 60}-{self.cfg['check_interval_max'] // 60} min  |  "
                f"max {self.cfg['run_hours']} h")
        ttk.Label(frm, text=info, foreground="#555").pack(anchor="w", **pad)

        self.status = tk.StringVar(value="Ready. Open Chrome, log in, go to the schedule page, then Run bot.")
        ttk.Label(frm, textvariable=self.status, wraplength=340, font=("Segoe UI", 9, "bold")).pack(anchor="w", **pad)

        self.logbox = ScrolledText(frm, height=6, state="disabled", font=("Consolas", 9), wrap="word")
        self.logbox.pack(fill="both", expand=True, **pad)

    def _apply_topmost(self) -> None:
        self.root.attributes("-topmost", self.top_var.get())

    def _append_log(self, line: str) -> None:
        self.logbox.configure(state="normal")
        self.logbox.insert("end", line + "\n")
        extra = int(self.logbox.index("end-1c").split(".")[0]) - MAX_LOG_LINES
        if extra > 0:
            self.logbox.delete("1.0", f"{extra + 1}.0")
        self.logbox.see("end")
        self.logbox.configure(state="disabled")

    def _set_running(self, running: bool) -> None:
        self.btn_run.configure(state="disabled" if running else "normal")
        self.chk_dry.configure(state="disabled" if running else "normal")
        self.btn_stop.configure(state="normal" if running else "disabled")

    # ---------------------------------------------------------- actions
    def open_chrome(self) -> None:
        port = urlparse(self.cfg["cdp_url"]).port or 9222
        if port_open(port):
            self.status.set(f"Chrome for browser {self.cfg['instance_name']} (port {port}) is already open. Use that window.")
            return
        chrome = find_chrome()
        if not chrome:
            messagebox.showerror("Visa Slot Bot", "Google Chrome was not found on this PC.")
            return
        profile = os.path.join(bot.BASE, self.cfg["chrome_profile"])
        args = [
            chrome,
            f"--remote-debugging-port={port}",
            f"--user-data-dir={profile}",
            "--no-first-run",
            "--no-default-browser-check",
        ]
        args += self._window_grid_args()
        proxy_host = str(self.cfg.get("proxy_host") or "").strip()
        if proxy_host:
            args.append(f"--proxy-server=http://{proxy_host}:{self.cfg.get('proxy_port')}")
        subprocess.Popen(args)
        self.status.set("Chrome opened. Log in, open the schedule page, then press Run bot.")
        bot.log.info("Chrome opened (port %d, profile %s, proxy %s).", port,
                     self.cfg["chrome_profile"], proxy_host or "none")

    def _bot_window_offset(self) -> str:
        """Put each bot window in the bottom-right corner of its browser's quarter of the screen."""
        try:
            slot = int(self.cfg["instance_name"]) - 1
        except ValueError:
            return ""
        if not 0 <= slot <= 3:
            return ""
        w = self.root.winfo_screenwidth() // 2
        h = (self.root.winfo_screenheight() - 40) // 2
        x = (slot % 2) * w + w - 390
        y = (slot // 2) * h + h - 360
        return f"+{max(x, 0)}+{max(y, 0)}"

    def _window_grid_args(self) -> list[str]:
        """Browsers 1-4 open in a 2x2 grid: 1 top-left, 2 top-right, 3 bottom-left, 4 bottom-right."""
        try:
            slot = int(self.cfg["instance_name"]) - 1
        except ValueError:
            return []
        if not 0 <= slot <= 3:
            return []
        w = self.root.winfo_screenwidth() // 2
        h = (self.root.winfo_screenheight() - 40) // 2  # leave room for the taskbar
        x, y = (slot % 2) * w, (slot // 2) * h
        return [f"--window-position={x},{y}", f"--window-size={w},{h}"]

    def run_bot(self) -> None:
        if self.thread and self.thread.is_alive():
            return
        dry = self.dry_var.get()
        if not dry and not messagebox.askyesno(
            "Real booking",
            "Dry run is OFF.\n\n"
            "The bot will really click Submit and book the first slot it finds "
            f"in the month open in the calendar. On the reschedule page this uses a "
            "reschedule attempt and replaces your current appointment.\n\nContinue?",
            icon="warning",
        ):
            return

        try:
            cfg = bot.load_config({"dry_run": dry}, path=self.config_path)
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("Visa Slot Bot", f"Could not read {self.config_path}:\n{e}")
            return

        self.stop_event = threading.Event()
        runner = bot.Runner(cfg, self.stop_event)
        self.thread = threading.Thread(target=self._worker, args=(runner,), daemon=True)
        self._set_running(True)
        self.status.set("Running" + (" (dry run)" if dry else " - WILL BOOK") + "...")
        self.thread.start()

    def _worker(self, runner) -> None:
        try:
            code = runner.run()
        except Exception as e:  # noqa: BLE001
            bot.log.exception("Bot crashed: %s", e)
            code = 1
        self.q.put(("done", code))

    def stop_bot(self) -> None:
        if self.stop_event:
            self.stop_event.set()
            self.btn_stop.configure(state="disabled")
            self.status.set("Stopping after the current step...")

    # ------------------------------------------------------------ loop
    def _poll(self) -> None:
        try:
            while True:
                kind, payload = self.q.get_nowait()
                if kind == "log":
                    self._append_log(payload)
                    if self.thread and self.thread.is_alive():
                        self.status.set(payload.split("  ", 1)[-1][:160])
                elif kind == "done":
                    self._set_running(False)
                    self.status.set("Finished." if payload == 0 else "Stopped with a problem - see the log below.")
        except queue.Empty:
            pass
        self.root.after(200, self._poll)

    def _on_close(self) -> None:
        if self.thread and self.thread.is_alive():
            if not messagebox.askyesno("Visa Slot Bot", "The bot is running. Stop it and close?"):
                return
            self.stop_event.set()
            self.thread.join(timeout=5)
        self.root.destroy()


def main() -> None:
    root = tk.Tk()
    try:
        ttk.Style().theme_use("vista")
    except tk.TclError:
        pass
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
