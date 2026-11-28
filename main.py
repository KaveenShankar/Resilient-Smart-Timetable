# runs the full pipeline: build (csp) -> polish (hill climbing) -> stress test (minimax) -> repair (dfs)

import argparse
import sys
import time
from pathlib import Path

from timetable.constraints import hard_violations, penalty
from timetable.csp import solve
from timetable.dfs_repair import repair
from timetable.display import export_csv, export_html, grid_text, table
from timetable.hill_climb import anneal, climb_with_restarts
from timetable.loader import load_problem
from timetable.minimax import StressGame, stress_report

ROOT = Path(__file__).resolve().parent
DATASETS = {"sample": ROOT / "data" / "sample_college.json", "tight": ROOT / "data" / "tight_college.json"}
OUT = ROOT / "output"


# big header so each step stands out in the console
def banner(text):
    print("\n" + "=" * 78)
    print(" " + text)
    print("=" * 78)


# print every section's timetable
def show_all(problem, tt, marks=()):
    for sec in problem.sections:
        print(f"\n[{sec}]")
        print(grid_text(problem, tt, sec, "section", marks))


# one line about a csp run for the comparison table
def csp_row(name, stats):
    status = "solved" if stats.solved else ("gave up" if stats.gave_up else "no solution")
    return [name, stats.nodes, stats.backtracks, stats.ac3_removed, f"{stats.seconds:.3f}s", status]


# step 1, build a valid timetable and compare csp settings
def step_build(problem, seed):
    banner("STEP 1  CSP BUILD  (backtracking + MRV + LCV + forward checking + AC-3)")
    tt, stats = solve(problem, seed=seed)
    if tt is None:
        print("no valid timetable exists for this data (or the node limit was hit).")
        sys.exit(1)
    print(f"classes to place: {len(problem.sessions)}   rooms: {len(problem.rooms)}   "
          f"teachers: {len(problem.faculty)}   slots/week: {len(problem.days) * len(problem.periods)}")
    print(f"hard rule violations: {len(hard_violations(problem, tt))}")
    show_all(problem, tt)

    rows = [csp_row("full (ac3+mrv+lcv+fc)", stats)]
    for name, kw in [("no ac3", dict(use_ac3=False)),
                     ("no mrv", dict(use_mrv=False)),
                     ("no lcv", dict(use_lcv=False)),
                     ("plain backtracking", dict(use_ac3=False, use_mrv=False, use_lcv=False, use_fc=False))]:
        _, st = solve(problem, seed=seed, node_limit=3000, **kw)
        rows.append(csp_row(name, st))
    print("\ncsp comparison:")
    print(table(["setup", "nodes", "backtracks", "ac3 pruned", "time", "result"], rows))
    return tt, rows


# step 2, polish with hill climbing + restarts, compare with simulated annealing
def step_polish(problem, tt, restarts, seed):
    banner("STEP 2  HILL CLIMBING POLISH  (first-choice, random restarts)  vs  SIMULATED ANNEALING")
    before, parts_before = penalty(problem, tt)
    hc = climb_with_restarts(problem, tt, restarts=restarts, seed=seed)
    sa = anneal(problem, tt, seed=seed)

    print("restarts (start -> local optimum):")
    for i, (a, b) in enumerate(hc.restarts, 1):
        print(f"  restart {i}: {a:7.1f} -> {b:6.1f}")
    print(f"\nhill climbing best: {hc.end_score}   simulated annealing best: {sa.end_score}")

    best = hc if hc.end_score <= sa.end_score else sa
    after, parts_after = penalty(problem, best.timetable)
    rows = [[k, f"{parts_before[k]:.1f}", f"{parts_after[k]:.1f}"] for k in parts_before]
    rows.append(["TOTAL", f"{before:.1f}", f"{after:.1f}"])
    print(f"\nusing the {best.method} result. soft penalty breakdown:")
    print(table(["penalty", "built", "polished"], rows))
    print(f"hard rule violations after polish: {len(hard_violations(problem, best.timetable))}")
    show_all(problem, best.timetable)
    save_curve(hc, sa)

    comp = [[hc.method, hc.start_score, hc.end_score, hc.evaluations, f"{hc.seconds:.2f}s"],
            [sa.method, sa.start_score, sa.end_score, sa.evaluations, f"{sa.seconds:.2f}s"]]
    return best.timetable, comp


# score vs evaluations chart for the two local searches (skipped if matplotlib isn't there)
def save_curve(hc, sa):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        print("(matplotlib not installed, skipping chart)")
        return
    fig, ax = plt.subplots(figsize=(8, 4))
    ax.plot([e for e, _ in hc.history], [s for _, s in hc.history], ".", ms=3, label="hill climbing (all restarts)")
    ax.plot([e for e, _ in sa.history], [s for _, s in sa.history], "-", lw=1, label="simulated annealing")
    ax.set_xlabel("neighbours evaluated")
    ax.set_ylabel("soft penalty (lower is better)")
    ax.set_title("polishing the timetable")
    ax.legend(loc="upper right")
    fig.tight_layout()
    OUT.mkdir(exist_ok=True)
    fig.savefig(OUT / "score_curve.png", dpi=120)
    plt.close(fig)
    print(f"chart saved: {OUT / 'score_curve.png'}")


# step 3, attack every way we know, then run minimax with and without alpha-beta
def step_stress(problem, tt, depth, width):
    banner("STEP 3  MINIMAX STRESS TEST  (disruptor = MAX, scheduler = MIN, alpha-beta pruning)")
    rep = stress_report(problem, tt)
    print(f"disruptions tried: {len(rep.rows)}")
    print(f"fully recovered:   {rep.recovered_pct}%")
    print(f"RESILIENCE SCORE:  {rep.resilience} / 100   (worst case)")
    print(f"average case:      {rep.average} / 100")

    print("\ntop 5 bottlenecks (worst disruptions):")
    rows = []
    for dmg, dis, plan in rep.rows[:5]:
        lost = ", ".join(plan.unplaced) if plan.unplaced else "-"
        rows.append([f"{dmg:.1f}", dis.label, len(plan.moved(tt)), lost])
    print(table(["damage", "disruption", "moved", "lost classes"], rows))

    print("\nfragile slots (worst damage if that whole slot is cancelled):")
    head = "      " + "".join(p.ljust(8) for p in problem.periods)
    print(head)
    for d, day in enumerate(problem.days):
        line = day.ljust(6)
        for p in range(len(problem.periods)):
            v = rep.slot_heat.get((d, p))
            line += (f"{v:.0f}" if v is not None else ".").ljust(8)
        print(line)
    print("\nrooms (worst damage if closed for a day): " +
          ", ".join(f"{r}={v:.0f}" for r, v in sorted(rep.room_heat.items(), key=lambda x: -x[1])))

    games = []
    for ab in (False, True):
        g = StressGame(problem, tt, depth=2, alphabeta=ab).run()
        games.append(g)
    for ab in (False, True):
        g = StressGame(problem, tt, depth=depth, alphabeta=ab, attack_width=width).run()
        games.append(g)
    print("\nminimax search:")
    rows = []
    for g in games:
        label = "1 attack" if g.depth == 2 else f"{g.depth // 2} attacks (top {width} each)"
        rows.append([label, "on" if g.alphabeta else "off", f"{g.value:.1f}", g.attack.label,
                     g.nodes, g.cutoffs, f"{g.seconds:.2f}s"])
    print(table(["game", "alpha-beta", "worst damage", "first attack", "nodes", "cutoffs", "time"], rows))
    return rep, games


# print a repair plan step by step
def show_plan(problem, plan):
    for i, st in enumerate(plan.steps, 1):
        name = problem.courses[problem.by_id[st.sid].course].name
        print(f"  {i}. {st.sid:<9} {name:<24} {problem.spot_text(st.old):<16} -> "
              f"{problem.spot_text(st.new):<16} ({st.why})")
    if not plan.steps:
        print("  nothing needed moving")


# step 4, repair the worst single disruption with dfs and iddfs
def step_repair(problem, tt, rep):
    banner("STEP 4  DFS REPAIR  (cascading reassignments, plain DFS vs iterative deepening DFS)")
    if not rep.rows:
        print("nothing to repair, no disruption hits this timetable")
        sys.exit(0)
    _, dis, _ = rep.rows[0]
    print(f"disruption: {dis.label}")
    plans = {}
    for method in ("dfs", "iddfs"):
        t0 = time.perf_counter()
        plan = repair(problem, tt, dis, method)[0]
        plan.seconds = time.perf_counter() - t0
        plans[method] = plan
        ok = "full recovery" if plan.found else f"partial, lost: {', '.join(plan.unplaced)}"
        print(f"\n{method.upper()} plan ({ok}, {len(plan.steps)} steps, {plan.bumps} bumps, "
              f"{plan.nodes} nodes):")
        show_plan(problem, plan)

    best = plans["iddfs"]
    issues = hard_violations(problem, best.timetable, dis, need_all=False)
    print(f"\nhard rule violations after repair: {len(issues)}")
    print("repaired timetable (* = moved):")
    show_all(problem, best.timetable, best.moved(tt))

    # also show the shortest cascade we can find anywhere, so the bumping idea is visible
    deepest = max(rep.rows, key=lambda r: (r[2].bumps, r[0]))
    if deepest[2].bumps > 0:
        print(f"\nlongest cascade found: {deepest[1].label}")
        show_plan(problem, deepest[2])

    comp = [[m.upper(), "yes" if p.found else "no", len(p.steps), p.bumps, p.nodes, f"{p.seconds:.3f}s"]
            for m, p in plans.items()]
    return best, dis, comp


# runs everything and writes the output files
def main():
    ap = argparse.ArgumentParser(description="resilient smart timetable")
    ap.add_argument("--data", default="sample", help="sample, tight, or a path to a json file")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--restarts", type=int, default=5)
    ap.add_argument("--depth", type=int, default=4, help="minimax depth for the multi-attack game (even number)")
    ap.add_argument("--width", type=int, default=None, help="attacks considered per turn in the deep game")
    args = ap.parse_args()

    path = DATASETS.get(args.data, Path(args.data))
    if not path.exists():
        print(f"can't find dataset '{args.data}'. use sample, tight, or a path to a json file.")
        sys.exit(1)
    problem = load_problem(path)
    width = args.width or (6 if len(problem.sessions) < 50 else 3)
    print(f"dataset: {path.name}")

    t0 = time.perf_counter()
    built, csp_rows = step_build(problem, args.seed)
    polished, polish_rows = step_polish(problem, built, args.restarts, args.seed)
    rep, games = step_stress(problem, polished, args.depth, width)
    fixed, dis, repair_rows = step_repair(problem, polished, rep)

    banner("SUMMARY")
    print(table(["csp setup", "nodes", "backtracks", "ac3 pruned", "time", "result"], csp_rows))
    print()
    print(table(["local search", "start", "best", "evaluations", "time"], polish_rows))
    print()
    g2, g2ab, gd, gdab = games
    saved2 = 100 * (1 - g2ab.nodes / g2.nodes) if g2.nodes else 0
    savedd = 100 * (1 - gdab.nodes / gd.nodes) if gd.nodes else 0
    print(table(["minimax", "nodes", "with alpha-beta", "saved", "same answer"],
                [["1 attack", g2.nodes, g2ab.nodes, f"{saved2:.0f}%", g2.value == g2ab.value],
                 [f"{args.depth // 2} attacks", gd.nodes, gdab.nodes, f"{savedd:.0f}%", gd.value == gdab.value]]))
    print()
    print(table(["repair", "full fix", "steps", "bumps", "nodes", "time"], repair_rows))
    print(f"\nresilience score: {rep.resilience}/100   soft penalty: {penalty(problem, polished)[0]}")

    OUT.mkdir(exist_ok=True)
    export_html(problem, built, OUT / "1_built.html", "step 1: built by csp")
    export_html(problem, polished, OUT / "2_polished.html", "step 2: polished by hill climbing")
    export_html(problem, fixed.timetable, OUT / "4_repaired.html", "step 4: repaired",
                fixed.moved(polished), note=f"disruption: {dis.label} (red border = moved)")
    export_csv(problem, polished, OUT / "timetable.csv")
    print(f"files written to {OUT}")
    print(f"total time: {time.perf_counter() - t0:.1f}s")


if __name__ == "__main__":
    main()
