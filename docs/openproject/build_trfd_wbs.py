#!/usr/bin/env python3
"""
build_trfd_wbs.py - SEG4105 Group 9 term project, Phase 2
Builds the Work Breakdown Structure of the Transit Rider Feedback Dashboard
(TRFD) in OpenProject through its REST API v3.

What it creates in OpenProject
  * Project "TRFD - Transit Rider Feedback Dashboard"  (WBS level 1, code 1)
  * Level-2 deliverables as Epics            (codes 1.1 - 1.10)
  * Level-3 work packages as Tasks           (codes 1.x.y), each with a duration,
    work in hours, Assignee (R) and Accountable (A) taken from the Phase 1 RACI
  * The six Phase 1 scope-statement milestones M1 - M6 on their dates
  * Finish-to-start "follows" relations (the project network logic)
  * Two saved views: "TRFD WBS" (table) and "TRFD Schedule" (Gantt)
  * TRFD_WBS.csv next to this script: the WBS dictionary for the report

Every API request is printed as it runs (method, path, HTTP status).

Usage (Windows PowerShell)
  $env:OP_API_KEY = "<token from My account > Access tokens>"
  python build_trfd_wbs.py             # build the WBS
  python build_trfd_wbs.py --dry-run   # no API calls: print WBS + schedule, write the CSV
  python build_trfd_wbs.py --reset     # delete the project's work packages and rebuild

Options
  --url URL     OpenProject address (default http://localhost:8080)
  --no-team     do not create accounts for the four team members
  --quiet       do not print each API request

Only the Python standard library is used (Python 3.9+).
"""

import argparse
import base64
import csv
import datetime as dt
import json
import os
import secrets
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

# ---------------------------------------------------------------------------
# 1. Project data (from the Phase 1 report). Edit here, then re-run with --reset.
# ---------------------------------------------------------------------------

PROJECT_NAME = "TRFD - Transit Rider Feedback Dashboard"
PROJECT_IDENT = "trfd"
PROJECT_START = dt.date(2026, 9, 14)   # Monday; 12-week project ending Dec 5, 2026
PROJECT_DESC = (
    "SEG4105 Group 9 term project. Design and prototype a rider feedback analytics system "
    "that collects publicly posted transit feedback (Reddit, app store reviews, Google Maps "
    "station reviews), scores it for sentiment, and reports route-level problem hotspots to "
    "OC Transpo customer experience staff (simulated client). 12 weeks, about 288 person-hours, "
    "no monetary budget.\n\n"
    "This project is WBS level 1 (code 1). Epics are the level-2 deliverables (1.1 - 1.10); "
    "tasks are the level-3 work packages (1.x.y). M1 - M6 are the Phase 1 scope-statement "
    "milestones. Built with build_trfd_wbs.py through the OpenProject API v3."
)

# key: (first name, last name, login)
TEAM = {
    "aryan": ("Aryan", "Pandit", "apandit"),
    "sam": ("Sam", "Spencer", "sspencer"),
    "liam": ("Liam", "Madgett", "lmadgett"),
    "ali": ("Ali", "Mirzakhalili", "amirzakhalili"),
}
EMAIL_DOMAIN = "example.com"   # placeholder addresses for the local accounts

# Level 2 deliverables (Epics) and their level 3 work packages (Tasks).
# Task tuple: (code, name, working days, work hours, R = assignee, A = accountable,
#              predecessors, done in Phase 1?, WBS dictionary text)
# Durations are working days (Mon-Fri). Work packages stay at or under 10 working days.
WBS = [
    ("1.1", "Project definition (Phase 1)", "aryan",
     "Phase 1 deliverables, submitted October 8, 2026 (scope statement section 4, items 1-6).", [
         ("1.1.1", "Project proposal (Figure 2.5A form)", 4, 6, "sam", "aryan", [], True,
          "Sponsor, project classification, business problem, deliverables, success measures and "
          "resource estimate on the Figure 2.5A form."),
         ("1.1.2", "Brief risk assessment (Figure 2.5B form)", 4, 6, "ali", "aryan", ["1.1.1"], True,
          "Four major risks rated for probability and impact."),
         ("1.1.3", "Project scope statement", 6, 10, "aryan", "aryan", ["1.1.1"], True,
          "Objective, product scope, justification, deliverables, milestones, technical requirements, "
          "limits and exclusions, acceptance criteria and priority trade-offs."),
         ("1.1.4", "Context-level data flow diagram", 3, 6, "liam", "aryan", ["1.1.3"], True,
          "TRFD as a single process with Reddit, App Store, Google Maps, the OC Transpo GTFS feed, "
          "customer experience staff and transit users as external entities."),
         ("1.1.5", "RACI matrix", 2, 3, "aryan", "aryan", ["1.1.3"], True,
          "Responsibility matrix for 14 project activities across the four team members."),
         ("1.1.6", "Phase 1 presentation video (5 min)", 4, 8, "liam", "sam",
          ["1.1.2", "1.1.4", "1.1.5"], True,
          "Prerecorded five-minute presentation of the Phase 1 report."),
     ]),
    ("1.2", "Project planning and control (Phase 2)", "aryan",
     "Phase 2 project management deliverables.", [
         ("1.2.1", "Development methodology selection", 2, 3, "ali", "aryan", ["M1"], False,
          "Choose and justify the development methodology; it fixes the WBS model and the iteration plan."),
         ("1.2.2", "Project charter", 3, 5, "sam", "aryan", ["M1"], False,
          "Authorizes the project: objective, sponsor, project manager authority, stakeholders, "
          "milestones, high-level budget and sign-off."),
         ("1.2.3", "Work breakdown structure (OpenProject, API script)", 5, 8, "aryan", "aryan",
          ["1.2.1"], False,
          "This structure: deliverable-oriented WBS coded 1.x.y with work packages of at most "
          "10 working days, built in OpenProject through the API v3."),
         ("1.2.4", "Project network diagram and schedule", 3, 6, "liam", "aryan", ["1.2.3"], False,
          "Activity-on-node network from the WBS relations, with critical path and slack."),
         ("1.2.5", "Project communication plan", 3, 4, "ali", "aryan", ["1.2.2"], False,
          "Stakeholders, information needs, owners, channels and frequency."),
         ("1.2.6", "Budget estimate report (baseline, contingency and management reserves)",
          3, 6, "sam", "aryan", ["1.2.4"], False,
          "Time-phased budget baseline from WBS work hours, plus contingency and management reserves."),
         ("1.2.7", "Risk analysis portfolio (RBS, risk register and response matrix, severity matrix)",
          6, 9, "sam", "aryan", ["1.2.3"], False,
          "Expands the four Phase 1 risks into a risk breakdown structure, a risk register with "
          "response matrix, and a risk severity matrix."),
         ("1.2.8", "Risk analysis simulation (Monte Carlo / PERT)", 3, 6, "aryan", "aryan",
          ["1.2.4", "1.2.7"], False,
          "Three-point estimates on the network; probability of finishing by December 5, 2026."),
     ]),
    ("1.3", "Requirements and analysis", "sam",
     "Requirements baseline for milestone M2.", [
         ("1.3.1", "Requirements specification and user stories", 6, 9, "ali", "sam", ["M1"], False,
          "Functional and non-functional requirements and user stories for executives, customer "
          "experience staff and administrators. Traces to technical requirements TR1-TR12."),
         ("1.3.2", "Level-0 data flow diagram", 2, 4, "liam", "sam", ["1.3.1"], False,
          "Decomposes the context DFD into collection, sentiment scoring, tagging, alerting and "
          "reporting processes and their data stores."),
         ("1.3.3", "Source API access and GTFS feed set-up", 5, 4, "aryan", "sam", ["M1"], False,
          "Request Reddit API approval, set up App Store and Google Maps access, load the OC Transpo "
          "GTFS feed; prepare the anonymized sample dataset for any source that is denied "
          "(TR10, risk 4, exclusion 10)."),
     ]),
    ("1.4", "System design", "ali",
     "Design baseline for milestone M3.", [
         ("1.4.1", "System architecture", 4, 6, "ali", "ali", ["M2"], False,
          "Component and deployment architecture on free-tier cloud services only (TR12)."),
         ("1.4.2", "ERD and data dictionary (schema-on-write / ETL)", 4, 6, "sam", "sam", ["1.4.1"], False,
          "Feedback, source, route, stop, tag, override, alert and user entities with field definitions."),
         ("1.4.3", "Data pipeline diagram", 2, 3, "aryan", "ali", ["1.4.1"], False,
          "Nightly flow: collect, relevance filter, de-duplicate, strip PII, score, tag, store, alert."),
         ("1.4.4", "Dashboard UI wireframes", 5, 6, "liam", "liam", ["M2"], False,
          "Hotspot map, trend charts, feedback table, retagging screen and alert settings."),
         ("1.4.5", "API specification", 3, 4, "ali", "ali", ["1.4.1"], False,
          "Endpoints between the pipeline, the database and the dashboard."),
     ]),
    ("1.5", "Collection service", "ali",
     "Scope deliverable 7: nightly collection from all three sources into unified records.", [
         ("1.5.1", "Reddit connector", 3, 6, "sam", "ali", ["M3", "1.3.3"], False,
          "Official Reddit API within published rate limits (TR10)."),
         ("1.5.2", "App Store reviews connector", 3, 5, "aryan", "ali", ["M3", "1.3.3"], False,
          "Public app store reviews of the OC Transpo app (TR10)."),
         ("1.5.3", "Google Maps station reviews connector", 3, 5, "ali", "ali", ["M3", "1.3.3"], False,
          "Places API reviews for O-Train and transitway stations; at most five reviews per place (TR10)."),
         ("1.5.4", "Record normalization and cross-source de-duplication", 2, 5, "sam", "sam",
          ["1.5.1", "1.5.2", "1.5.3"], False,
          "Common record of text, timestamp and source; removes items found in more than one source (TR1)."),
         ("1.5.5", "Transit relevance filter", 2, 4, "aryan", "ali", ["1.5.4"], False,
          "Discards off-topic posts from general-purpose forums before analysis (TR2)."),
         ("1.5.6", "PII scrubber", 2, 5, "ali", "ali", ["1.5.4"], False,
          "Removes usernames, handles, names and contact details before storage (TR9, risk 3)."),
         ("1.5.7", "Nightly scheduler and free-tier deployment", 1, 4, "ali", "aryan",
          ["1.5.5", "1.5.6"], False,
          "Daily batch that finishes before 06:00 local time on free-tier services (TR8, TR12)."),
     ]),
    ("1.6", "Sentiment engine", "ali",
     "Scope deliverable 8: sentiment scoring with confidence scores.", [
         ("1.6.1", "Validation set labelling (500 items)", 10, 10, "liam", "ali", ["1.3.3"], False,
          "Team-labelled set of 500 items used to measure sentiment agreement (TR3)."),
         ("1.6.2", "Baseline sentiment classifier", 3, 6, "ali", "ali", ["M3"], False,
          "Negative / neutral / positive classification of each record."),
         ("1.6.3", "Sarcasm and slang handling", 3, 5, "aryan", "ali", ["1.6.2"], False,
          "Rules and examples for sarcastic and colloquial transit posts (risk 1)."),
         ("1.6.4", "Confidence scoring", 2, 3, "sam", "ali", ["1.6.2"], False,
          "Confidence score attached to every classification."),
         ("1.6.5", "Validation run and tuning (80% agreement)", 2, 6, "ali", "ali",
          ["1.6.1", "1.6.3", "1.6.4"], False,
          "At least 80% agreement with the validation set (TR3, acceptance criterion 2)."),
     ]),
    ("1.7", "Tagging module", "sam",
     "Scope deliverable 9: route, stop and issue tagging.", [
         ("1.7.1", "GTFS loader and colloquial alias dictionary", 3, 5, "liam", "sam", ["M3", "1.3.3"], False,
          "Routes and stops from the published GTFS feed plus forms such as \"the 97\" or \"Tunney's\" (TR4)."),
         ("1.7.2", "Route and stop resolver", 4, 6, "sam", "ali", ["1.7.1"], False,
          "Resolves free text to a route and stop; at least 70% resolved automatically "
          "(TR4, risk 2, acceptance criterion 3)."),
         ("1.7.3", "Issue category classifier", 3, 5, "aryan", "ali", ["M3"], False,
          "Delays, cleanliness, safety, driver conduct, accessibility and fares."),
         ("1.7.4", "Manual tagging queue", 2, 3, "liam", "sam", ["1.7.2"], False,
          "Items that cannot be resolved with confidence are queued instead of guessed (TR4)."),
     ]),
    ("1.8", "Dashboard", "liam",
     "Scope deliverables 10 and 11: web dashboard and alerting.", [
         ("1.8.1", "Dashboard back end and role-based access", 5, 7, "sam", "ali", ["M3"], False,
          "Read-only executives; staff can view and override; administrators manage users, "
          "sources and thresholds (TR6)."),
         ("1.8.2", "Geographic hotspot map", 4, 6, "liam", "liam", ["1.8.1"], False,
          "Map of negative feedback by route and stop."),
         ("1.8.3", "Sentiment trend charts", 3, 4, "aryan", "liam", ["1.8.1"], False,
          "Trends by route and issue category."),
         ("1.8.4", "Filterable feedback table", 3, 4, "liam", "liam", ["1.8.1"], False,
          "Filter by source, date, route, stop, category and sentiment."),
         ("1.8.5", "Retagging and override screen", 2, 4, "aryan", "liam", ["1.8.4", "1.7.4"], False,
          "Staff override sentiment and tags; overrides kept for retraining (TR5)."),
         ("1.8.6", "Threshold-based alerting", 2, 4, "ali", "ali", ["1.8.1", "M4"], False,
          "Configurable alerts on negative-feedback volume (scope deliverable 11)."),
         ("1.8.7", "WCAG 2.1 AA accessibility review", 2, 3, "aryan", "liam",
          ["1.8.2", "1.8.3", "1.8.4", "1.8.5"], False,
          "Accessibility conformance check and fixes (TR11)."),
         ("1.8.8", "End-to-end component integration", 3, 4, "sam", "sam",
          ["M4", "1.7.3", "1.8.5", "1.8.6"], False,
          "Pipeline, tagging, database and dashboard working together on collected data."),
     ]),
    ("1.9", "Testing and quality assurance", "aryan",
     "Testing reports: static and dynamic code analysis, performance and acceptance tests.", [
         ("1.9.1", "Test strategy and plan", 3, 3, "aryan", "aryan", ["M2"], False,
          "Test levels, tools, entry and exit criteria, traceability to requirements."),
         ("1.9.2", "Static code analysis report", 2, 4, "liam", "liam", ["M4"], False,
          "Linting and static analysis of the pipeline and dashboard code."),
         ("1.9.3", "Dynamic code analysis report (unit and integration tests, coverage)", 3, 6, "sam",
          "liam", ["1.9.1", "1.8.8"], False,
          "Unit and integration test results with coverage."),
         ("1.9.4", "Performance tests (3 s page load, nightly cycle before 06:00)", 2, 3, "aryan",
          "aryan", ["1.8.8"], False,
          "Dashboard pages with 12 months of data and the nightly cycle duration (TR7, TR8)."),
         ("1.9.5", "Five consecutive unattended daily collection cycles", 5, 2, "aryan", "aryan",
          ["M4"], False,
          "Collection runs five days in a row without manual intervention (acceptance criterion 1)."),
         ("1.9.6", "Defect fixing and regression testing", 3, 4, "liam", "aryan",
          ["1.9.2", "1.9.3", "1.9.4"], False,
          "Fix defects found by the test reports and re-run the affected tests."),
     ]),
    ("1.10", "Project closure", "ali",
     "Scope deliverables 12 and 13: documentation, final report and demonstration.", [
         ("1.10.1", "Final report and technical documentation", 3, 10, "ali", "ali",
          ["1.2.5", "1.2.6", "1.2.8", "1.9.3", "1.9.4"], False,
          "Architecture diagram, data model, API specification and the Phase 2 report."),
         ("1.10.2", "Demonstration preparation", 4, 6, "liam", "sam", ["1.8.8"], False,
          "Demo script and data for the live demonstration."),
         ("1.10.3", "Lessons learned report", 1, 3, "sam", "aryan", ["M5"], False,
          "What worked, what did not, and recommendations."),
     ]),
]

# Phase 1 scope statement milestones: (code, name, date, accountable, predecessors,
#                                      done?, create after this level-2 element)
MILESTONES = [
    ("M1", "Phase 1 report and video submitted", dt.date(2026, 10, 8), "aryan",
     ["1.1.6"], True, "1.1"),
    ("M2", "Requirements specification and WBS complete", dt.date(2026, 10, 22), "sam",
     ["1.2.3", "1.3.2"], False, "1.3"),
    ("M3", "Architecture, data model and interface wireframes approved", dt.date(2026, 11, 5), "ali",
     ["1.4.2", "1.4.3", "1.4.4", "1.4.5"], False, "1.4"),
    ("M4", "Collection and sentiment pipeline running on sample data", dt.date(2026, 11, 19), "sam",
     ["1.5.7", "1.6.5"], False, "1.6"),
    ("M5", "Dashboard prototype functional end to end", dt.date(2026, 12, 3), "liam",
     ["1.8.7", "1.8.8", "1.9.5"], False, "1.8"),
    ("M6", "Final report and demonstration", dt.date(2026, 12, 5), "sam",
     ["1.9.6", "1.10.1", "1.10.2", "1.10.3"], False, "1.10"),
]

# ---------------------------------------------------------------------------
# 2. Schedule: forward pass on OpenProject's working-day calendar
#    (Monday-Friday by default; replaced by the instance's own settings when connected)
# ---------------------------------------------------------------------------

WORKING_WEEKDAYS = {0, 1, 2, 3, 4}
NON_WORKING_DATES = set()


def is_workday(d):
    return d.weekday() in WORKING_WEEKDAYS and d not in NON_WORKING_DATES


def next_workday(d):
    d += dt.timedelta(days=1)
    while not is_workday(d):
        d += dt.timedelta(days=1)
    return d


def on_or_after_workday(d):
    while not is_workday(d):
        d += dt.timedelta(days=1)
    return d


def finish_after(start, days):
    d = start
    for _ in range(days - 1):
        d = next_workday(d)
    return d


def build_items():
    """Flatten WBS + milestones into an ordered list of dicts (creation order = WBS order)."""
    items = []
    by_epic_milestones = {}
    for m in MILESTONES:
        by_epic_milestones.setdefault(m[6], []).append(m)
    for code, name, acc, desc, tasks in WBS:
        items.append(dict(kind="epic", code=code, name=name, A=acc, R=None, preds=[],
                          done=all(t[7] for t in tasks), desc=desc, level=2, days=None, hours=None,
                          parent=None))
        for (tcode, tname, days, hours, r, a, preds, done, tdesc) in tasks:
            if days > 10:
                raise SystemExit(f"{tcode}: work packages must be 10 working days or less")
            items.append(dict(kind="task", code=tcode, name=tname, days=days, hours=hours, R=r, A=a,
                              preds=list(preds), done=done, desc=tdesc, level=3, parent=code))
        for (mcode, mname, mdate, a, preds, done, _after) in by_epic_milestones.get(code, []):
            items.append(dict(kind="milestone", code=mcode, name=mname, date=mdate, A=a, R=None,
                              preds=list(preds), done=done, desc="Phase 1 scope statement milestone.",
                              level=2, days=0, hours=0, parent=None))
    codes = [i["code"] for i in items]
    if len(codes) != len(set(codes)):
        raise SystemExit("Duplicate WBS codes")
    known = set(codes)
    for i in items:
        for p in i["preds"]:
            if p not in known:
                raise SystemExit(f"{i['code']}: unknown predecessor {p}")
        for who in (i["R"], i["A"]):
            if who and who not in TEAM:
                raise SystemExit(f"{i['code']}: unknown team member {who}")
    return items


def topo_order(items):
    by = {i["code"]: i for i in items}
    seen, order, stack = set(), [], set()

    def visit(c):
        if c in seen:
            return
        if c in stack:
            raise SystemExit(f"Dependency loop at {c}")
        stack.add(c)
        for p in by[c]["preds"]:
            visit(p)
        stack.discard(c)
        seen.add(c)
        order.append(c)

    for i in items:
        if i["kind"] != "epic":
            visit(i["code"])
    return order


def schedule(items):
    by = {i["code"]: i for i in items}
    for c in topo_order(items):
        i = by[c]
        latest = max((by[p]["finish"] for p in i["preds"]), default=None)
        if i["kind"] == "milestone":
            if latest is not None and not latest < i["date"]:
                raise SystemExit(f"{c} on {i['date']} is not after its predecessors (finish {latest}). "
                                 "Shorten the work or move the milestone.")
            i["start"] = i["finish"] = i["date"]
        else:
            i["start"] = next_workday(latest) if latest else on_or_after_workday(PROJECT_START)
            i["finish"] = finish_after(i["start"], i["days"])
    for e in items:
        if e["kind"] == "epic":
            kids = [k for k in items if k["parent"] == e["code"]]
            e["start"] = min(k["start"] for k in kids)
            e["finish"] = max(k["finish"] for k in kids)
            e["hours"] = sum(k["hours"] for k in kids)
            e["days"] = None
    return items


def person(key):
    if not key:
        return ""
    f, l, _ = TEAM[key]
    return f"{f} {l}"


def dictionary_text(i):
    lines = [f"**WBS {i['code']} - {i['name']}**", "", i["desc"], ""]
    if i["kind"] == "task":
        lines.append(f"* Duration: {i['days']} working days; work: {i['hours']} h")
        lines.append(f"* Responsible (R): {person(i['R'])}; Accountable (A): {person(i['A'])}")
    elif i["kind"] == "epic":
        lines.append(f"* Level-2 deliverable; total work {i['hours']} h")
        lines.append(f"* Accountable (A): {person(i['A'])}")
    else:
        lines.append(f"* Date: {i['date']:%B} {i['date'].day}, {i['date'].year}")
        lines.append(f"* Accountable (A): {person(i['A'])}")
    if i["preds"]:
        lines.append(f"* Predecessors (finish-to-start): {', '.join(i['preds'])}")
    if i["done"]:
        lines.append("* Status: completed in Phase 1")
    return "\n".join(lines)


def write_csv(items, path):
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["WBS code", "Level", "Name", "Type", "Start", "Finish", "Duration (working days)",
                    "Work (h)", "Responsible (R)", "Accountable (A)", "Predecessors", "Status", "Description"])
        w.writerow(["1", 1, PROJECT_NAME, "Project", items_start(items), items_finish(items), "",
                    sum(i["hours"] for i in items if i["kind"] == "task"), "", person("aryan"), "", "", ""])
        for i in items:
            w.writerow([i["code"], i["level"] if i["kind"] != "milestone" else "",
                        i["name"], {"epic": "Deliverable (Epic)", "task": "Work package (Task)",
                                    "milestone": "Milestone"}[i["kind"]],
                        i["start"].isoformat(), i["finish"].isoformat(),
                        i["days"] if i["kind"] == "task" else (0 if i["kind"] == "milestone" else ""),
                        i["hours"] if i["kind"] != "milestone" else "",
                        person(i["R"]), person(i["A"]), ", ".join(i["preds"]),
                        "Done" if i["done"] else "Planned",
                        i["desc"]])


def items_start(items):
    return min(i["start"] for i in items).isoformat()


def items_finish(items):
    return max(i["finish"] for i in items).isoformat()


def print_outline(items):
    print(f"\n1     {PROJECT_NAME}   {items_start(items)} -> {items_finish(items)}")
    for i in items:
        if i["kind"] == "epic":
            print(f"  {i['code']:<6} {i['name'][:58]:<58} {i['start']} -> {i['finish']}  {i['hours']:>3} h")
        elif i["kind"] == "task":
            r = TEAM[i["R"]][0]
            print(f"    {i['code']:<7} {i['name'][:54]:<54} {i['start']} -> {i['finish']} "
                  f"{i['days']:>2}d {i['hours']:>3} h  {r}")
        else:
            print(f"  {i['code']:<6} * {i['name'][:56]:<56} {i['date']}")
    totals = {}
    for i in items:
        if i["kind"] == "task":
            totals[i["R"]] = totals.get(i["R"], 0) + i["hours"]
    print("\nWork by team member: " + ", ".join(f"{person(k)} {v} h" for k, v in totals.items())
          + f"  (total {sum(totals.values())} h)")


# ---------------------------------------------------------------------------
# 3. OpenProject API v3 client
# ---------------------------------------------------------------------------


class ApiError(Exception):
    def __init__(self, status, method, path, body):
        self.status, self.method, self.path, self.body = status, method, path, body
        super().__init__(f"{method} {path} -> HTTP {status}: {self.detail()}")

    def detail(self):
        b = self.body if isinstance(self.body, dict) else {}
        msgs = [e.get("message", "") for e in b.get("_embedded", {}).get("errors", [])]
        return "; ".join(m for m in msgs if m) or b.get("message") or str(self.body)[:300]


class Unauthorized(ApiError):
    pass


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None   # let 302/303 come back to us (project copy returns a job status link)


class OpenProject:
    def __init__(self, url, token, verbose=True):
        self.url = url.rstrip("/")
        self.token = token
        self.verbose = verbose
        self.auth = None
        self.opener = urllib.request.build_opener(_NoRedirect)
        self.calls = 0

    def request(self, method, path, body=None, note=""):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        self.calls += 1
        req = urllib.request.Request(self.url + path, data=data, method=method)
        req.add_header("Accept", "application/hal+json")
        if data is not None:
            req.add_header("Content-Type", "application/json")
        if self.auth:
            req.add_header("Authorization", self.auth)
        try:
            with self.opener.open(req, timeout=120) as r:
                status, raw, headers = r.status, r.read(), r.headers
        except urllib.error.HTTPError as e:
            status, raw, headers = e.code, e.read(), e.headers
        except urllib.error.URLError as e:
            raise SystemExit(f"\nCould not reach {self.url} ({e.reason}).\n"
                             "Start Docker Desktop and the OpenProject container, wait until "
                             f"{self.url} loads in the browser, then run this again.")
        try:
            parsed = json.loads(raw.decode("utf-8")) if raw else {}
        except ValueError:
            parsed = raw.decode("utf-8", "replace")
        if self.verbose:
            shown = urllib.parse.unquote(path)
            new_id = parsed.get("id") if isinstance(parsed, dict) and method == "POST" and status < 300 else None
            extra = (f"  #{new_id}" if new_id else "") + (f"  {note}" if note else "")
            print(f"    {method:<6} {shown[:100]}  -> {status}{extra}")
        if status in (301, 302, 303, 307):
            return {"_location": headers.get("Location", "")}
        if status == 401:
            raise Unauthorized(status, method, path, parsed)
        if status >= 400:
            raise ApiError(status, method, path, parsed)
        return parsed if isinstance(parsed, dict) else {}

    def get(self, path):
        return self.request("GET", path)

    def post(self, path, body, note=""):
        return self.request("POST", path, body, note)

    def patch(self, path, body, note=""):
        return self.request("PATCH", path, body, note)

    def delete(self, path):
        return self.request("DELETE", path)

    def login(self):
        """API tokens work as Basic apikey:<token>; newer opapi- tokens may need Bearer."""
        schemes = [("Basic " + base64.b64encode(f"apikey:{self.token}".encode()).decode()),
                   f"Bearer {self.token}"]
        if self.token.startswith("opapi-"):
            schemes.reverse()
        for auth in schemes:
            self.auth = auth
            try:
                me = self.get("/api/v3/users/me")
            except Unauthorized:
                continue
            if me.get("_type") == "User":
                return me
        raise SystemExit("\nOpenProject rejected the API token (HTTP 401). Create a new one under "
                         "your avatar > My account > Access tokens > + API token, and set OP_API_KEY again.")


def q(filters):
    return urllib.parse.quote(json.dumps(filters))


def elements(doc):
    return doc.get("_embedded", {}).get("elements", [])


def href(doc):
    return doc["_links"]["self"]["href"]


def find_by_name(collection, *names):
    by = {e.get("name", "").lower(): e for e in collection}
    for n in names:
        if n.lower() in by:
            return by[n.lower()]
    return None


# ---------------------------------------------------------------------------
# 4. Build steps
# ---------------------------------------------------------------------------

COPY_FLAGS = ["Members", "Versions", "Categories", "WorkPackages", "WorkPackageAttachments",
              "WorkPackageShares", "Wiki", "WikiPageAttachments", "Forums", "Queries", "Boards",
              "Overview", "Overviews", "Phases", "Storages", "StorageProjectFolders", "FileLinks"]
PARENT_TYPES = ("Epic", "Summary task", "Phase", "Feature", "Task")


def step(title):
    print(f"\n== {title}")


def project_types(op, project):
    return {t["name"]: href(t) for t in elements(op.get(f"/api/v3/projects/{project['id']}/types"))}


def find_template(op):
    """A project that already has Epic, Task and Milestone enabled (e.g. the Demo project)."""
    projects = elements(op.get("/api/v3/projects?pageSize=200"))
    projects.sort(key=lambda p: p.get("identifier") != "demo-project")
    for p in projects[:25]:
        if p.get("identifier") == PROJECT_IDENT:
            continue
        try:
            names = set(project_types(op, p))
        except ApiError:
            continue
        if {"Epic", "Task", "Milestone"} <= names:
            return p
    return None


def wait_for_job(op, location, seconds=120):
    path = urllib.parse.urlparse(location).path or location
    deadline = time.time() + seconds
    while time.time() < deadline:
        job = op.get(path)
        status = job.get("status")
        if status == "success":
            return True
        if status in ("failure", "error", "cancelled"):
            print(f"    copy job {status}: {job.get('message', '')}")
            return False
        time.sleep(2)
    print("    copy job did not finish in time")
    return False


def load_calendar(op):
    """Use the instance's working week and non-working days so the plan matches OpenProject."""
    global WORKING_WEEKDAYS, NON_WORKING_DATES
    try:
        week = elements(op.get("/api/v3/days/week"))
        working = {d["day"] - 1 for d in week if d.get("working")}
        if working:
            WORKING_WEEKDAYS = working
        span = [(PROJECT_START - dt.timedelta(days=31)).isoformat(),
                (PROJECT_START + dt.timedelta(days=200)).isoformat()]
        days = elements(op.get("/api/v3/days/non_working?filters=" +
                               q([{"date": {"operator": "<>d", "values": span}}])))
        NON_WORKING_DATES = {dt.date.fromisoformat(d["date"]) for d in days if d.get("date")}
    except (ApiError, KeyError, ValueError) as e:
        print(f"  Could not read the working-day calendar ({e}); assuming Monday-Friday")
        return [], False
    names = "Mon Tue Wed Thu Fri Sat Sun".split()
    holidays = sorted(NON_WORKING_DATES)
    print("  Working days: " + ", ".join(names[i] for i in sorted(WORKING_WEEKDAYS))
          + ("; non-working dates: " + ", ".join(str(h) for h in holidays) if holidays else ""))
    return holidays, WORKING_WEEKDAYS != {0, 1, 2, 3, 4} or bool(holidays)


def ensure_project(op):
    step("Project")
    try:
        p = op.get(f"/api/v3/projects/{PROJECT_IDENT}")
        print(f"  Using existing project '{p['name']}' (id {p['id']})")
        return p, False
    except ApiError as e:
        if e.status != 404:
            raise
    body = {"name": PROJECT_NAME, "identifier": PROJECT_IDENT, "description": {"raw": PROJECT_DESC}}
    template = find_template(op)
    if template:
        # New projects created through the API start with no work package types, and types
        # cannot be enabled through the API. Copying a project that has them (structure only,
        # nothing else) gives the new project Epic, Task, Milestone and the Gantt module.
        print(f"  Copying the settings (types, modules) of '{template['name']}' - no content is copied")
        meta = {f"copy{flag}": False for flag in COPY_FLAGS}
        meta["sendNotifications"] = False
        try:
            res = op.post(f"/api/v3/projects/{template['id']}/copy", dict(body, _meta=meta))
            if res.get("_location"):
                wait_for_job(op, res["_location"])
            for _ in range(10):
                try:
                    p = op.get(f"/api/v3/projects/{PROJECT_IDENT}")
                    op.patch(f"/api/v3/projects/{p['id']}", {"description": {"raw": PROJECT_DESC}})
                    print(f"  Created project '{p['name']}' (id {p['id']})")
                    return p, True
                except ApiError as e:
                    if e.status != 404:
                        raise
                    time.sleep(2)
        except ApiError as e:
            print(f"  Copy failed ({e.detail()}); creating an empty project instead")
    p = op.post("/api/v3/projects", body)
    print(f"  Created project '{p['name']}' (id {p['id']})")
    return p, True


def check_types(op, project, url):
    step("Work package types")
    types = project_types(op, project)
    parent = next((types[n] for n in PARENT_TYPES if n in types), None)
    missing = [n for n in ("Task", "Milestone") if n not in types]
    if missing or "Epic" not in types:
        settings = f"{url}/projects/{PROJECT_IDENT}/settings/types"
        if missing:
            raise SystemExit(
                f"\nThe project does not have these work package types enabled: {', '.join(missing)}"
                f"{'' if 'Epic' in types else ', Epic'}.\n"
                f"Open {settings}\ntick Epic, Task and Milestone, click Save, then run this script again.")
        print(f"  Epic is not enabled; using '{next(n for n in PARENT_TYPES if n in types)}' for "
              f"level-2 deliverables. (Enable Epic at {settings} and re-run with --reset to change.)")
    print("  Enabled: " + ", ".join(sorted(types)))
    return {"epic": parent, "task": types["Task"], "milestone": types["Milestone"]}


def clear_existing(op, project, reset):
    path = f"/api/v3/projects/{project['id']}/work_packages?pageSize=1000&filters={q([])}"
    existing = elements(op.get(path))
    if not existing:
        return
    if not reset:
        raise SystemExit(f"\nThe project already has {len(existing)} work packages. Run with --reset to "
                         "delete them and rebuild the WBS.")
    step(f"Reset: deleting {len(existing)} existing work packages")
    for wp in sorted(existing, key=lambda w: -w["id"]):
        try:
            op.delete(f"/api/v3/work_packages/{wp['id']}")
        except ApiError as e:
            if e.status != 404:
                raise


def ensure_team(op, project, me):
    """Create the four team members as users and add them to the project (best effort)."""
    step("Team members")
    project_href = href(project)
    try:
        role = find_by_name(elements(op.get("/api/v3/roles")), "Member", "Project member", "Developer")
    except ApiError:
        role = None
    users = {}
    for key, (first, last, login) in TEAM.items():
        try:
            if key == "aryan" and me.get("firstName") == first and me.get("lastName") == last:
                user = me
            else:
                found = elements(op.get("/api/v3/users?filters=" +
                                        q([{"login": {"operator": "=", "values": [login]}}])))
                user = found[0] if found else None
                if not user:
                    password = "Trfd-" + secrets.token_urlsafe(12) + "a1A!"
                    user = op.post("/api/v3/users", {
                        "login": login, "email": f"{login}@{EMAIL_DOMAIN}", "firstName": first,
                        "lastName": last, "admin": False, "language": "en", "status": "active",
                        "password": password})
            users[key] = href(user)
        except ApiError as e:
            print(f"  ! {first} {last}: could not create the account ({e.detail()})")
            continue
        if role:
            try:
                op.post("/api/v3/memberships", {
                    "_links": {"project": {"href": project_href}, "principal": {"href": users[key]},
                               "roles": [{"href": href(role)}]},
                    "_meta": {"sendNotification": False}})
            except ApiError as e:
                if e.status != 422:   # 422 = already a member
                    print(f"  ! {first} {last}: could not add to project ({e.detail()})")
    print(f"  Team: {', '.join(person(k) for k in users) or 'none'}"
          f"{'' if role else ' (no Member role found; not added to the project)'}")
    if not role:
        users = {}
    return users


def create_work_packages(op, project, items, types, users, statuses):
    step("Work packages (WBS elements and milestones)")
    ids = {}
    closed = statuses.get("closed")
    for i in items:
        links = {"type": {"href": types[i["kind"]]}}
        body = {"subject": f"{i['code']} {i['name']}",
                "description": {"format": "markdown", "raw": dictionary_text(i)},
                "scheduleManually": True}
        if i["parent"]:
            links["parent"] = {"href": f"/api/v3/work_packages/{ids[i['parent']]}"}
        if i["kind"] == "task":
            body.update(startDate=i["start"].isoformat(), dueDate=i["finish"].isoformat(),
                        estimatedTime=f"PT{i['hours']}H")
        elif i["kind"] == "milestone":
            body["date"] = i["date"].isoformat()
            if not is_workday(i["date"]):
                body["ignoreNonWorkingDays"] = True
        if i["R"] and i["R"] in users:
            links["assignee"] = {"href": users[i["R"]]}
        if i["A"] and i["A"] in users:
            links["responsible"] = {"href": users[i["A"]]}
        if i["done"] and closed:
            links["status"] = {"href": closed}
        body["_links"] = links
        path = f"/api/v3/projects/{project['id']}/work_packages?notify=false"
        try:
            try:
                wp = op.post(path, body, note=body["subject"][:60])
            except ApiError as e:
                if "status" not in links or e.status != 422:
                    raise
                del links["status"]   # workflow does not allow Closed here: keep the default status
                wp = op.post(path, body, note=body["subject"][:60])
        except ApiError as e:
            raise SystemExit(f"\nCould not create {i['code']} {i['name']}:\n  {e.detail()}")
        ids[i["code"]] = wp["id"]
        if not op.verbose:
            print(f"  #{wp['id']:<5} {i['code']} {i['name']}")
    return ids


def create_relations(op, items, ids):
    step("Relations (finish-to-start: successor follows predecessor)")
    n = 0
    for i in items:
        for p in i["preds"]:
            try:
                op.post(f"/api/v3/work_packages/{ids[i['code']]}/relations",
                        {"type": "follows", "_links": {"to": {"href": f"/api/v3/work_packages/{ids[p]}"}}},
                        note=f"{i['code']} follows {p}")
                n += 1
            except ApiError as e:
                if e.status == 422 and "taken" in e.detail().lower():
                    continue
                raise SystemExit(f"\nCould not link {i['code']} after {p}:\n  {e.detail()}")
    print(f"  {n} relations created")


def planned_dates(i):
    if i["kind"] == "milestone":
        return {"date": i["date"].isoformat()}
    return {"startDate": i["start"].isoformat(), "dueDate": i["finish"].isoformat()}


def current_dates(wp, i):
    if i["kind"] == "milestone":
        return {"date": wp.get("date")}
    return {"startDate": wp.get("startDate"), "dueDate": wp.get("dueDate")}


def pin_fixed_dates(op, items, ids):
    """OpenProject 16+ switches a work package to automatic scheduling as soon as it gets a
    predecessor, which pulls milestones to the day after their predecessors. Milestones are
    fixed dates from the Phase 1 scope statement and Phase 1 work is already done, so both
    are set back to manual scheduling on their planned dates (in network order, so each
    change reschedules the automatic work that follows it)."""
    step("Fixed dates: milestones and completed Phase 1 work")
    by = {i["code"]: i for i in items}
    pinned = 0
    for c in topo_order(items):
        i = by[c]
        if i["kind"] != "milestone" and not i["done"]:
            continue
        wp = op.get(f"/api/v3/work_packages/{ids[c]}")
        if wp.get("scheduleManually") and current_dates(wp, i) == planned_dates(i):
            continue
        body = {"lockVersion": wp["lockVersion"], "scheduleManually": True, **planned_dates(i)}
        if i["kind"] == "milestone" and not is_workday(i["date"]):
            body["ignoreNonWorkingDays"] = True
        try:
            op.patch(f"/api/v3/work_packages/{ids[c]}?notify=false", body,
                     note=f"{c} fixed on {' - '.join(planned_dates(i).values())}")
            pinned += 1
        except ApiError as e:
            print(f"  ! {c}: could not fix its date ({e.detail()})")
    print(f"  {pinned} work packages set back to their fixed dates"
          if pinned else "  All fixed dates already in place")


def switch_to_automatic(op, items, ids):
    """Open tasks follow their predecessors automatically; epics take their dates from their
    children. Milestones and completed Phase 1 work keep fixed (manual) dates."""
    step("Automatic scheduling")
    by = {i["code"]: i for i in items}
    targets = [c for c in topo_order(items)
               if by[c]["kind"] == "task" and by[c]["preds"] and not by[c]["done"]]
    targets += [i["code"] for i in items if i["kind"] == "epic"]
    switched = already = failed = 0
    for c in targets:
        try:
            wp = op.get(f"/api/v3/work_packages/{ids[c]}")
            if wp.get("scheduleManually") is False:
                already += 1
                continue
            op.patch(f"/api/v3/work_packages/{ids[c]}?notify=false",
                     {"lockVersion": wp["lockVersion"], "scheduleManually": False},
                     note=f"{c} -> automatic scheduling")
            switched += 1
        except ApiError as e:
            failed += 1
            print(f"  ! {c}: stays manually scheduled ({e.detail()})")
    print(f"  {switched + already} work packages scheduled automatically"
          + (f" ({already} already were)" if already else "")
          + (f", {failed} left manual" if failed else ""))


def verify_dates(op, project, items, ids):
    step("Check: OpenProject dates vs. plan")
    path = f"/api/v3/projects/{project['id']}/work_packages?pageSize=1000&filters={q([])}"
    live = {wp["id"]: wp for wp in elements(op.get(path))}
    wrong = []
    for i in items:
        wp = live.get(ids[i["code"]])
        if wp is None:
            wrong.append(f"{i['code']}: not found")
            continue
        want = planned_dates(i)
        have = current_dates(wp, i)
        if have != want:
            wrong.append(f"{i['code']}: OpenProject {' - '.join(str(v) for v in have.values())}, "
                         f"plan {' - '.join(want.values())}")
    if wrong:
        print(f"  {len(wrong)} dates differ from the plan:")
        for w in wrong:
            print(f"    {w}")
    else:
        print(f"  All {len(items)} work packages match the planned dates")
    return not wrong


def create_views(op, project):
    step("Saved views")
    project_href = href(project)
    try:
        have = {x["name"] for x in elements(op.get(
            "/api/v3/queries?filters=" + q([{"project": {"operator": "=", "values": [str(project["id"])]}}])))}
    except ApiError:
        have = set()
    views = [
        ("TRFD WBS", "work_packages_table", False,
         ["id", "subject", "type", "status", "startDate", "dueDate", "duration", "estimatedTime",
          "assignee", "responsible"]),
        ("TRFD Schedule (Gantt)", "gantt", True,
         ["id", "subject", "startDate", "dueDate", "duration", "assignee"]),
    ]
    for name, view_type, timeline, cols in views:
        if name in have:
            print(f"  = {name} (already exists)")
            continue
        body = {"name": name, "public": True, "filters": [], "showHierarchies": True,
                "timelineVisible": timeline, "timelineZoomLevel": "weeks",
                "_links": {"project": {"href": project_href},
                           "columns": [{"href": f"/api/v3/queries/columns/{c}"} for c in cols],
                           "sortBy": [{"href": "/api/v3/queries/sort_bys/id-asc"}]}}
        try:
            try:
                query = op.post("/api/v3/queries", body)
            except ApiError:
                body["_links"]["columns"] = [{"href": f"/api/v3/queries/columns/{c}"}
                                             for c in ("id", "subject", "type", "startDate", "dueDate")]
                query = op.post("/api/v3/queries", body)
            try:
                op.post(f"/api/v3/views/{view_type}", {"_links": {"query": {"href": href(query)}}})
            except ApiError:
                pass   # older versions list saved queries without a view record
            print(f"  + {name}")
        except ApiError as e:
            print(f"  ! Could not save view '{name}' ({e.detail()})")


def main():
    ap = argparse.ArgumentParser(description="Build the TRFD WBS in OpenProject")
    ap.add_argument("--url", default=os.environ.get("OP_URL", "http://localhost:8080"))
    ap.add_argument("--token", default=os.environ.get("OP_API_KEY"))
    ap.add_argument("--dry-run", action="store_true", help="no API calls; print the plan, write the CSV")
    ap.add_argument("--reset", action="store_true", help="delete existing work packages first")
    ap.add_argument("--no-team", action="store_true", help="do not create team member accounts")
    ap.add_argument("--quiet", action="store_true", help="do not print each API request")
    ap.add_argument("--csv", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "TRFD_WBS.csv"))
    a = ap.parse_args()

    items = schedule(build_items())
    write_csv(items, a.csv)
    tasks = [i for i in items if i["kind"] == "task"]
    print(f"TRFD WBS: {sum(i['kind'] == 'epic' for i in items)} deliverables, {len(tasks)} work packages, "
          f"{sum(i['kind'] == 'milestone' for i in items)} milestones, "
          f"{sum(len(i['preds']) for i in items)} dependencies, {sum(t['hours'] for t in tasks)} h of work")
    print(f"WBS dictionary written to {a.csv}")
    if a.dry_run:
        print_outline(items)
        return

    if not a.token:
        raise SystemExit("\nSet your API token first, e.g. in PowerShell:\n"
                         '  $env:OP_API_KEY = "paste-your-token-here"\n'
                         "(OpenProject: avatar > My account > Access tokens > + API token)")
    op = OpenProject(a.url, a.token.strip(), verbose=not a.quiet)
    step(f"Connecting to {op.url}")
    me = op.login()
    try:
        version = op.get("/api/v3").get("coreVersion")
    except ApiError:
        version = None
    print(f"  Signed in as {me.get('name')}" + (f" - OpenProject {version}" if version else ""))
    _, changed = load_calendar(op)
    if changed:   # re-plan on the instance's calendar so OpenProject accepts every date
        items = schedule(build_items())
        write_csv(items, a.csv)
        print("  Schedule recalculated on this calendar; CSV updated")

    project, _ = ensure_project(op)
    types = check_types(op, project, op.url)
    clear_existing(op, project, a.reset)

    statuses = {}
    try:
        st = find_by_name(elements(op.get("/api/v3/statuses")), "Closed", "Done")
        if st:
            statuses["closed"] = href(st)
    except ApiError:
        pass
    users = {} if a.no_team else ensure_team(op, project, me)

    ids = create_work_packages(op, project, items, types, users, statuses)
    create_relations(op, items, ids)
    pin_fixed_dates(op, items, ids)
    switch_to_automatic(op, items, ids)
    verify_dates(op, project, items, ids)
    create_views(op, project)

    print_outline(items)
    print(f"\n{op.calls} API requests sent.")
    print(f"Done. Open:\n  WBS table: {op.url}/projects/{PROJECT_IDENT}/work_packages"
          f"\n  Gantt:     {op.url}/projects/{PROJECT_IDENT}/gantt"
          "\nPick the saved views 'TRFD WBS' / 'TRFD Schedule (Gantt)' in the left sidebar; the default "
          "view hides closed (Phase 1) work packages.")


if __name__ == "__main__":
    main()
