# desktop app: build, polish, stress test and repair the timetable with buttons

import queue
import random
import threading
import tkinter as tk
from tkinter import scrolledtext, ttk

from timetable.constraints import hard_violations, penalty
from timetable.csp import solve
from timetable.dfs_repair import repair
from timetable.display import cell_map, course_colour
from timetable.hill_climb import anneal, climb_with_restarts
from timetable.loader import load_problem
from timetable.minimax import StressGame, all_disruptions, stress_report
from timetable.models import NO_DISRUPTION
from main import DATASETS

DEAD = "#9ca3af"
EMPTY = "#ffffff"


class App(tk.Tk):
    # set up the window and load the sample data
    def __init__(self):
        super().__init__()
        self.title("Resilient Smart Timetable")
        self.geometry("1320x780")
        self.minsize(1100, 650)
        self.problem = None
        self.base = None        # the timetable before any disruption
        self.shown = None       # what's on screen right now
        self.dis = None         # disruption currently applied
        self.moved = set()
        self.report = None
        self.disruptions = []
        self.busy = False
        self.results = queue.Queue()
        self._build_ui()
        self.load_data()

    # all the widgets
    def _build_ui(self):
        style = ttk.Style(self)
        style.configure("TButton", padding=(10, 5))
        bar = ttk.Frame(self, padding=8)
        bar.pack(fill="x")

        ttk.Label(bar, text="dataset").pack(side="left")
        self.data_var = tk.StringVar(value="sample")
        box = ttk.Combobox(bar, textvariable=self.data_var, values=list(DATASETS), width=8, state="readonly")
        box.pack(side="left", padx=(4, 12))
        box.bind("<<ComboboxSelected>>", lambda e: self.load_data())

        self.buttons = []
        for text, cmd in [("1  Build (CSP)", self.do_build), ("2  Polish (Hill climb)", self.do_polish),
                          ("3  Stress test (Minimax)", self.do_stress), ("Run all", self.do_all)]:
            b = ttk.Button(bar, text=text, command=cmd)
            b.pack(side="left", padx=3)
            self.buttons.append(b)
        self.status = ttk.Label(bar, text="", foreground="#2563eb")
        self.status.pack(side="right")

        bar2 = ttk.Frame(self, padding=(8, 0, 8, 6))
        bar2.pack(fill="x")
        ttk.Label(bar2, text="disruption").pack(side="left")
        self.dis_var = tk.StringVar()
        self.dis_box = ttk.Combobox(bar2, textvariable=self.dis_var, width=52, state="readonly")
        self.dis_box.pack(side="left", padx=4)
        self.method_var = tk.StringVar(value="iddfs")
        ttk.Radiobutton(bar2, text="IDDFS", value="iddfs", variable=self.method_var).pack(side="left")
        ttk.Radiobutton(bar2, text="DFS", value="dfs", variable=self.method_var).pack(side="left")
        b = ttk.Button(bar2, text="4  Hit + Repair (DFS)", command=self.do_repair)
        b.pack(side="left", padx=6)
        self.buttons.append(b)
        b = ttk.Button(bar2, text="Undo disruption", command=self.undo)
        b.pack(side="left")
        self.buttons.append(b)

        bar3 = ttk.Frame(self, padding=(8, 0, 8, 6))
        bar3.pack(fill="x")
        ttk.Label(bar3, text="view").pack(side="left")
        self.kind_var = tk.StringVar(value="section")
        kind = ttk.Combobox(bar3, textvariable=self.kind_var, values=["section", "room", "faculty"],
                            width=9, state="readonly")
        kind.pack(side="left", padx=4)
        kind.bind("<<ComboboxSelected>>", lambda e: self._fill_who())
        self.who_var = tk.StringVar()
        self.who_box = ttk.Combobox(bar3, textvariable=self.who_var, width=24, state="readonly")
        self.who_box.pack(side="left", padx=4)
        self.who_box.bind("<<ComboboxSelected>>", lambda e: self.draw())
        self.scores = ttk.Label(bar3, text="", font=("Segoe UI", 10, "bold"))
        self.scores.pack(side="right")

        body = ttk.PanedWindow(self, orient="horizontal")
        body.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        self.grid_frame = ttk.Frame(body, padding=4)
        body.add(self.grid_frame, weight=3)
        self.log_box = scrolledtext.ScrolledText(body, width=60, font=("Consolas", 9), wrap="word")
        body.add(self.log_box, weight=2)

    # write a line in the log panel
    def log(self, text=""):
        self.log_box.insert("end", text + "\n")
        self.log_box.see("end")

    # run slow work on a thread so the window doesn't freeze
    def run_bg(self, label, work, done):
        if self.busy:
            return
        self.busy = True
        self.status.config(text=f"working: {label} ...")
        for b in self.buttons:
            b.state(["disabled"])

        def worker():
            try:
                self.results.put(("ok", work()))
            except Exception as exc:  # show the error instead of dying silently
                self.results.put(("err", exc))

        threading.Thread(target=worker, daemon=True).start()
        self.after(100, lambda: self._poll(done))

    # check if the background job finished
    def _poll(self, done):
        try:
            kind, value = self.results.get_nowait()
        except queue.Empty:
            self.after(100, lambda: self._poll(done))
            return
        self.busy = False
        self.status.config(text="")
        for b in self.buttons:
            b.state(["!disabled"])
        if kind == "err":
            self.log(f"error: {value}")
        else:
            done(value)

    # load the chosen dataset and clear everything
    def load_data(self):
        self.problem = load_problem(DATASETS[self.data_var.get()])
        self.base = self.shown = self.dis = self.report = None
        self.moved = set()
        self.dis_box.config(values=[])
        self.dis_var.set("")
        self.log_box.delete("1.0", "end")
        p = self.problem
        self.log(f"loaded {self.data_var.get()}: {len(p.sessions)} classes, {len(p.rooms)} rooms, "
                 f"{len(p.faculty)} teachers, {len(p.sections)} sections")
        self._fill_who()

    # refill the second view dropdown (which section / room / teacher)
    def _fill_who(self):
        p = self.problem
        kind = self.kind_var.get()
        if kind == "section":
            vals = list(p.sections)
        elif kind == "room":
            vals = list(p.rooms)
        else:
            vals = [f"{f.id} {f.name}" for f in p.faculty.values()]
        self.who_box.config(values=vals)
        self.who_var.set(vals[0])
        self.draw()

    # draw the timetable grid for the current view
    def draw(self):
        for w in self.grid_frame.winfo_children():
            w.destroy()
        p = self.problem
        kind = self.kind_var.get()
        who = self.who_var.get().split()[0]
        tk.Label(self.grid_frame, text="", width=6).grid(row=0, column=0)
        for c, per in enumerate(p.periods, 1):
            tk.Label(self.grid_frame, text=per, font=("Segoe UI", 10, "bold")).grid(row=0, column=c, sticky="nsew")
        for r, day in enumerate(p.days, 1):
            tk.Label(self.grid_frame, text=day, font=("Segoe UI", 10, "bold")).grid(row=r, column=0, sticky="nsew")
        for i in range(1, len(p.periods) + 1):
            self.grid_frame.columnconfigure(i, weight=1, uniform="col")
        for i in range(1, len(p.days) + 1):
            self.grid_frame.rowconfigure(i, weight=1, uniform="row")

        cmap = cell_map(p, self.shown or {}, who, kind)
        done = set()
        for d in range(len(p.days)):
            for per in range(len(p.periods)):
                if (d, per) in done:
                    continue
                if (d, per) in cmap:
                    sid, s, spot = cmap[(d, per)]
                    span = s.length if spot.period == per else 1
                    done.update((d, per + k) for k in range(span))
                    other = spot.room if kind != "room" else p.faculty[s.faculty].name
                    text = f"{s.course}\n{p.courses[s.course].name}\n{other}"
                    bg = course_colour(p, s.course)
                    border = "#e11d48" if sid in self.moved else "#cbd5e1"
                    thick = 3 if sid in self.moved else 1
                else:
                    span, text, bg, border, thick = 1, "", EMPTY, "#e5e7eb", 1
                    if self._is_dead(kind, who, d, per):
                        text, bg = "unavailable", DEAD
                cell = tk.Label(self.grid_frame, text=text, bg=bg, font=("Segoe UI", 8), justify="center",
                                highlightthickness=thick, highlightbackground=border,
                                wraplength=95 * span, width=1)
                cell.grid(row=d + 1, column=per + 1, columnspan=span, sticky="nsew", padx=1, pady=1)
        self._update_scores()

    # true if the disruption kills this cell in the current view
    def _is_dead(self, kind, who, d, per):
        if not self.dis:
            return False
        if kind == "room":
            return (who, d, per) in self.dis.dead_rooms
        if kind == "faculty":
            return (who, d, per) in self.dis.dead_faculty
        return all((r, d, per) in self.dis.dead_rooms for r in self.problem.rooms)

    # score line on the right of the view bar
    def _update_scores(self):
        if not self.shown:
            self.scores.config(text="no timetable yet, press Build")
            return
        need_all = self.dis is None
        hard = len(hard_violations(self.problem, self.shown, self.dis or NO_DISRUPTION, need_all))
        soft = penalty(self.problem, self.shown)[0]
        res = f"   resilience: {self.report.resilience}/100" if self.report else ""
        self.scores.config(text=f"hard clashes: {hard}   soft penalty: {soft}{res}")

    # fill the disruption dropdown, worst first if we have a stress report
    def _fill_disruptions(self):
        if self.report:
            self.disruptions = [dis for _, dis, _ in self.report.rows]
            labels = [f"[{dmg:.0f}] {dis.label}" for dmg, dis, _ in self.report.rows]
        else:
            self.disruptions = all_disruptions(self.problem, self.base)
            labels = [d.label for d in self.disruptions]
        self.dis_box.config(values=labels)
        if labels:
            self.dis_box.current(0)

    # step 1 button
    def do_build(self, then=None):
        seed = random.randint(0, 9999)

        def work():
            return solve(self.problem, seed=seed)

        def done(res):
            tt, st = res
            if tt is None:
                self.log("csp: no valid timetable found")
                return
            self.base = self.shown = tt
            self.dis, self.report, self.moved = None, None, set()
            self.log(f"\n[1] CSP built a timetable (seed {seed}): {st.nodes} nodes, {st.backtracks} backtracks, "
                     f"AC-3 pruned {st.ac3_removed} values, {st.seconds:.2f}s")
            self.log(f"    soft penalty {penalty(self.problem, tt)[0]}")
            self._fill_disruptions()
            self.draw()
            if then:
                then()

        self.run_bg("csp", work, done)

    # step 2 button
    def do_polish(self, then=None):
        if not self.base:
            self.log("build a timetable first")
            return
        start = self.base

        def work():
            return climb_with_restarts(self.problem, start, restarts=5), anneal(self.problem, start)

        def done(res):
            hc, sa = res
            best = hc if hc.end_score <= sa.end_score else sa
            self.log(f"\n[2] hill climbing (5 restarts): {hc.start_score} -> {hc.end_score}  "
                     f"restarts: {', '.join(f'{b:.1f}' for _, b in hc.restarts)}")
            self.log(f"    simulated annealing: {sa.start_score} -> {sa.end_score}")
            self.log(f"    kept: {best.method}")
            parts = penalty(self.problem, best.timetable)[1]
            self.log("    " + ", ".join(f"{k} {v:.1f}" for k, v in parts.items()))
            self.base = self.shown = best.timetable
            self.dis, self.report, self.moved = None, None, set()
            self._fill_disruptions()
            self.draw()
            if then:
                then()

        self.run_bg("hill climbing", work, done)

    # step 3 button
    def do_stress(self, then=None):
        if not self.base:
            self.log("build a timetable first")
            return
        tt = self.base

        def work():
            rep = stress_report(self.problem, tt)
            plain = StressGame(self.problem, tt, depth=2, alphabeta=False).run()
            pruned = StressGame(self.problem, tt, depth=2, alphabeta=True).run()
            return rep, plain, pruned

        def done(res):
            rep, plain, pruned = res
            self.report = rep
            self.log(f"\n[3] stress test over {len(rep.rows)} disruptions")
            self.log(f"    RESILIENCE {rep.resilience}/100 (worst case), average {rep.average}/100, "
                     f"fully recovered {rep.recovered_pct}%")
            self.log(f"    minimax worst attack: {pruned.attack.label} (damage {pruned.value:.1f})")
            self.log(f"    nodes: {plain.nodes} plain vs {pruned.nodes} with alpha-beta "
                     f"({pruned.cutoffs} cutoffs), same answer: {plain.value == pruned.value}")
            self.log("    bottlenecks:")
            for dmg, dis, plan in rep.rows[:5]:
                lost = f", lost {', '.join(plan.unplaced)}" if plan.unplaced else ""
                self.log(f"      {dmg:5.1f}  {dis.label}{lost}")
            self._fill_disruptions()
            self._update_scores()
            if then:
                then()

        self.run_bg("minimax", work, done)

    # step 4 button
    def do_repair(self):
        if not self.base or not self.disruptions:
            self.log("build a timetable first")
            return
        idx = self.dis_box.current()
        if idx < 0:
            return
        dis = self.disruptions[idx]
        method = self.method_var.get()
        tt = self.base

        def work():
            return repair(self.problem, tt, dis, method)[0]

        def done(plan):
            p = self.problem
            state = "full recovery" if plan.found else f"partial, lost {', '.join(plan.unplaced)}"
            self.log(f"\n[4] {method.upper()} repair for: {dis.label}")
            self.log(f"    {state}, {len(plan.steps)} steps, {plan.bumps} bumps, {plan.nodes} nodes")
            for i, st in enumerate(plan.steps, 1):
                self.log(f"    {i}. {st.sid}: {p.spot_text(st.old)} -> {p.spot_text(st.new)} ({st.why})")
            self.dis = dis
            self.shown = plan.timetable
            self.moved = set(plan.moved(tt))
            self._jump_to_damage(dis)
            self.draw()

        self.run_bg("repair", work, done)

    # switch the view to whatever got hit, so the change is visible straight away
    def _jump_to_damage(self, dis):
        if dis.kind in ("room_slot", "room_day"):
            room = next(iter(dis.dead_rooms))[0]
            self.kind_var.set("room")
            self._fill_who()
            self.who_var.set(room)
        elif dis.kind == "faculty_day":
            fid = next(iter(dis.dead_faculty))[0]
            self.kind_var.set("faculty")
            self._fill_who()
            self.who_var.set(f"{fid} {self.problem.faculty[fid].name}")

    # go back to the timetable from before the disruption
    def undo(self):
        self.shown = self.base
        self.dis, self.moved = None, set()
        self.draw()

    # build, polish and stress test one after another
    def do_all(self):
        self.do_build(then=lambda: self.do_polish(then=lambda: self.do_stress()))


if __name__ == "__main__":
    try:  # sharp text on high-dpi windows screens
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (AttributeError, OSError):
        pass
    App().mainloop()
