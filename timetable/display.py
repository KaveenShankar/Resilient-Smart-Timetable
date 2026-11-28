# printing timetables as text grids, plus csv and html export

import csv
import html
from pathlib import Path

from .constraints import cells

PALETTE = ["#dbeafe", "#dcfce7", "#fef9c3", "#fce7f3", "#ede9fe", "#ffedd5", "#ccfbf1",
           "#e0e7ff", "#fee2e2", "#f1f5f9", "#d9f99d", "#fde68a", "#c7d2fe", "#fbcfe8"]


# what goes in each (day, period) cell for one section, room or teacher
def cell_map(problem, tt, who, kind="section"):
    out = {}
    for sid, spot in tt.items():
        s = problem.by_id[sid]
        if kind == "section" and s.section != who:
            continue
        if kind == "room" and spot.room != who:
            continue
        if kind == "faculty" and s.faculty != who:
            continue
        for d, p in cells(s, spot):
            out[(d, p)] = (sid, s, spot)
    return out


# short text for a cell, depends on which view we're in
def cell_label(s, spot, kind):
    if kind == "section":
        return f"{s.course} {spot.room}"
    if kind == "room":
        return f"{s.course}"
    return f"{s.course} {spot.room}"


# plain text grid, days down the side and periods across the top
def grid_text(problem, tt, who, kind="section", marks=()):
    marks = set(marks)
    m = cell_map(problem, tt, who, kind)
    width = 14
    head = "      " + "".join(p.ljust(width) for p in problem.periods)
    lines = [head]
    for d, day in enumerate(problem.days):
        row = day.ljust(6)
        for p in range(len(problem.periods)):
            if (d, p) in m:
                sid, s, spot = m[(d, p)]
                txt = cell_label(s, spot, kind) + ("*" if sid in marks else "")
            else:
                txt = "."
            row += txt.ljust(width)
        lines.append(row.rstrip())
    return "\n".join(lines)


# simple fixed-width table for the console
def table(headers, rows):
    rows = [[str(c) for c in r] for r in rows]
    widths = [max(len(str(h)), *(len(r[i]) for r in rows)) if rows else len(str(h))
              for i, h in enumerate(headers)]
    line = "  ".join(str(h).ljust(w) for h, w in zip(headers, widths))
    out = [line, "  ".join("-" * w for w in widths)]
    out += ["  ".join(c.ljust(w) for c, w in zip(r, widths)) for r in rows]
    return "\n".join(out)


# one row per class in a csv file
def export_csv(problem, tt, path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["session", "course", "course_name", "section", "faculty", "day", "start", "periods", "room"])
        for sid in sorted(tt):
            s, spot = problem.by_id[sid], tt[sid]
            w.writerow([sid, s.course, problem.courses[s.course].name, s.section,
                        problem.faculty[s.faculty].name, problem.days[spot.day],
                        problem.periods[spot.period], s.length, spot.room])
    return path


# colour for a course so it looks the same in every table
def course_colour(problem, course_id):
    ids = sorted(problem.courses)
    return PALETTE[ids.index(course_id) % len(PALETTE)]


# html page with one table per section, moved classes get a thick border
def export_html(problem, tt, path, title="timetable", marks=(), note=""):
    marks = set(marks)
    parts = [f"<!doctype html><html><head><meta charset='utf-8'><title>{html.escape(title)}</title>",
             "<style>body{font-family:Segoe UI,Arial,sans-serif;margin:24px;color:#222}"
             "table{border-collapse:collapse;margin-bottom:28px}th,td{border:1px solid #bbb;padding:6px 8px;"
             "min-width:92px;font-size:13px;text-align:center}th{background:#f3f3f3}"
             "td.moved{outline:3px solid #e11d48;outline-offset:-3px}small{color:#555}</style></head><body>",
             f"<h2>{html.escape(title)}</h2>"]
    if note:
        parts.append(f"<p>{html.escape(note)}</p>")
    for sec in problem.sections:
        m = cell_map(problem, tt, sec, "section")
        parts.append(f"<h3>{html.escape(sec)}</h3><table><tr><th></th>")
        parts += [f"<th>{html.escape(p)}</th>" for p in problem.periods]
        parts.append("</tr>")
        for d, day in enumerate(problem.days):
            parts.append(f"<tr><th>{day}</th>")
            p = 0
            while p < len(problem.periods):
                if (d, p) in m:
                    sid, s, spot = m[(d, p)]
                    span = s.length if spot.period == p else 1
                    cls = " class='moved'" if sid in marks else ""
                    colour = course_colour(problem, s.course)
                    name = html.escape(problem.courses[s.course].name)
                    teacher = html.escape(problem.faculty[s.faculty].name)
                    parts.append(f"<td{cls} colspan='{span}' style='background:{colour}'>"
                                 f"<b>{s.course}</b><br>{name}<br><small>{spot.room} · {teacher}</small></td>")
                    p += span
                else:
                    parts.append("<td></td>")
                    p += 1
            parts.append("</tr>")
        parts.append("</table>")
    parts.append("</body></html>")
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(parts), encoding="utf-8")
    return path
