"""The demo window: both warehouses side by side, each method listing its options as it decides."""
import multiprocessing as mp
import queue
import random
import sys
import tkinter as tk
import traceback
from tkinter import font as tkfont
from tkinter import ttk

BG, PANEL, INK, SOFT, LINE = "#0f0e0c", "#1a1815", "#ece5d8", "#a89e8d", "#332f28"
AISLE, RACK, POD, WANT = "#232019", "#3a3328", "#8a6f4b", "#e8b04a"
STATION, BAY, SPILL, GOOD, BAD = "#4a90bd", "#5c5320", "#b06fd0", "#7dbb76", "#e08790"
ROBOT, PICKER, HUMAN = "#f2f2f2", "#7cc4ea", "#ff9e6b"
SIDES = [("fifo", "Built-in dispatcher (FIFO)", "#a9b8ff"), ("mpc", "Our method", "#57c2a0")]
# The same four questions answered for each method: this is the whole difference between the two sides.
RULES = {
    "fifo": (("Starts from", "the next order in line"), ("Ranks by", "which robot is closest"),
             ("Adjusts itself", "never"), ("Battery", "never runs out")),
    "mpc": (("Starts from", "the robot that is free"), ("Ranks by", "value earned in imagined futures"),
            ("Adjusts itself", "every 50 steps"), ("Battery", "drains, must charge")),
}
SAME = "Same for both: floor, orders, deadlines, spills, robots and pickers.  Different: how each one decides, summed up under its name."
DECISIONS = ("pick", "charge", "tune")


def worker(arm, regime, day, floor, warehouse, out):
    """Runs one method in its own process and streams what it does as it does it."""
    try:
        import exp_m5_bench as bench
        from recorder import Recorder
        bench.CONFIG, bench.DISTURB, bench.JANITOR = warehouse, floor != "clean", floor == "janitor"
        out.put(("done", bench.one((arm, regime, day), Recorder(lambda k, p: out.put((k, p))))))
    except Exception:
        out.put(("error", traceback.format_exc()))


class Side:
    """One method: its floor, its running commentary, and the options behind the latest decision."""

    def __init__(self, app, parent, arm, title, color):
        self.app, self.arm, self.color = app, arm, color
        self.layout, self.frames, self.row, self.out = None, [], None, None
        self.box = tk.Frame(parent, bg=PANEL, highlightthickness=1, highlightbackground=LINE)
        head = tk.Frame(self.box, bg=PANEL)
        head.pack(fill="x", padx=12, pady=(8, 4))
        tk.Label(head, text=title, bg=PANEL, fg=color, font=app.f_title).pack(side="left")
        self.score = tk.Label(head, text="", bg=PANEL, fg=INK, font=app.f_title)
        self.score.pack(side="right")
        rules = tk.Frame(self.box, bg=PANEL)
        rules.pack(fill="x", padx=12, pady=(0, 6))
        rules.columnconfigure((1, 3), weight=1, uniform="rule")
        for i, (k, v) in enumerate(RULES[arm]):
            tk.Label(rules, text=k, bg=PANEL, fg=SOFT, font=app.f_text).grid(row=i // 2, column=i % 2 * 2, sticky="w")
            tk.Label(rules, text=v, bg=PANEL, fg=color, font=app.f_bold).grid(
                row=i // 2, column=i % 2 * 2 + 1, sticky="w", padx=(8, 12))
        body = tk.Frame(self.box, bg=PANEL)
        body.pack(fill="both", expand=True, padx=12, pady=(0, 10))
        self.cv = tk.Canvas(body, bg=AISLE, highlightthickness=0, width=300)
        self.cv.pack(side="left", fill="y")
        right = tk.Frame(body, bg=PANEL)
        right.pack(side="left", fill="both", expand=True, padx=(12, 0))
        self.bars = tk.Canvas(right, bg=PANEL, highlightthickness=0, height=app.line * 8)
        self.bars.pack(side="bottom", fill="x", pady=(8, 0))
        self.feed = tk.Text(right, bg=BG, fg=INK, font=app.f_text, wrap="word", relief="flat", width=20,
                            height=5, padx=10, pady=8, highlightthickness=0, cursor="arrow", spacing2=2)
        self.feed.pack(side="top", fill="both", expand=True)
        for tag, fg in dict(when=SOFT, pick=color, charge="#e6c34a", tune="#c9a4e8", note=SPILL, good=GOOD,
                            bad=BAD, plain=INK, old=SOFT, win=color).items():
            self.feed.tag_configure(tag, foreground=fg)
        for tag in ("pick", "charge", "tune", "note"):
            self.feed.tag_configure(tag, font=app.f_bold)
        self.feed.configure(state="disabled")
        self.feed.bind("<Configure>", lambda e: self.feed.see("end"))
        self.bars.bind("<Configure>", lambda e: self.draw_bars())
        self.cv.bind("<Configure>", lambda e: app.root.after_idle(self.redraw))
        self.frame, self.thought, self.typing = None, None, []

    # ---- data ---------------------------------------------------------------------------------
    def begin(self, *job):
        self.stop()
        self.layout, self.frames, self.row = None, [], None
        self.clear()
        self.out = mp.Queue()
        self.proc = mp.Process(target=worker, args=(self.arm,) + job + (self.out,), daemon=True)
        self.proc.start()

    def stop(self):
        if self.out is not None:
            self.proc.terminate()
            self.out = None

    def pull(self):
        while self.out is not None:
            try:
                kind, data = self.out.get_nowait()
            except queue.Empty:
                return
            if kind == "start":
                self.layout = data
                self.resize()
            elif kind == "frame":
                self.frames.append(data)
            elif kind == "done":
                self.row = data
            else:
                self.app.fail(data)

    # ---- running commentary -------------------------------------------------------------------
    def clear(self):
        self.frame, self.thought, self.typing = None, None, []
        self.feed.configure(state="normal")
        self.feed.delete("1.0", "end")
        self.feed.configure(state="disabled")
        self.bars.delete("all")
        self.cv.delete("all")
        self.score.configure(text="")

    def say(self, t, th, live=True):
        """Queue one explanation; it is written out word by word when `live`."""
        self.flush()
        self.put("%sstep %d  " % ("\n\n" if self.feed.index("end-1c") != "1.0" else "", t), "when")
        if th["head"]:
            self.put(th["head"] + "\n", th["kind"])
        tag = th["kind"] if th["kind"] in ("good", "bad") else "plain"
        self.typing = []
        lines = list(th.get("lines") or [(th["text"], tag)])
        if th.get("bars"):                                     # the choice waits for the ranking
            line, tag = lines.pop()
            self.verdict = ("\n" + line, tag)
        for i, (line, tag) in enumerate(lines):
            words = line.split(" ")
            self.typing += [((("\n" if i else "") if k == 0 else " ") + w, tag) for k, w in enumerate(words)]
        if th["kind"] in DECISIONS:
            self.thought, self.sorted = th, 0.0 if th["bars"] else 1.0
            self.draw_bars()
        if not live:
            self.flush()

    def put(self, text, tag):
        self.feed.configure(state="normal")
        self.feed.insert("end", text, tag)
        self.feed.configure(state="disabled")
        self.feed.see("end")

    def type_some(self, n):
        for text, tag in self.typing[:n]:
            self.put(text, tag)
        del self.typing[:n]

    def flush(self):
        self.type_some(len(self.typing))
        self.rank_some(1)

    def rank_some(self, dt):
        """After the options are written out, score them one at a time, then announce the choice."""
        if self.thought and self.thought["bars"] and not self.typing and self.sorted < 1:
            self.sorted = min(1.0, self.sorted + dt)
            self.draw_bars()
            if self.sorted >= 1:
                self.put(*self.verdict)

    sorted, verdict = 1.0, ("", "win")

    def draw_bars(self):
        """A leaderboard: each option is scored in the order it was tried and slides into its place."""
        c, th = self.bars, self.thought
        c.delete("all")
        if not th or not th["bars"]:
            return
        h, w, font, bars = self.app.line, max(c.winfo_width(), 200), self.app.f_small, th["bars"]
        size = self.app.f_small_obj.measure
        done = self.sorted >= 1
        at = min(self.sorted * (len(bars) + 1), len(bars) - 1e-6)  # the last share holds the full ranking
        new, part = int(at), min(1.0, (at - int(at)) * 2)
        seen = bars[:new + 1]
        c.create_text(0, 2, anchor="nw", fill=SOFT, font=font, text="%s by %s" % (
            "Ranked" if done else "Scoring %d of %d" % (new + 1, len(bars)), th["title"]))
        x0 = min(w * 0.68, size("6.  ") + 10 + max(size(b[0]) for b in bars))
        room = w - x0 - size("earns 0000.0") - 10
        top = max(max(b[1] for b in bars), 1e-9)
        for i, (name, v, place) in enumerate(seen):
            rank = sum(b[2] < place for b in seen)
            before = min(6, new) if i == new else rank - (bars[new][2] < place)
            pos = before + (rank - before) * part
            if pos > 5.5:
                continue
            y, lead = h * (pos + 1.5), rank == 0
            ink = INK if lead or (i == new and not done) else SOFT
            long = max(2, room * max(v, 0) / top)
            c.create_text(0, y, text="%d." % (rank + 1), anchor="w", fill=ink, font=font)
            c.create_text(size("6.  "), y, text=name, anchor="w", fill=ink, font=font)
            c.create_rectangle(x0, y - h * .3, x0 + long, y + h * .3, width=0,
                               fill=self.color if lead else SOFT if i == new and not done else LINE)
            c.create_text(x0 + long + 6, y, anchor="w", font=font, fill=ink, text=th["unit"] % v)

    # ---- the floor ----------------------------------------------------------------------------
    def resize(self):
        if not self.layout:
            return
        L, hgt = self.layout, self.cv.winfo_height()
        self.s = max(8, min(hgt / L["H"], self.app.root.winfo_width() * 0.27 / L["W"]))
        self.cv.configure(width=int(self.s * L["W"]))
        self.cv.delete("all")
        s = self.s
        for x, y in L["racks"]:
            self.cv.create_rectangle(x * s, y * s, (x + 1) * s, (y + 1) * s, fill=RACK, outline=AISLE)
        for x, y in L["bays"]:
            self.cv.create_rectangle(x * s, y * s, (x + 1) * s, (y + 1) * s, fill=BAY, outline=AISLE)
        for x, y in L["goals"]:
            self.cv.create_rectangle(x * s, y * s, (x + 1) * s, (y + 1) * s, fill=STATION, outline=AISLE)

    def redraw(self):
        self.resize()
        if self.frame:
            self.show(self.frame)

    def show(self, f):
        self.frame = f
        c, s = self.cv, self.s
        c.delete("dyn")

        def cell(x, y, pad, **kw):
            c.create_rectangle((x + pad) * s, (y + pad) * s, (x + 1 - pad) * s, (y + 1 - pad) * s,
                               tags="dyn", **kw)
        wanted = set(f["wanted"])
        for x, y in f["pods"]:
            cell(x, y, .14, fill=WANT if (x, y) in wanted else POD, width=0)
        for x, y in self.layout["bays"]:
            c.create_text((x + .5) * s, (y + .5) * s, text="\u26a1", fill="#ffe27a", tags="dyn",
                          font=("Segoe UI Symbol", -int(s * .62)))
        for x, y, known in f["spills"]:
            if known:
                cell(x, y, .06, fill=SPILL, width=0)
            else:
                cell(x, y, .1, outline=SPILL, dash=(3, 2), width=2)
        for (x, y), g in zip(f["pos"], f["goals"]):
            if g and (g[0], g[1]) != (x, y):
                c.create_line((x + .5) * s, (y + .5) * s, (g[0] + .5) * s, (g[1] + .5) * s, fill="#55503f",
                              tags="dyn")
        th = self.thought
        if th and th["kind"] == "pick" and self.app.t - self.said_at < 6:
            links = list(enumerate(((f["pos"][r], spot) for r, spot in th["links"]), 1))
            for n, ((ax, ay), (bx, by)) in reversed(links):    # the top three options, the choice on top
                c.create_line((ax + .5) * s, (ay + .5) * s, (bx + .5) * s, (by + .5) * s, arrow="last",
                              fill=self.color if n == 1 else INK, width=3 if n == 1 else 1, tags="dyn")
                cell(bx, by, 0, outline=self.color if n == 1 else INK, width=3 if n == 1 else 1)
            self.badges = links
        else:
            self.badges = []
        small = ("Segoe UI", -max(8, int(s * .5)), "bold")
        robots = {p for p, n in zip(f["pos"], self.layout["names"]) if n.startswith("Robot")}
        for i, (x, y) in enumerate(f["pos"]):
            name = self.layout["names"][i]
            n, cx, cy = name.split()[1], (x + .5) * s, (y + .5) * s
            if name.startswith("Picker"):
                shared = (x, y) in robots                  # working together: tuck it into the corner
                r = s * (.2 if shared else .34)
                cx, cy = (cx + s * .3, cy + s * .3) if shared else (cx, cy)
                c.create_polygon(cx, cy - r, cx + r, cy + r, cx - r, cy + r, fill=PICKER, outline="#111",
                                 tags="dyn")
            else:
                if f["carry"][i]:
                    cell(x, y, .02, fill=WANT, width=0)
                r = s * .38
                low = f["battery"] and f["battery"][i] < .15
                c.create_oval(cx - r, cy - r, cx + r, cy + r, fill=ROBOT, outline=BAD if low else "#222",
                              width=3 if low else 1, tags="dyn")
                c.create_text(cx, cy, text=n, fill="#111", font=small, tags="dyn")
        for n, ((ax, ay), (bx, by)) in reversed(self.badges):
            cx, cy, r = ((ax + bx) / 2 + .5) * s, ((ay + by) / 2 + .5) * s, s * .4
            c.create_rectangle(cx - r, cy - r, cx + r, cy + r, outline="#111", tags="dyn",
                               fill=self.color if n == 1 else INK)
            c.create_text(cx, cy, text=str(n), fill="#111", font=small, tags="dyn")
        if f["janitor"]:
            x, y, mopping = f["janitor"]
            if (x, y) in robots:
                c.create_rectangle(x * s, y * s, (x + .4) * s, (y + .4) * s, fill=HUMAN, tags="dyn")
            else:
                cell(x, y, .16, fill=HUMAN, width=0)
                c.create_text((x + .5) * s, (y + .5) * s, text="M" if mopping else "J", fill="#111",
                              font=small, tags="dyn")
        self.score.configure(text="%d value   %d delivered" % (round(f["value"]), f["delivered"]))

    said_at = -99


class App:
    def __init__(self, floors, orders, published, start=None, warehouse="large-8-6"):
        if sys.platform == "win32":
            import ctypes
            try:
                ctypes.windll.shcore.SetProcessDpiAwareness(1)
            except (AttributeError, OSError):
                pass
        self.floors, self.orders, self.published, self.warehouse = floors, orders, published, warehouse
        self.root = root = tk.Tk()
        root.title("Warehouse robots: how each method thinks")
        root.configure(bg=BG)
        fam = "Segoe UI" if "Segoe UI" in tkfont.families() else "TkDefaultFont"
        self.f_title, self.f_bold = (fam, 13, "bold"), (fam, 11, "bold")
        self.f_text, self.f_small = (fam, 11), (fam, 9)
        self.f_small_obj = tkfont.Font(font=self.f_small)
        self.line = self.f_small_obj.metrics("linespace") + 5
        self.t, self.beat, self.wait, self.playing, self.running = -1, 0, 0.0, True, False
        self._style(fam)
        self._controls(start)
        mid = tk.Frame(root, bg=BG)
        self.status = tk.Label(root, bg=BG, fg=INK, font=self.f_bold, anchor="w")
        self.status.pack(side="bottom", fill="x", padx=14, pady=(2, 10))
        self._legend()
        tk.Label(root, text=SAME, bg=BG, fg=INK, font=self.f_text, anchor="w").pack(
            side="top", fill="x", padx=14, pady=(0, 6))
        mid.pack(fill="both", expand=True, padx=10)
        mid.columnconfigure((0, 1), weight=1, uniform="side")
        mid.rowconfigure(0, weight=1)
        self.sides = [Side(self, mid, *s) for s in SIDES]
        for i, s in enumerate(self.sides):
            s.box.grid(row=0, column=i, sticky="nsew", padx=4)
        w, h = root.winfo_screenwidth(), root.winfo_screenheight()
        k = max(1.0, root.winfo_fpixels("1i") / 96)        # screen scaling, e.g. 2.0 at 200%
        ww, hh = min(int(1500 * k), int(w * .97)), min(int(940 * k), int(h * .86))
        root.geometry("%dx%d+%d+%d" % (ww, hh, (w - ww) // 2, int(h * .02)))
        root.minsize(min(int(1150 * k), ww), min(int(560 * k), hh))
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.status.configure(text="Choose a day and press Start. Both methods get the same orders and spills.")
        if start:
            root.after(300, self.start)
        root.after(50, self.tick)

    # ---- controls -----------------------------------------------------------------------------
    def _style(self, fam):
        st = ttk.Style()
        st.theme_use("clam")
        st.configure("TCombobox", fieldbackground=PANEL, background=LINE, foreground=INK, arrowcolor=INK,
                     bordercolor=LINE, lightcolor=LINE, darkcolor=LINE)
        st.map("TCombobox", fieldbackground=[("readonly", PANEL)], foreground=[("readonly", INK)],
               selectbackground=[("readonly", PANEL)], selectforeground=[("readonly", INK)])
        for k, v in (("background", PANEL), ("foreground", INK), ("selectBackground", LINE),
                     ("selectForeground", INK)):
            self.root.option_add("*TCombobox*Listbox." + k, v)
        st.configure("Horizontal.TScale", background=BG, troughcolor=LINE)

    def _button(self, parent, text, cmd, strong=False):
        return tk.Button(parent, text=text, command=cmd, font=self.f_bold if strong else self.f_text,
                         bg=SIDES[1][2] if strong else LINE, fg="#0f0e0c" if strong else INK, relief="flat",
                         activebackground=SOFT, padx=12, pady=2, cursor="hand2", disabledforeground=SOFT)

    def _controls(self, start):
        bar = tk.Frame(self.root, bg=BG)
        bar.pack(side="top", fill="x", padx=14, pady=(10, 8))

        def label(text):
            tk.Label(bar, text=text, bg=BG, fg=SOFT, font=self.f_text).pack(side="left", padx=(0, 6))
        day, floor, orders = start or (None, "clean", "wave")
        label("Floor")
        self.floor = ttk.Combobox(bar, state="readonly", width=27, font=self.f_text,
                                  values=[v[0] for v in self.floors.values()])
        self.floor.current(list(self.floors).index(floor))
        self.floor.pack(side="left", padx=(0, 14))
        label("Orders")
        self.order = ttk.Combobox(bar, state="readonly", width=20, font=self.f_text,
                                  values=["all known at the start", "arrive during the day"])
        self.order.current(list(self.orders).index(orders))
        self.order.pack(side="left", padx=(0, 14))
        label("Day (1-144)")
        self.day = tk.Entry(bar, width=4, font=self.f_text, bg=PANEL, fg=INK, insertbackground=INK,
                            relief="flat", justify="center", highlightthickness=1, highlightbackground=LINE)
        self.day.insert(0, str(day or random.randint(1, 144)))
        self.day.pack(side="left", padx=(0, 10), ipady=2)
        self.day.bind("<Return>", lambda e: self.start())
        self._button(bar, "Start", self.start, True).pack(side="left", padx=(0, 22))
        self.play = self._button(bar, "Pause", self.toggle)
        self.play.configure(width=6)
        self.play.pack(side="left", padx=(0, 6))
        self._button(bar, "Next decision", self.next_decision).pack(side="left", padx=(0, 14))
        label("Speed")
        self.speed = ttk.Scale(bar, from_=0, to=1, value=.35, length=130)
        self.speed.pack(side="left")

    def _legend(self):
        row = tk.Frame(self.root, bg=BG)
        row.pack(side="bottom", fill="x", padx=14, pady=(6, 0))
        for color, text in ((WANT, "shelf with orders"), (POD, "other shelf"), (STATION, "delivery station"),
                            ("#ffe27a", "charger"), (ROBOT, "robot (red ring: low battery)"), (PICKER, "picker"),
                            (SPILL, "spill (dashed: not seen yet)"), (HUMAN, "janitor (M: mopping)")):
            tk.Label(row, text="\u25a0", bg=BG, fg=color, font=self.f_text).pack(side="left")
            tk.Label(row, text=text, bg=BG, fg=SOFT, font=self.f_small).pack(side="left", padx=(2, 12))

    def start(self):
        s = self.day.get().strip()
        if not (s.isdigit() and 1 <= int(s) <= 144):
            self.status.configure(text="Day must be a number from 1 to 144.", fg=BAD)
            return
        self.job = (int(s), list(self.floors)[self.floor.current()], list(self.orders)[self.order.current()])
        day, floor, orders = self.job
        for side in self.sides:
            side.said_at = -99
            side.begin(self.orders[orders][1], day, floor, self.warehouse)
        self.t, self.beat, self.wait, self.running = -1, 0, 0.0, True
        self.resume(True)
        self.status.configure(text="Setting up the warehouse...", fg=INK)

    def toggle(self):
        self.resume(not self.playing)

    def resume(self, on):
        self.playing = on
        self.play.configure(text="Pause" if on else "Play")

    def next_decision(self):
        """Jump to the next moment either method decides something, then pause to read it."""
        if not self.running:
            return
        self.resume(False)
        for side in self.sides:
            side.flush()
        while True:
            moved = self.advance()
            if moved != "step":
                return                              # "beat" shows the next decision; None: nothing yet

    def fail(self, text):
        self.running = False
        for side in self.sides:
            side.stop()
        self.status.configure(text="A run stopped with an error: " + text.strip().splitlines()[-1], fg=BAD)
        if sys.stderr:
            print(text, file=sys.stderr)

    def close(self):
        for side in self.sides:
            side.stop()
        self.root.destroy()

    # ---- playback -----------------------------------------------------------------------------
    def decisions(self, side):
        return [x for x in side.frames[self.t]["thoughts"] if x["kind"] in DECISIONS]

    def advance(self):
        """Show the next decision of this step, or else the next step. Returns "beat", "step" or None."""
        if self.t >= 0:
            due = [(s, self.decisions(s)) for s in self.sides]
            if any(len(d) > self.beat for _, d in due):
                for s, d in due:
                    if len(d) > self.beat:
                        s.said_at = self.t
                        s.say(self.t + 1, d[self.beat])
                        s.show(s.frame)
                self.beat += 1
                return "beat"
        if any(len(s.frames) <= self.t + 1 for s in self.sides):
            return None
        self.t, self.beat = self.t + 1, 0
        for s in self.sides:
            s.flush()
            f = s.frames[self.t]
            for x in f["thoughts"]:
                if x["kind"] not in DECISIONS:
                    s.say(self.t + 1, x, live=False)
            s.show(f)
        self.report()
        return "step"

    def report(self):
        a, b = (round(s.frame["value"]) for s in self.sides)
        lead = ("Level so far." if a == b else "Our method is %s by %d value." %
                ("ahead" if b > a else "behind", abs(b - a)))
        text = "Step %d of 500.  %s" % (self.t + 1, lead)
        if self.t + 1 == 500:
            day, floor, orders = self.job
            pct = " (%+.0f%%)" % (100 * (b / a - 1)) if a else ""
            text = "Day %d finished.  %d against %d%s." % (day, b, a, pct)
            if self.warehouse == "large-8-6":
                pub = self.published(floor, self.orders[orders][1])
                days = [d for m, d in pub if m == "mpc"]
                f, m = (sum(pub[(k, d)] for d in days) for k in ("fifo", "mpc"))
                text += "  One day is noisy: over all %d published days like this, our method earns %+.1f%%." % (
                    len(days), 100 * (m / f - 1))
        self.status.configure(text=text, fg=INK)

    def tick(self):
        dt = 0.033
        try:
            if self.running:
                for s in self.sides:
                    s.pull()
            v = self.speed.get()
            rate = 1.5 * 20 ** v                              # steps per second: 1.5 to 30
            hold = 0 if v > .97 else 8.0 * .12 ** v           # seconds to read a decision: 8 to 1
            writing = ranking = False
            for s in self.sides:
                if s.typing:
                    writing = True
                    s.credit = getattr(s, "credit", 0) + dt * 60 / max(hold * .65, .3)
                    s.type_some(int(s.credit))
                    s.credit -= int(s.credit)
                elif s.thought and s.thought["bars"] and s.sorted < 1:
                    ranking = True
                    s.rank_some(dt / max(hold * .6, .05))
            if self.running and self.playing:
                self.wait -= dt
                if self.wait <= 0 and not ((writing or ranking) and hold):
                    got = self.advance()
                    self.wait = {"beat": hold, "step": 1 / rate}.get(got, .1)
                    if got is None and self.t >= 0 and self.t + 1 < 500:
                        self.status.configure(text="Step %d of 500.  Our method is imagining futures..."
                                                   % (self.t + 1))
        finally:
            if self.root.winfo_exists():
                self.root.after(int(dt * 1000), self.tick)


def open_window(*args, **kw):
    App(*args, **kw).root.mainloop()
