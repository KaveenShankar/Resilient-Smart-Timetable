# resilient smart timetable

builds a weekly class timetable, cleans it up, then attacks it with disruptions (room closed, teacher on leave, slot cancelled) to see how well it holds up and how to fix it.

course project for introduction to ai with python. four search ideas from the course, one per step:

| step | what it does | algorithm |
|---|---|---|
| 1. build | puts every class in a slot + room with zero clashes | csp: backtracking + mrv + lcv + forward checking + ac-3 |
| 2. polish | removes early classes, gaps, lopsided days | hill climbing with random restarts (and simulated annealing to compare) |
| 3. stress test | worst-case disruption vs best repair, finds weak spots | minimax with alpha-beta pruning |
| 4. repair | finds a chain of moves that fixes the timetable after a hit | dfs and iterative deepening dfs |

## how to run

needs python 3.10 or newer. tkinter comes with python on windows.

```
pip install -r requirements.txt
python main.py                 # full pipeline on the sample data (about 5 s)
python main.py --data tight    # harder dataset where the algorithm differences show up (about 40 s)
python gui.py                  # desktop app
pytest                         # 27 tests
```

options for `main.py`: `--seed`, `--restarts`, `--depth` (minimax depth for the two-attack game), `--width` (attacks looked at per turn in the deep game), `--data path/to/file.json`.

after a run, `output/` has:
- `1_built.html`, `2_polished.html`, `4_repaired.html`: timetables you can open in a browser (red border = class moved by the repair)
- `timetable.csv`: the polished timetable
- `score_curve.png`: penalty vs neighbours evaluated for hill climbing and annealing

## the gui

- pick a dataset, then press build, polish, stress test (or run all)
- view the timetable by section, room or teacher
- the disruption dropdown is sorted worst first once the stress test has run (number in brackets = damage)
- pick dfs or iddfs and press hit + repair. it jumps to the room or teacher that got hit, grey cells are unavailable, red borders are classes that moved
- undo disruption goes back to the polished timetable

## the problem

data is in `data/*.json`: days, periods, rooms (capacity, lecture or lab), sections (size), teachers (days and slots they can't take), courses (section, teacher, theory or lab, classes per week, optional fixed slots).

each course turns into sessions, e.g. `A-DS` with 3 classes a week gives `A-DS-1`, `A-DS-2`, `A-DS-3`. labs take 2 periods back to back.

**hard rules** (can never break):
- a room, teacher or section can't be in two places at once
- room has to be big enough for the section
- labs only in lab rooms, theory only in lecture rooms
- a lab's two periods can't be split by lunch
- teachers only when they're available
- fixed classes stay at their fixed time

**soft penalties** (lower is better, weights in `timetable/constraints.py`):

| penalty | weight |
|---|---|
| class in the first period | 2 |
| free hour stuck between two classes (section) | 3 |
| same for a teacher | 1 |
| uneven load across the week (squared difference from the average) | 1 |
| same course twice in a day | 4 |

two datasets:
- `sample_college.json`: 3 sections, 15 courses, 39 sessions, 5 rooms, 7 teachers, 30 slots a week. fairly roomy.
- `tight_college.json`: 75 sessions, each section busy 26 of 30 periods, teachers with off days, 3 fixed english classes. this is where the smarter algorithms really matter.

## step 1: csp build (`timetable/csp.py`)

- **variables**: sessions. **domain**: every (day, period, room) the session could take on its own (room type, capacity, teacher free, lab not split by lunch).
- **constraints**: two sessions clash if they overlap in time and share a room, a teacher or a section.
- **ac-3** runs first on the teacher/section arcs. it removes values that have no compatible value left in some neighbour. on the tight data it prunes 194 values before search starts, and it detects some impossible inputs straight away (two fixed classes of one section at the same hour).
- **backtracking** with:
  - **mrv**: pick the session with the fewest options left (tie: most neighbours)
  - **lcv**: try first the spot that takes away the fewest options from neighbours
  - **forward checking**: after each placement, remove clashing spots from everyone else, and back up as soon as someone has none left

results (node limit 3000 for the comparison runs):

| setup | sample | tight |
|---|---|---|
| full (ac-3 + mrv + lcv + fc) | 39 nodes, solved | 75 nodes, 0 backtracks, solved |
| no ac-3 | 39, solved | 75, solved |
| no mrv | 39, solved | gave up (2961 backtracks) |
| no lcv | 39, solved | gave up (2927 backtracks) |
| plain backtracking | 39, solved | gave up (2935 backtracks) |

so on easy data anything works, but on the tight data only the full setup solves it.

## step 2: polish (`timetable/hill_climb.py`)

- **neighbours**: move one class to a free legal spot, or swap two classes of the same length. hard rules are checked before a neighbour is scored, so the timetable never becomes invalid.
- **first-choice hill climbing**: shuffle the neighbours and take the first one that lowers the penalty. stop when nothing improves (local optimum).
- **random restarts**: build fresh starting timetables with a shuffled csp, climb from each, keep the best.
- **simulated annealing** for comparison: random neighbour, always accept better ones, accept worse ones with probability e^(-delta/T), T starts at 6 and cools by 0.9996 every step.

on the sample data the 5 restarts end at 4.4, 4.4, 2.4, 7.4, 6.4. different starts get stuck in different local optima, which is exactly why restarts help. 2.4 is the best possible there (14 periods over 5 days can't be perfectly even). on the tight data hill climbing + restarts reached 38.4 and annealing 48.4 from 203.4.

## step 3: minimax stress test (`timetable/minimax.py`)

it's set up as a two player game:
- **max = disruptor**. its moves: close one room for one period, close a room for a whole day, cancel a whole time slot (e.g. an event), put a teacher on leave for a day. only moves that actually hit a class are considered.
- **min = scheduler**. its moves: the repair plans from step 4 (up to 3 different ones). it picks the least damaging one.

**damage** of a repair = 25 per class that can't be rehomed + 2 per class that had to move + however much the soft penalty went up.

**resilience score = 100 - worst-case damage** (floored at 0). the average-case score and the % of disruptions fully recovered are printed too.

- depth 2 = one attack then one repair. depth 4 = attack, repair, second attack on the repaired timetable, repair again (only the top few attacks are looked at each turn, otherwise it gets slow).
- **alpha-beta** cuts branches that can't change the answer. checked by running with and without it, and the value is always the same:

| game | nodes without | nodes with alpha-beta | saved |
|---|---|---|---|
| sample, 1 attack | 436 | 227 | 48% |
| sample, 2 attacks (top 6) | 457 | 107 | 77% |
| tight, 1 attack | 529 | 307 | 42% |
| tight, 2 attacks (top 3) | 53 | 25 | 53% |

it also prints the top 5 bottlenecks, a heat map of which time slots hurt most when cancelled, and which rooms hurt most when closed for a day. on the sample data the worst attack is a teacher who teaches 3 classes on monday going on leave (resilience 70). on the tight data it drops to around 15 to 30, because fixed classes and full rooms leave nowhere to go.

## step 4: dfs repair (`timetable/dfs_repair.py`)

- the classes hit by the disruption become "homeless".
- for each homeless class, try every legal spot:
  - spot is free: put it there
  - spot is blocked by exactly one other class: put it there anyway and make the blocked class homeless (a "bump"). this is how cascades happen.
- depth first, with backtracking when a branch dead ends. a class can't be bumped twice in one plan, so it can't loop.
- **plain dfs**: walks spots in calendar order with a bump limit of 3. finds *a* repair fast but often a long messy one.
- **iterative deepening dfs**: tries 0 bumps, then 1, 2, 3. the first plan it finds uses the fewest bumps possible.
- if there's no full repair, it fixes classes one at a time and reports the ones that can't be placed.

example from the sample run (teacher on leave monday):

| | steps | bumps |
|---|---|---|
| dfs | 5 | 2 |
| iddfs | 3 | 0 |

on the tight data (room closed all wednesday): dfs gives 21 steps with 15 bumps, iddfs 7 steps with 1 bump.

## as an agent (peas)

- **performance**: zero hard clashes, low soft penalty, high resilience, short repairs
- **environment**: rooms, teachers, sections, the week grid, plus disruptions that show up without warning (adversarial, so minimax fits)
- **actuators**: place / move / swap / bump a class
- **sensors**: the dataset and the current disruption (which rooms, slots and teachers are out)

## files

```
main.py                 runs all four steps and prints everything
gui.py                  tkinter app
data/                   sample_college.json, tight_college.json
timetable/
  models.py             data types (Spot, Session, Disruption, ...)
  loader.py             json -> Problem
  constraints.py        hard rules, Grid occupancy, soft penalty
  csp.py                step 1
  hill_climb.py         step 2
  minimax.py            step 3
  dfs_repair.py         step 4
  display.py            text grids, csv and html export
tests/                  pytest
```

## tests

`pytest` runs 27 tests. they check:
- csp output has zero hard violations (both datasets, several seeds), fixed classes stay fixed, impossible inputs return nothing, ac-3 catches a dead end before search
- hill climbing only ever goes down and never breaks a hard rule, restarts keep the best, annealing stays valid
- every repair for every disruption on the sample data is valid, nothing is left on a dead cell, no class is lost or duplicated
- iddfs never uses more bumps than dfs
- minimax with alpha-beta gives the same value as without, and matches a full scan of every disruption

## limits

- the soft weights and damage points are picked by hand
- minimax at depth 4 only looks at the top few attacks per turn, so it's the worst case among those, not every possible pair
- hill climbing and annealing are random, so scores move a bit with `--seed`
