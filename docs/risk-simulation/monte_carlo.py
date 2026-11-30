#!/usr/bin/env python3
"""Schedule risk simulation for TRFD (WBS 1.2.8).

Runs a Monte Carlo simulation over the WBS network in wbs.csv and compares it
with the PERT calculation (Larson & Gray, Chapter 7 appendix).

Estimates  optimistic = 0.8 x, most likely = 1.0 x, pessimistic = 1.5 x the
           WBS duration of every work package.
Calendar   Monday to Friday, day 1 = Mon Sep 14, 2026 (the baseline calendar).
Gates      milestones M1 to M6 keep their baseline dates: work after a gate
           cannot start before the gate date, even when its inputs are early.

    python docs/risk-simulation/monte_carlo.py
    python docs/risk-simulation/monte_carlo.py --runs 5000 --seed 1

Before simulating, the script checks that the network reproduces every
baseline date in wbs.csv. Results go to results/ and NETWORK.md next to this
file. Only the Python standard library is used (Python 3.12+).
"""
import argparse
import csv
import datetime as dt
import math
import random
import statistics
from collections import Counter, namedtuple
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECT_START = dt.date(2026, 9, 14)
TARGET = 60               # working days from Sep 14 through Fri Dec 4; M6 is Sat Dec 5
OPTIMISTIC, PESSIMISTIC = 0.8, 1.5
EPS = 1e-9
PHASE_1 = "1.1."          # completed work packages (M1 met on Oct 8)

Node = namedtuple("Node", "code name days preds start finish gate")
Scenario = namedtuple("Scenario", "key label draw gates fixed")


# ---- Calendar ----------------------------------------------------------------

def working_days_through(date):
    """Number of working days from the project start through the given date."""
    weeks, extra = divmod((date - PROJECT_START).days + 1, 7)
    return weeks * 5 + min(extra, 5)


def to_date(day):
    """Calendar date of a working day (1 = Sep 14). A part day counts as that day."""
    index = max(math.ceil(day - EPS), 1) - 1
    return PROJECT_START + dt.timedelta(days=index // 5 * 7 + index % 5)


# ---- Network -------------------------------------------------------------------

def load(path=HERE / "wbs.csv"):
    """Nodes in an order where every predecessor comes before its successors."""
    rows = {}
    with open(path, encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            is_gate = r["code"].startswith("M")
            finish = dt.date.fromisoformat(r["baseline_finish"])
            rows[r["code"]] = Node(
                r["code"], r["name"], float(r["duration_days"]), r["predecessors"].split(),
                dt.date.fromisoformat(r["baseline_start"]), finish,
                working_days_through(finish) if is_gate else None)
    ordered, done = [], set()
    while len(ordered) < len(rows):
        ready = [n for n in rows.values() if n.code not in done and done.issuperset(n.preds)]
        if not ready:
            raise ValueError("The network has a loop or an unknown predecessor.")
        ordered += ready
        done.update(n.code for n in ready)
    return ordered


def forward(nodes, durations, gates=frozenset()):
    """Finish time of every node, and what its start waited for: the predecessor
    that finished last, or None for the project start or a gate date."""
    finish, driver = {}, {}
    for n in nodes:
        last = max(n.preds, key=finish.__getitem__, default=None)
        start = finish[last] if last else 0.0
        if n.code in gates and n.gate >= start:
            start, last = float(n.gate), None
        finish[n.code] = start + durations[n.code]
        driver[n.code] = last
    return finish, driver


def work_finish(nodes, finish):
    """When the last work package is done (M6 itself may be held to its date)."""
    return max(finish[n.code] for n in nodes if n.gate is None)


def check_baseline(nodes):
    """The network must reproduce the baseline start and finish of every node."""
    finish, _ = forward(nodes, {n.code: n.days for n in nodes}, gate_codes(nodes))
    for n in nodes:
        start = to_date(finish[n.code] - n.days + 1)
        end = to_date(finish[n.code])
        if n.gate is None:
            matches = (start, end) == (n.start, n.finish)
        else:
            matches = finish[n.code] == n.gate
        if not matches:
            raise SystemExit(f"{n.code}: network gives {start} to {end},"
                             f" baseline is {n.start} to {n.finish}")


def gate_codes(nodes):
    return frozenset(n.code for n in nodes if n.gate is not None)


def slack(nodes):
    """{code: (ES, EF, LS, LF, slack)} in working days, gates held, duration = baseline."""
    finish, _ = forward(nodes, {n.code: n.days for n in nodes}, gate_codes(nodes))
    latest = {n.code: float(TARGET) for n in nodes}
    for n in reversed(nodes):
        for p in n.preds:
            latest[p] = min(latest[p], latest[n.code] - n.days)
    return {n.code: (finish[n.code] - n.days, finish[n.code], latest[n.code] - n.days,
                     latest[n.code], latest[n.code] - finish[n.code]) for n in nodes}


# ---- Duration estimates ----------------------------------------------------------

def beta_pert(rng):
    """Beta-PERT multiplier: same mean as the PERT formula (a + 4m + b) / 6."""
    spread = PESSIMISTIC - OPTIMISTIC
    alpha = 1 + 4 * (1 - OPTIMISTIC) / spread
    beta = 1 + 4 * (PESSIMISTIC - 1) / spread
    return OPTIMISTIC + spread * rng.betavariate(alpha, beta)


def triangular(rng):
    return rng.triangular(OPTIMISTIC, PESSIMISTIC, 1.0)


# ---- PERT ------------------------------------------------------------------------

def pert(nodes, gates):
    """PERT on the longest expected path: te = (a + 4m + b) / 6, sigma = (b - a) / 6."""
    factor = (OPTIMISTIC + 4 + PESSIMISTIC) / 6
    sigma = (PESSIMISTIC - OPTIMISTIC) / 6
    finish, driver = forward(nodes, {n.code: n.days * factor for n in nodes}, gates)
    code = max((n.code for n in nodes if n.gate is None), key=finish.__getitem__)
    end, path = finish[code], []
    while code:
        path.append(code)
        code = driver[code]
    days = {n.code: n.days for n in nodes}
    deviation = math.sqrt(sum((days[c] * sigma) ** 2 for c in path))
    z = (TARGET - end) / deviation
    normal = statistics.NormalDist()
    return {"path": path[::-1], "te": end, "sigma": deviation, "z": z,
            "on_time": normal.cdf(z), "p80": end + normal.inv_cdf(0.8) * deviation,
            "saturday": normal.cdf((TARGET + 1 - end) / deviation)}


# ---- Simulation ------------------------------------------------------------------

def simulate(nodes, scenario, runs, seed):
    rng = random.Random(seed)
    gates = scenario.gates
    work = [n for n in nodes if n.gate is None]
    ends, met, critical = [], Counter(), Counter()
    samples = {n.code: [] for n in work}
    durations = {n.code: 0.0 for n in nodes}
    for _ in range(runs):
        for n in work:
            fixed = scenario.fixed and n.code.startswith(scenario.fixed)
            durations[n.code] = n.days if fixed else n.days * scenario.draw(rng)
            samples[n.code].append(durations[n.code])
        finish, driver = forward(nodes, durations, gates)
        for n in nodes:
            if n.gate is not None and finish[n.code] <= n.gate + EPS:
                met[n.code] += 1
        code = max((n.code for n in work), key=finish.__getitem__)
        ends.append(finish[code])
        while code:  # trace what the finish date waited for
            critical[code] += 1
            code = driver[code]
    return {"ends": ends, "met": met, "critical": critical, "samples": samples}


def percentile(sorted_values, share):
    return sorted_values[max(math.ceil(share * len(sorted_values)) - 1, 0)]


def describe(result):
    ends, n = sorted(result["ends"]), len(result["ends"])
    return {"mean": statistics.fmean(ends), "sd": statistics.stdev(ends),
            "p50": percentile(ends, 0.5), "p80": percentile(ends, 0.8),
            "p95": percentile(ends, 0.95),
            "on_time": sum(e <= TARGET + EPS for e in ends) / n,
            "saturday": sum(e <= TARGET + 1 + EPS for e in ends) / n}


# ---- Output ----------------------------------------------------------------------

def write_csv(name, header, rows):
    with open(HERE / "results" / name, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)


def short(date):
    return f"{date:%b} {date.day}"


def histogram(panels, path):
    """Two stacked histograms on one date axis, written as a static SVG."""
    ink, muted, grid, on_time, late = "#191919", "#666666", "#e4e4e4", "#257de0", "#f47230"
    counts = [Counter(math.ceil(e - EPS) for e in ends) for _, _, ends in panels]
    first = min(min(c) for c in counts)
    last = max(max(c) for c in counts)
    left, width, band_height = 64, 1040, 250
    band = width / (last - first + 1)
    peak = max(max(c.values()) / len(p[2]) for c, p in zip(counts, panels))
    ceiling = math.ceil(peak * 10) / 10  # one scale, so the panels can be compared
    bar = min(24, band - 2)
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {left + width + 24} 666"'
           ' font-family="Segoe UI, Arial, sans-serif" role="img"'
           ' aria-label="Histograms of simulated TRFD finish dates">',
           f'<rect width="{left + width + 24}" height="666" fill="#ffffff"/>',
           f'<text x="{left}" y="30" font-size="18" font-weight="600" fill="{ink}">'
           'Simulated date when the last work package finishes</text>',
           f'<rect x="{left}" y="42" width="12" height="12" rx="2" fill="{on_time}"/>'
           f'<text x="{left + 18}" y="53" font-size="13" fill="{muted}">By Fri Dec 4'
           ' (meets M6)</text>',
           f'<rect x="{left + 170}" y="42" width="12" height="12" rx="2" fill="{late}"/>'
           f'<text x="{left + 188}" y="53" font-size="13" fill="{muted}">After Dec 5'
           ' (misses M6)</text>']
    for index, (title, note, ends) in enumerate(panels):
        top, total = 78 + index * 290, len(ends)
        floor = top + band_height - 12
        scale = (band_height - 52) / ceiling
        out.append(f'<text x="{left}" y="{top + 14}" font-size="14" font-weight="600"'
                   f' fill="{ink}">{title}</text>'
                   f'<text x="{left + width}" y="{top + 14}" font-size="13" fill="{muted}"'
                   f' text-anchor="end">{note}</text>')
        for step in range(int(round(ceiling * 10)) + 1):
            y = floor - step / 10 * scale
            out.append(f'<line x1="{left}" x2="{left + width}" y1="{y:.1f}" y2="{y:.1f}"'
                       f' stroke="{grid}"/><text x="{left - 8}" y="{y + 4:.1f}" font-size="12"'
                       f' fill="{muted}" text-anchor="end">{step * 10}%</text>')
        for day in range(first, last + 1):
            middle = left + (day - first + 0.5) * band
            share = counts[index].get(day, 0) / total
            height = share * scale
            if height > 0:
                r = min(4, height)
                x0, x1 = middle - bar / 2, middle + bar / 2
                out.append(
                    f'<path d="M{x0:.1f} {floor:.1f}V{floor - height + r:.1f}'
                    f'Q{x0:.1f} {floor - height:.1f} {x0 + r:.1f} {floor - height:.1f}'
                    f'H{x1 - r:.1f}Q{x1:.1f} {floor - height:.1f} {x1:.1f}'
                    f' {floor - height + r:.1f}V{floor:.1f}Z"'
                    f' fill="{on_time if day <= TARGET else late}"/>')
            if share >= 0.005:
                out.append(f'<text x="{middle:.1f}" y="{floor - height - 6:.1f}" font-size="11"'
                           f' fill="{ink}" text-anchor="middle">{share:.0%}</text>')
            out.append(f'<text x="{middle:.1f}" y="{floor + 18:.1f}" font-size="11"'
                       f' fill="{muted}" text-anchor="middle">{short(to_date(day))}</text>')
    out.append(f'<text x="{left}" y="650" font-size="12" fill="{muted}">Share of runs per finish'
               ' date, Monday to Friday calendar. Dates with under 0.5% of runs are not'
               ' labelled.</text></svg>')
    path.write_text("\n".join(out) + "\n", encoding="utf-8", newline="\n")


def network_page(nodes, times, path):
    """NETWORK.md: activity-on-node diagram (Mermaid) and the CPM table."""
    def label(text):
        return text.split(" (")[0].replace('"', "'")

    def number(value):
        return f"{value:g}"

    def key(code):  # Mermaid node name
        return code if code.startswith("M") else "W" + code.replace(".", "_")

    critical = {n.code for n in nodes if times[n.code][4] < EPS}
    lines = ["# Project network diagram", "",
             "Activity-on-node network of the WBS (WBS 1.2.4), generated by `monte_carlo.py`",
             "from `wbs.csv`. Each box shows the WBS code, name, duration in working days (d) and",
             "total slack (SL). Hexagons are the milestone gates, held to their baseline dates.",
             "Orange boxes have zero slack: they are the critical path.", "",
             "```mermaid", "flowchart LR"]
    for n in nodes:
        sl = number(times[n.code][4])
        if n.gate is None:
            lines.append(f'    {key(n.code)}["{n.code} {label(n.name)}<br/>'
                         f'{n.days:g} d, SL {sl}"]')
        else:
            lines.append(f'    {n.code}{{{{"{n.code}: {short(n.finish)}<br/>SL {sl}"}}}}')
    for n in nodes:
        for p in n.preds:
            hot = p in critical and n.code in critical
            arrow = "==>" if hot and abs(times[p][1] - times[n.code][0]) < EPS else "-->"
            lines.append(f"    {key(p)} {arrow} {key(n.code)}")
    lines += ["    classDef critical fill:#fde3d3,stroke:#c2410c,stroke-width:2px,color:#191919",
              "    class " + ",".join(key(n.code) for n in nodes if n.code in critical)
              + " critical", "```", "",
              "A PNG copy for reports is in [network.png](../diagrams/network.png).", "",
              "## Forward and backward pass", "",
              "Days are working days from Sep 14, 2026 (Monday to Friday). ES and LS are the",
              "number of working days completed before the activity starts; EF and LF are the",
              "working day on which it ends. Slack is measured against day 60 (Fri Dec 4), the",
              "last working day before M6, so it shows how far an activity can slip without",
              "moving the end of the project. It can still miss the milestone in between: 1.1.6",
              "has 7 days of slack, but only 2 before M1.", "",
              "| Code | Activity | Dur | ES | EF | LS | LF | SL | Early start | Early finish |"
              " Predecessors |",
              "| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | :--- | :--- | :--- |"]
    for n in sorted(nodes, key=lambda n: (times[n.code][1] if n.gate else times[n.code][0],
                                          n.gate is not None)):
        es, ef, ls, lf, sl = (number(v) for v in times[n.code])
        bold = "**" if n.code in critical else ""
        start = short(n.finish) if n.gate else short(to_date(times[n.code][0] + 1))
        end = short(n.finish) if n.gate else short(to_date(times[n.code][1]))
        lines.append(f"| {bold}{n.code}{bold} | {n.name} | {n.days:g} | {es} | {ef} | {ls} | {lf}"
                     f" | {bold}{sl}{bold} | {start} | {end} | {', '.join(n.preds)} |")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def main(argv=None):
    parser = argparse.ArgumentParser(description="TRFD schedule risk simulation (WBS 1.2.8)")
    parser.add_argument("--runs", type=int, default=20000)
    parser.add_argument("--seed", type=int, default=4105)
    args = parser.parse_args(argv)

    nodes = load()
    check_baseline(nodes)
    all_gates = gate_codes(nodes)
    print(f"{sum(n.gate is None for n in nodes)} work packages and {len(all_gates)} milestones"
          f" reproduce the baseline dates. {args.runs} runs, seed {args.seed}.")

    none = frozenset()
    scenarios = [
        Scenario("A", "Gates held, beta-PERT (main result)", beta_pert, all_gates, ""),
        Scenario("B", "Gates held, triangular distribution", triangular, all_gates, ""),
        Scenario("C", "Gates held, Phase 1 fixed (already complete)", beta_pert, all_gates,
                 PHASE_1),
        Scenario("D", "M4 and M5 gates released", beta_pert, all_gates - {"M4", "M5"}, ""),
        Scenario("E", "M3, M4 and M5 gates released", beta_pert, frozenset({"M1", "M2", "M6"}),
                 ""),
        Scenario("F", "All gates released (work starts when inputs are ready)", beta_pert,
                 none, ""),
    ]
    results = {s.key: simulate(nodes, s, args.runs, args.seed) for s in scenarios}
    stats = {k: describe(r) for k, r in results.items()}
    perts = {"Gates held": pert(nodes, all_gates), "All gates released": pert(nodes, none)}

    (HERE / "results").mkdir(exist_ok=True)
    rows = []
    print("\nMonte Carlo: finish date of the last work package")
    for s in scenarios:
        d = stats[s.key]
        rows.append([s.key, s.label, f"{d['mean']:.2f}", f"{d['sd']:.2f}", to_date(d["p50"]),
                     to_date(d["p80"]), to_date(d["p95"]), f"{d['on_time']:.4f}",
                     f"{d['saturday']:.4f}"])
        print(f"  {s.key} {s.label:<58} by Dec 5 {d['on_time']:6.1%} (Sat worked"
              f" {d['saturday']:6.1%})  P50 {short(to_date(d['p50']))}"
              f"  P80 {short(to_date(d['p80']))}  P95 {short(to_date(d['p95']))}")
    write_csv("scenarios.csv", ["scenario", "description", "mean_day", "sd_days", "p50_date",
                                "p80_date", "p95_date", "prob_by_dec_5",
                                "prob_if_sat_dec_5_is_worked"], rows)

    rows = []
    print("\nPERT (longest expected path)")
    for label, p in perts.items():
        rows.append([label, " > ".join(p["path"]), f"{p['te']:.2f}", f"{p['sigma']:.3f}", TARGET,
                     f"{p['z']:.2f}", f"{p['on_time']:.4f}", f"{p['saturday']:.4f}",
                     to_date(p["p80"])])
        print(f"  {label}: TE {p['te']:.2f}, sigma {p['sigma']:.3f}, Z {p['z']:.2f},"
              f" by Dec 5 {p['on_time']:.1%} (Sat worked {p['saturday']:.1%}),"
              f" P80 {short(to_date(p['p80']))}\n    {' > '.join(p['path'])}")
    write_csv("pert.csv", ["case", "path", "expected_day_TE", "sigma_TE", "target_day_TS", "Z",
                           "prob_by_dec_5", "prob_if_sat_dec_5_is_worked", "p80_date"], rows)

    main_run, released = results["A"], results["F"]
    write_csv("milestones.csv", ["milestone", "name", "baseline_date", "prob_met_gates_held",
                                 "prob_met_gates_released"],
              [[n.code, n.name, n.finish, f"{main_run['met'][n.code] / args.runs:.4f}",
                f"{released['met'][n.code] / args.runs:.4f}"] for n in nodes if n.gate])

    times = slack(nodes)
    rows = []
    for n in nodes:
        if n.gate is None:
            rank = statistics.correlation(main_run["samples"][n.code], main_run["ends"],
                                          method="ranked")
            rows.append([n.code, n.name, n.days, f"{n.days * OPTIMISTIC:.2f}",
                         f"{n.days * PESSIMISTIC:.2f}",
                         f"{n.days * (OPTIMISTIC + 4 + PESSIMISTIC) / 6:.2f}",
                         f"{n.days * (PESSIMISTIC - OPTIMISTIC) / 6:.3f}",
                         f"{times[n.code][4]:g}", f"{main_run['critical'][n.code] / args.runs:.4f}",
                         f"{rank:.3f}"])
    rows.sort(key=lambda r: (-float(r[8]), r[0]))
    write_csv("activities.csv", ["code", "name", "most_likely_days", "optimistic_days",
                                 "pessimistic_days", "te_days", "sigma_days", "baseline_slack",
                                 "criticality_index", "rank_correlation_with_finish"], rows)
    print("\nCriticality index (gates held), top 12")
    for r in rows[:12]:
        print(f"  {r[0]:<7} {float(r[8]):6.1%}  r={r[9]:>6}  slack {r[7]:>2}  {r[1]}")

    a, f = stats["A"], stats["F"]
    histogram([
        ("Gates held to their baseline dates",
         f"By Dec 5: {a['on_time']:.0%} of runs. 80% of runs finish by"
         f" {short(to_date(a['p80']))}.", main_run["ends"]),
        ("Gates released: work starts as soon as its inputs are ready",
         f"By Dec 5: {f['on_time']:.1%} of runs. 80% of runs finish by"
         f" {short(to_date(f['p80']))}.", released["ends"]),
    ], HERE / "results" / "histogram.svg")
    network_page(nodes, times, HERE / "NETWORK.md")


if __name__ == "__main__":
    main()
