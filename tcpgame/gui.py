"""Game window: setup screen, packet input, timeline graph."""
from __future__ import annotations

import argparse
import math
import sys
import threading
import tkinter as tk
import tkinter.font as tkfont
from tkinter import filedialog, messagebox, ttk

from . import net, timeline
from .bot import FIXED_LENGTH, MAX_LEN_LIMIT, Bot
from .game import DEFAULT_LIMIT, MAX_LIMIT, MIN_LIMIT
from .machine import run_machine, start_local_machine
from .peer import Peer
from .tcp_rules import other

FONT = "Segoe UI"
GREEN, GREY, RED, ORANGE = "#0B7A2B", "#666666", "#C8102E", "#B35C00"

MACHINE_SWITCHES = (
    ("traps", "Machine sends impossible packets on purpose"),
    ("loss", "Machine pretends that packets were lost"),
    ("vary", "Machine varies packet length and rwnd"),
)


class App(tk.Tk):
    def __init__(self, role: str, opts) -> None:
        super().__init__()
        global FONT                 # Segoe UI exists on Windows only
        families = set(tkfont.families(self))
        FONT = next((f for f in ("Segoe UI", "DejaVu Sans", "Noto Sans",
                                 "Helvetica") if f in families), FONT)
        self.role = role
        self.side = "A" if role == "server" else "B"
        self.opts = opts
        self.title(f"TCP Game – {role} program (Player {self.side})")
        self.scale = self.winfo_fpixels("1i") / 96.0
        self.peer = None
        self.bot = None
        self.machine_stop = None
        self.listener = None
        self._result = None         # filled by the connecting thread
        self._seen = -1
        self._limit_shown = None
        self.protocol("WM_DELETE_WINDOW", self._quit)
        self._build_setup()

    # setup screen
    def _build_setup(self) -> None:
        o = self.opts
        f = self.setup = ttk.Frame(self, padding=28)
        f.pack(expand=True)
        ttk.Label(f, text="TCP Game", font=(FONT, 22, "bold")).grid(
            row=0, column=0, columnspan=2, sticky="w")
        what = ("Server program – Player A – listens for the "
                "connection" if self.role == "server" else
                "Client program – Player B – connects to the server")
        ttk.Label(f, text=what, foreground=GREY).grid(
            row=1, column=0, columnspan=2, sticky="w", pady=(0, 14))

        self.mode = tk.StringVar(value="auto" if o.auto else "two")
        ttk.Radiobutton(f, text="Two-player mode (human vs. human)",
                        variable=self.mode, value="two",
                        command=self._mode_changed).grid(
            row=2, column=0, columnspan=2, sticky="w")
        ttk.Radiobutton(f, text="Auto mode (human vs. machine, on this "
                                "computer)",
                        variable=self.mode, value="auto",
                        command=self._mode_changed).grid(
            row=3, column=0, columnspan=2, sticky="w", pady=(0, 12))

        row = 4
        self.host = tk.StringVar(value=o.host)
        self.host_entry = None
        if self.role == "client":
            ttk.Label(f, text="Server address").grid(row=row, column=0,
                                                     sticky="w", pady=3)
            self.host_entry = ttk.Entry(f, textvariable=self.host, width=22)
            self.host_entry.grid(row=row, column=1, sticky="w")
            row += 1
        self.port = tk.StringVar(value=str(o.port))
        ttk.Label(f, text="Port").grid(row=row, column=0, sticky="w", pady=3)
        self.port_entry = ttk.Entry(f, textvariable=self.port, width=10)
        self.port_entry.grid(row=row, column=1, sticky="w")
        row += 1
        self.limit = tk.StringVar(value=str(o.limit))
        ttk.Label(f, text="Response time limit (s)").grid(
            row=row, column=0, sticky="w", pady=3, padx=(0, 14))
        self.limit_entry = ttk.Spinbox(f, textvariable=self.limit, width=8,
                                       from_=MIN_LIMIT, to=MAX_LIMIT)
        self.limit_entry.grid(row=row, column=1, sticky="w")
        row += 1
        self.limit_hint = ttk.Label(f, text="", foreground=GREY)
        self.limit_hint.grid(row=row, column=0, columnspan=2, sticky="w")
        row += 1

        box = ttk.LabelFrame(f, text="Machine (auto mode)", padding=10)
        box.grid(row=row, column=0, columnspan=2, sticky="ew", pady=(12, 0))
        self.switch = {
            "traps": tk.BooleanVar(value=not o.no_traps),
            "loss": tk.BooleanVar(value=not o.no_loss),
            "vary": tk.BooleanVar(value=not o.no_vary),
        }
        self.setup_checks = []
        for key, label in MACHINE_SWITCHES:
            c = ttk.Checkbutton(box, text=label, variable=self.switch[key])
            c.pack(anchor="w")
            self.setup_checks.append(c)
        b = ttk.Button(box, text="Demo setting (all off)",
                       command=self._all_off)
        b.pack(anchor="w", pady=(6, 0))
        self.setup_checks.append(b)
        ml = ttk.Frame(box)
        ml.pack(anchor="w", pady=(8, 0))
        ttk.Label(ml, text="Max packet length").pack(side="left")
        self.max_len = tk.StringVar(value=str(o.max_len))
        s = ttk.Spinbox(ml, textvariable=self.max_len, width=6, from_=1,
                        to=MAX_LEN_LIMIT)
        s.pack(side="left", padx=(8, 0))
        self.setup_checks.append(s)
        row += 1

        self.start_btn = ttk.Button(f, text="Start", command=self._start)
        self.start_btn.grid(row=row, column=0, sticky="w", pady=(18, 6))
        row += 1
        self.setup_status = ttk.Label(f, text="", wraplength=int(420 * self.scale),
                                      justify="left")
        self.setup_status.grid(row=row, column=0, columnspan=2, sticky="w")
        self._mode_changed()

    def _all_off(self) -> None:
        for var in self.switch.values():
            var.set(False)
        self._switches_changed()

    def _mode_changed(self) -> None:
        auto = self.mode.get() == "auto"
        for w in self.setup_checks:
            w.configure(state="normal" if auto else "disabled")
        net_state = "disabled" if auto else "normal"
        self.port_entry.configure(state=net_state)
        if self.host_entry is not None:
            self.host_entry.configure(state=net_state)
        limit_is_mine = auto or self.role == "server"
        self.limit_entry.configure(state="normal" if limit_is_mine
                                   else "disabled")
        self.limit_hint.configure(
            text="" if limit_is_mine else
            "The limit is set by the server program; both can change it "
            "during the game.")
        self.start_btn.configure(
            text="Start" if auto else
            ("Start and wait for the client" if self.role == "server"
             else "Connect"))

    def _start(self) -> None:
        if self.listener is not None:           # acts as "Cancel" while waiting
            self.listener.close()
            return
        try:
            limit = int(self.limit.get())
            port = int(self.port.get())
            if not MIN_LIMIT <= limit <= MAX_LIMIT:
                raise ValueError
        except ValueError:
            self.setup_status.configure(
                text=f"Port and time limit must be whole numbers (limit "
                     f"{MIN_LIMIT}–{MAX_LIMIT} s).", foreground=RED)
            return

        if self.mode.get() == "auto":
            max_len = self._read_max_len(self.max_len.get())
            if max_len is None:
                self.setup_status.configure(
                    text=f"Max packet length must be a whole number "
                         f"(1–{MAX_LEN_LIMIT}).", foreground=RED)
                return
            self.bot = Bot(other(self.side), self.switch["traps"].get(),
                           self.switch["loss"].get(),
                           self.switch["vary"].get(), max_len=max_len)
            conn, self.machine_stop = start_local_machine(self.side, self.bot,
                                                          limit)
            self._begin(conn, limit)
            return

        self._result = None
        if self.role == "server":
            try:
                self.listener = net.listen(port)
            except OSError as exc:
                self.setup_status.configure(
                    text=f"Cannot listen on port {port}: {exc}",
                    foreground=RED)
                return
            ips = ", ".join(net.local_addresses()) or "unknown"
            self.setup_status.configure(
                foreground=GREY,
                text=f"Waiting for the client on port {port} …\n"
                     f"This computer's address: {ips}\n"
                     f"(same computer: the client uses 127.0.0.1)")
            self.start_btn.configure(text="Cancel")
            job = lambda: net.accept(self.listener)             # noqa: E731
        else:
            host = self.host.get().strip() or "127.0.0.1"
            self.setup_status.configure(
                text=f"Connecting to {host}:{port} …", foreground=GREY)
            self.start_btn.configure(state="disabled")
            job = lambda: net.connect(host, port)               # noqa: E731

        def work() -> None:
            try:
                self._result = ("ok", job())
            except OSError as exc:
                self._result = ("error", str(exc))

        threading.Thread(target=work, daemon=True).start()
        self._wait_for_connection(limit)

    def _wait_for_connection(self, limit: int) -> None:
        if self._result is None:
            self.after(100, lambda: self._wait_for_connection(limit))
            return
        status, value = self._result
        cancelled = self.listener is not None and status == "error"
        self.listener = None
        if status == "ok":
            self._begin(value, limit)
            return
        self.start_btn.configure(state="normal")
        self._mode_changed()
        self.setup_status.configure(
            text="Stopped waiting." if cancelled and self.role == "server"
            else f"Could not connect: {value}", foreground=RED)

    # game screen
    def _begin(self, conn, limit: int) -> None:
        self.auto = self.bot is not None
        self.setup.destroy()
        self.peer = Peer(self.side, conn, limit)
        self._build_game()
        self._tick()

    def _build_game(self) -> None:
        s = self.scale
        root = ttk.Frame(self, padding=8)
        root.pack(fill="both", expand=True)
        root.columnconfigure(0, weight=1)
        root.rowconfigure(2, weight=1)

        # header: player, score, timer
        head = ttk.Frame(root)
        head.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 6))
        head.columnconfigure(1, weight=1)
        mode = ("auto mode: you against the machine" if self.auto
                else "two-player mode")
        ttk.Label(head, text=f"You are Player {self.side} ({self.role})\n"
                             f"{mode}", foreground=GREY).grid(
            row=0, column=0, sticky="w")
        self.score_var = tk.StringVar(value="A  0  :  0  B")
        ttk.Label(head, textvariable=self.score_var,
                  font=(FONT, 22, "bold")).grid(row=0, column=1)
        self.timer_label = ttk.Label(head, text="", font=(FONT, 11),
                                     justify="right")
        self.timer_label.grid(row=0, column=2, sticky="e")

        # last result and new score
        self.banner = tk.Label(root, text="", fg=RED, height=2, anchor="nw",
                               font=(FONT, 10, "bold"), justify="left",
                               wraplength=int((timeline.WIDTH + 320) * s))
        self.banner.grid(row=1, column=0, columnspan=2, sticky="w",
                         pady=(0, 6))

        # left: timeline graph
        left = ttk.Frame(root)
        left.grid(row=2, column=0, sticky="nsew")
        left.columnconfigure(0, weight=1)
        left.rowconfigure(1, weight=1)
        self.header = tk.Canvas(left, bg="white", highlightthickness=1,
                                highlightbackground="#BBBBBB",
                                width=int(timeline.WIDTH * s),
                                height=int(50 * s))
        self.header.grid(row=0, column=0, sticky="ew")
        timeline.draw_header_tk(self.header, self.side, s, FONT)
        self.canvas = tk.Canvas(left, bg="white", highlightthickness=1,
                                highlightbackground="#BBBBBB",
                                width=int(timeline.WIDTH * s),
                                height=int(520 * s))
        self.canvas.grid(row=1, column=0, sticky="nsew")
        vbar = ttk.Scrollbar(left, orient="vertical",
                             command=self.canvas.yview)
        vbar.grid(row=1, column=1, sticky="ns")

        def xview(*args) -> None:           # titles follow the graph sideways
            self.canvas.xview(*args)
            self.header.xview(*args)

        hbar = ttk.Scrollbar(left, orient="horizontal", command=xview)
        hbar.grid(row=2, column=0, sticky="ew")
        self.canvas.configure(yscrollcommand=vbar.set,
                              xscrollcommand=hbar.set)
        self.canvas.bind(
            "<MouseWheel>",
            lambda e: self.canvas.yview_scroll(-e.delta // 120 * 2, "units"))
        self.canvas.bind(           # the mouse wheel on Linux
            "<Button-4>", lambda e: self.canvas.yview_scroll(-2, "units"))
        self.canvas.bind(
            "<Button-5>", lambda e: self.canvas.yview_scroll(2, "units"))

        # right: controls
        right = ttk.Frame(root, padding=(10, 0, 0, 0))
        right.grid(row=2, column=1, sticky="ns")
        right.rowconfigure(6, weight=1)

        self.status = ttk.Label(right, text="", font=(FONT, 13, "bold"))
        self.status.grid(row=0, column=0, sticky="w")
        self.notice = ttk.Label(right, text="", foreground=ORANGE,
                                wraplength=int(300 * s), justify="left")
        self.notice.grid(row=1, column=0, sticky="w")

        pk = ttk.LabelFrame(right, text="Your packet", padding=10)
        pk.grid(row=2, column=0, sticky="ew", pady=(6, 0))
        self.entries = []
        for i, name in enumerate(("seq", "ack", "rwnd", "length")):
            ttk.Label(pk, text=name, font=(FONT, 11)).grid(
                row=i, column=0, sticky="w", padx=(0, 12), pady=2)
            e = ttk.Entry(pk, width=12, font=(FONT, 11))
            e.grid(row=i, column=1, sticky="w", pady=2)
            e.bind("<Return>", self._send_packet)
            self.entries.append(e)
        buttons = ttk.Frame(pk)
        buttons.grid(row=4, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        self.send_btn = ttk.Button(buttons, text="Send packet",
                                   command=self._send_packet)
        self.send_btn.pack(side="left")
        self.error_btn = tk.Button(buttons, text="Send ERROR", fg="white",
                                   bg=RED, activebackground="#8E0B20",
                                   activeforeground="white",
                                   disabledforeground="#F2C4CB",
                                   font=(FONT, 9, "bold"), relief="flat",
                                   padx=10, command=self._send_error)
        self.error_btn.pack(side="left", padx=(10, 0))

        if self.auto:
            mc = ttk.LabelFrame(right, text="Machine", padding=8)
            mc.grid(row=3, column=0, sticky="ew", pady=(8, 0))
            for key, label in MACHINE_SWITCHES:
                ttk.Checkbutton(mc, text=label, variable=self.switch[key],
                                command=self._switches_changed).pack(
                    anchor="w")
            ttk.Button(mc, text="Demo setting (all off)",
                       command=self._all_off).pack(anchor="w", pady=(4, 0))
            ml = ttk.Frame(mc)
            ml.pack(anchor="w", pady=(6, 0))
            ttk.Label(ml, text="Max packet length").pack(side="left")
            self.max_len_box = ttk.Spinbox(ml, width=6, from_=1,
                                           to=MAX_LEN_LIMIT)
            self.max_len_box.set(self.bot.max_len)
            self.max_len_box.pack(side="left", padx=6)
            self.max_len_box.bind("<Return>", lambda e: self._set_max_len())
            ttk.Button(ml, text="Set", width=6,
                       command=self._set_max_len).pack(side="left")

        lim = ttk.LabelFrame(right, text="Response time limit", padding=8)
        lim.grid(row=4, column=0, sticky="ew", pady=(8, 0))
        self.limit_box = ttk.Spinbox(lim, width=7, from_=MIN_LIMIT,
                                     to=MAX_LIMIT)
        self.limit_box.set(self.peer.game.limit)
        self.limit_box.pack(side="left")
        ttk.Label(lim, text="seconds").pack(side="left", padx=6)
        ttk.Button(lim, text="Set", width=6,
                   command=self._set_limit).pack(side="left")

        ttk.Label(right, text="Log").grid(row=5, column=0, sticky="w",
                                          pady=(8, 0))
        logf = ttk.Frame(right)
        logf.grid(row=6, column=0, sticky="nsew")
        logf.rowconfigure(0, weight=1)
        self.log = tk.Text(logf, width=44, height=10, wrap="word",
                           font=(FONT, 9), state="disabled", bg="#FAFAFA",
                           relief="solid", borderwidth=1)
        self.log.grid(row=0, column=0, sticky="nsew")
        lbar = ttk.Scrollbar(logf, orient="vertical", command=self.log.yview)
        lbar.grid(row=0, column=1, sticky="ns")
        self.log.configure(yscrollcommand=lbar.set)
        self.log.tag_configure("pkt", foreground="#222222")
        self.log.tag_configure("error", foreground=RED,
                               font=(FONT, 9, "bold"))
        self.log.tag_configure("result", foreground=RED)
        self.log.tag_configure("time", foreground=ORANGE)
        self.log.tag_configure("info", foreground=GREY)

        save = ttk.Frame(right)
        save.grid(row=7, column=0, sticky="ew", pady=(8, 0))
        ttk.Button(save, text="Save graph (PNG)",
                   command=self._save_graph).pack(side="left")
        ttk.Button(save, text="Save log",
                   command=self._save_log).pack(side="left", padx=8)
        self.entries[0].focus_set()

    # actions
    def _flash(self, text: str) -> None:
        self.notice.configure(text=text)

    def _send_packet(self, _event=None) -> None:
        try:
            values = [int(e.get().strip()) for e in self.entries]
        except ValueError:
            self._flash("Enter four whole numbers: seq, ack, rwnd, length.")
            return
        if not self.peer.my_turn():
            self._flash("It is not your move.")
            return
        if self.peer.send_packet(*values):
            for e in self.entries:
                e.delete(0, "end")
            self.entries[0].focus_set()
            self._flash("")

    def _send_error(self) -> None:
        if not self.peer.my_turn():
            self._flash("It is not your move.")
        elif self.peer.send_error():
            self._flash("")

    def _set_limit(self) -> None:
        try:
            seconds = int(self.limit_box.get())
        except ValueError:
            seconds = -1
        if not self.peer.set_limit(seconds):
            self._flash(f"The limit must be {MIN_LIMIT}–{MAX_LIMIT} "
                        f"seconds.")

    @staticmethod
    def _read_max_len(text: str):
        try:
            value = int(str(text).strip())
        except ValueError:
            return None
        return value if 1 <= value <= MAX_LEN_LIMIT else None

    def _set_max_len(self) -> None:
        value = self._read_max_len(self.max_len_box.get())
        if value is None:
            self._flash(f"Max packet length must be 1–{MAX_LEN_LIMIT}.")
            return
        self.bot.max_len = value
        self._flash(f"The machine now sends at most {value} bytes per "
                    f"packet.")

    def _switches_changed(self) -> None:
        if self.bot is not None:
            self.bot.traps = self.switch["traps"].get()
            self.bot.loss = self.switch["loss"].get()
            self.bot.vary = self.switch["vary"].get()

    def _save_graph(self) -> None:
        path = filedialog.asksaveasfilename(
            defaultextension=".png", initialfile="tcp_game_timeline.png",
            filetypes=[("PNG image", "*.png")])
        if not path:
            return
        game = self.peer.game
        try:
            timeline.save_png(game.records, path,
                              f"TCP Game – score {game.score_text()}")
        except ImportError:
            messagebox.showerror(
                "Matplotlib is missing",
                "Saving the graph needs Matplotlib:\n\npip install matplotlib")
            return
        self._flash(f"Graph saved: {path}")

    def _save_log(self) -> None:
        path = filedialog.asksaveasfilename(
            defaultextension=".txt", initialfile="tcp_game_log.txt",
            filetypes=[("Text file", "*.txt")])
        if not path:
            return
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(self._log_text())
        self._flash(f"Log saved: {path}")

    def _log_text(self) -> str:
        game = self.peer.game
        lines = [f"TCP Game log – written by the {self.role} program "
                 f"(Player {self.side})", ""]
        lines += [text for _tag, text in game.log]
        lines += ["", f"Final score: {game.score_text()}", "",
                  "Events exchanged (replayable):"]
        lines += [f"  {i}  {ev}" for i, ev in enumerate(game.events)]
        return "\n".join(lines) + "\n"

    # refresh
    def _tick(self) -> None:
        peer = self.peer
        peer.pump()
        if peer.version != self._seen:
            self._seen = peer.version
            self._refresh()
        self._update_timer()
        self.after(50, self._tick)

    def _refresh(self) -> None:
        peer, game = self.peer, self.peer.game
        self.score_var.set(f"A  {game.score['A']}  :  {game.score['B']}  B")
        timeline.draw_tk(self.canvas, game.records, self.scale, FONT)
        self.canvas.yview_moveto(1.0)

        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        for tag, text in game.log:
            self.log.insert("end", text + "\n", tag)
        self.log.configure(state="disabled")
        self.log.see("end")
        self.banner.configure(text=next(
            (text for tag, text in reversed(game.log)
             if tag in ("result", "time")), ""))
        if game.limit != self._limit_shown:     # do not disturb typing
            self._limit_shown = game.limit
            self.limit_box.set(game.limit)

        if peer.notices:
            self._flash(peer.notices[-1])
            peer.notices.clear()
        if peer.closed:
            self.status.configure(text="Game over", foreground=GREY)
        elif not peer.ready:
            self.status.configure(text="Connecting …", foreground=GREY)
        elif peer.my_turn():
            self.status.configure(text="Your move", foreground=GREEN)
        else:
            self.status.configure(text="Waiting for the other player …",
                                  foreground=GREY)
        state = "normal" if peer.my_turn() else "disabled"
        self.send_btn.configure(state=state)
        self.error_btn.configure(state=state,
                                 bg=RED if state == "normal" else "#E59AA6")

        if self.opts.debug:
            name = f"tcpgame_debug_{self.side}.log"
            with open(name, "w", encoding="utf-8") as fh:
                fh.write("\n".join(game.debug) + "\n")

    def _update_timer(self) -> None:
        peer = self.peer
        if peer.closed or not peer.ready:
            self.timer_label.configure(text="")
            return
        if not peer.clock_running():
            self.timer_label.configure(
                text="The clock starts with the first packet\n"
                     f"limit {peer.game.limit} s", foreground=GREY)
            return
        left = max(0.0, peer.remaining())
        whole = int(math.ceil(left))
        self.timer_label.configure(
            text=f"Time to respond  {whole // 60}:{whole % 60:02d}\n"
                 f"limit {peer.game.limit} s",
            foreground=RED if left < 10 else GREY)

    def _quit(self) -> None:
        if self.listener is not None:
            self.listener.close()
        if self.peer is not None:
            self.peer.close()
        if self.machine_stop is not None:
            self.machine_stop.set()
        self.destroy()


# entry point
def parse_args(role: str, argv=None):
    ap = argparse.ArgumentParser(
        prog=f"{role}.py",
        description=f"TCP Game, {role} program (Player "
                    f"{'A, listens' if role == 'server' else 'B, connects'}).")
    if role == "client":
        ap.add_argument("--host", default="127.0.0.1",
                        help="address of the server program")
    ap.add_argument("--port", type=int, default=net.DEFAULT_PORT)
    ap.add_argument("--limit", type=int, default=DEFAULT_LIMIT,
                    help="response time limit in seconds (default 60)")
    ap.add_argument("--auto", action="store_true",
                    help="preselect auto mode (human vs. machine)")
    ap.add_argument("--machine", action="store_true",
                    help="run this program as the machine player, without a "
                         "window, so that it can sit on another computer")
    ap.add_argument("--no-traps", action="store_true",
                    help="machine never sends impossible packets")
    ap.add_argument("--no-loss", action="store_true",
                    help="machine never pretends a packet was lost")
    ap.add_argument("--no-vary", action="store_true",
                    help="machine uses length --max-len and rwnd 100 only")
    ap.add_argument("--max-len", type=int, default=FIXED_LENGTH,
                    help="largest packet the machine sends "
                         f"(1-{MAX_LEN_LIMIT}, default {FIXED_LENGTH})")
    ap.add_argument("--debug", action="store_true",
                    help="write the validity verdict of every packet to "
                         "tcpgame_debug_<side>.log")
    opts = ap.parse_args(argv)
    if not 1 <= opts.max_len <= MAX_LEN_LIMIT:
        ap.error(f"--max-len must be between 1 and {MAX_LEN_LIMIT}")
    if role == "server":
        opts.host = ""
    return opts


def main(role: str, argv=None) -> None:
    opts = parse_args(role, argv)
    if opts.machine:
        side = "A" if role == "server" else "B"
        bot = Bot(side, not opts.no_traps, not opts.no_loss, not opts.no_vary,
                  max_len=opts.max_len)
        if role == "server":
            print(f"Machine player A: waiting for the client on port "
                  f"{opts.port} ...")
            conn = net.accept(net.listen(opts.port))
        else:
            print(f"Machine player B: connecting to {opts.host}:{opts.port} "
                  f"...")
            conn = net.connect(opts.host, opts.port)
        print(f"Connected (max packet length {opts.max_len}). "
              f"Press Ctrl+C to stop.")

        def echo(text: str) -> None:    # some consoles cannot print these
            print(text.replace("→", "->").replace("–", "-")
                  .encode("ascii", "replace").decode("ascii"), flush=True)

        try:
            run_machine(conn, side, bot, opts.limit, echo=echo)
        except KeyboardInterrupt:
            conn.close()
        return

    if sys.platform == "win32":             # sharp text on scaled displays
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
    App(role, opts).mainloop()
