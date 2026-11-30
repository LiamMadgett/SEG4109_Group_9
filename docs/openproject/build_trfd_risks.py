#!/usr/bin/env python3
"""
build_trfd_risks.py - SEG4105 Group 9 term project, Phase 2
Builds the TRFD Risk Analysis Portfolio in OpenProject through its REST API v3:

  * Risk breakdown structure: 4 category parents (R1-R4) with the risks as children
  * Risk register with response matrix: each risk has Probability, Impact, Severity,
    Response strategy, Trigger, Contingency plan and an owner (Assignee)
  * "relates" links from each risk to the WBS work packages it threatens
  * Three saved views: Risk register, Risk breakdown structure, Risk severity
  * TRFD_risk_register.csv and TRFD_risk_matrix.csv (severity matrix) for the report

Needs build_trfd_wbs.py in the same folder (shared API client and team list) and
this one-time admin setup in OpenProject:
  1. Work package type "Risk"
  2. Work package custom fields (For all projects): Probability, Impact, Severity
     (lists: Low, Medium, High), Response strategy (list: Avoid, Mitigate, Transfer,
     Accept), Trigger (text), Contingency plan (long text)
  3. The 6 fields added to the Risk type's form configuration
  4. Risk enabled in the TRFD project (Project settings > Work package types)

Usage (Windows PowerShell)
  $env:OP_API_KEY = "<API token>"
  python build_trfd_risks.py             # build the risk portfolio
  python build_trfd_risks.py --dry-run   # no API calls: print register + matrix, write CSVs
  python build_trfd_risks.py --reset     # delete existing Risk work packages and rebuild
"""

import argparse
import csv
import os
import sys

try:
    from build_trfd_wbs import (ApiError, OpenProject, PROJECT_IDENT, TEAM, elements, href,
                                person, q, step)
except ImportError:
    sys.exit("build_trfd_risks.py needs build_trfd_wbs.py in the same folder.")

# ---------------------------------------------------------------------------
# 1. Risk data. Phase 1 risks keep their Phase 1 probability and impact ratings.
# ---------------------------------------------------------------------------

LEVEL = {"Low": 1, "Medium": 2, "High": 3}

CATEGORIES = [
    ("R1", "Technical risks", "Data quality, models, pipeline and integration."),
    ("R2", "External risks", "Source platforms and third-party services outside the team's control."),
    ("R3", "Organizational risks", "Team capacity and skills."),
    ("R4", "Project management risks", "Schedule and scope control."),
]

# (code, name, source, probability, impact, response strategy, owner, risk statement,
#  response actions, trigger, contingency plan, affected WBS codes)
RISKS = [
    ("R1.1", "Misinterpretation of sarcasm and slang", "Phase 1 risk 1", "High", "Medium",
     "Mitigate", "liam",
     "Sarcastic or slang posts (e.g. \"Thank you LRT for being 30 minutes late!\") are scored as "
     "positive, corrupting the dashboard's sentiment data.",
     "Add sarcasm and transit-slang examples to the classifier, flag low-confidence items, and let "
     "staff override scores (TR5).",
     "Sarcastic items in the validation set score below 80% agreement, or staff override more than "
     "10% of scores in a week.",
     "Route items below the confidence threshold to manual review and show sentiment with "
     "confidence bands on the dashboard.",
     ["1.6.3", "1.6.5"]),
    ("R1.2", "Feedback misattribution", "Phase 1 risk 2", "Medium", "High", "Mitigate", "sam",
     "Vague complaints (\"the bus at the downtown station\") are tagged to the wrong route or stop, "
     "or not resolved, distorting the hotspot map.",
     "GTFS alias dictionary for colloquial names, a confidence threshold, and unresolved items "
     "queued for manual tagging instead of guessed (TR4).",
     "Fewer than 70% of items resolve automatically, or a weekly spot check finds more than 5% "
     "tagged to the wrong route or stop.",
     "Report the affected items at route level only and grow the alias dictionary from the manual "
     "tagging queue.",
     ["1.7.1", "1.7.2", "1.7.4"]),
    ("R1.3", "Public data privacy and PII leaks", "Phase 1 risk 3", "Medium", "High", "Mitigate",
     "ali",
     "Names, phone numbers or driver details in post text reach the dashboard, breaching privacy "
     "expectations for a public-sector tool.",
     "Strip handles, names and contact details before storage, keep only text, timestamp and source "
     "(TR9), and audit a sample of stored records every week.",
     "An audit sample or a staff member finds personal information in a stored record.",
     "Pause collection, purge the affected records, fix the scrubber and re-run it over all stored "
     "data.",
     ["1.5.6"]),
    ("R1.4", "Sentiment accuracy below the 80% target", "Identified in Phase 2", "Medium", "High",
     "Mitigate", "ali",
     "The classifier does not reach 80% agreement with the 500-item validation set, failing "
     "acceptance criterion 2.",
     "Run a baseline in the first week of construction, compare at least two models, and tune on "
     "the misclassified items.",
     "The baseline scores below 70%, or the validation run (1.6.5) scores below 80%.",
     "Switch to a larger pre-trained open-source model and report the achieved accuracy with a gap "
     "analysis in the final report.",
     ["1.6.2", "1.6.5"]),
    ("R1.5", "Nightly pipeline fails unattended runs", "Identified in Phase 2", "Medium", "Medium",
     "Mitigate", "ali",
     "The nightly collection and scoring cycle fails or runs past 06:00, so five consecutive "
     "unattended cycles (acceptance criterion 1) are not achieved.",
     "Retries with back-off, run logs and failure alerts; start the five-cycle run right after M4 "
     "so there is time for a second attempt.",
     "A nightly run fails or finishes after 06:00.",
     "Fix the cause and restart the five-day window, using the slack between 1.9.5 and M5.",
     ["1.5.7", "1.9.5"]),
    ("R1.6", "Late component integration problems", "Identified in Phase 2", "Medium", "Medium",
     "Mitigate", "sam",
     "The pipeline, tagging module and dashboard are built in parallel and do not fit together "
     "when integrated.",
     "Agree the data model and API specification before construction (1.4.2, 1.4.5) and integrate "
     "a thin end-to-end slice early.",
     "An interface change is needed after M3, or integration (1.8.8) is not finished by "
     "November 26.",
     "Freeze the interfaces, drop non-essential dashboard features and demonstrate on sample data.",
     ["1.4.5", "1.8.8"]),
    ("R2.1", "API rate limiting and breaking changes", "Phase 1 risk 4", "High", "High", "Mitigate",
     "aryan",
     "Reddit requires approval before API use, Google Maps returns at most five reviews per place "
     "and Google Play reviews are developer-only; access could be denied, limited or changed "
     "mid-project, blocking collection.",
     "Request access early (1.3.3), stay within published rate limits, cache responses, and keep "
     "every connector behind the common record format.",
     "No Reddit approval by M3 (November 5), repeated HTTP 429 responses, or an API change breaks "
     "a connector.",
     "Demonstrate that source on the team-curated anonymized sample dataset (scope exclusion 10).",
     ["1.3.3", "1.5.1", "1.5.2", "1.5.3"]),
    ("R2.2", "Free-tier service limits exceeded", "Identified in Phase 2", "Low", "Medium", "Accept",
     "ali",
     "Storage, compute or API quotas on free-tier services run out, stopping collection or slowing "
     "the dashboard (TR12).",
     "Accepted: expected data volumes are small. Usage is checked weekly.",
     "Any quota passes 80% of its limit.",
     "Shorten the history window, archive old records, or move the component to another free-tier "
     "provider.",
     ["1.5.7", "1.9.4"]),
    ("R3.1", "Team member availability during midterms and finals", "Identified in Phase 2", "High",
     "Medium", "Mitigate", "aryan",
     "Members have less than the planned 6 hours a week during midterms and finals, delaying "
     "work packages.",
     "Every activity has a second Responsible member in the RACI; weekly check-ins; buffer days "
     "before each milestone.",
     "A member reports less than 4 hours available in a week, or a work package slips more than "
     "2 working days.",
     "Reassign the work package to the second Responsible member and move low-priority work after M5.",
     ["1.8.8", "1.10.1"]),
    ("R3.2", "Skills gap in NLP and map visualization", "Identified in Phase 2", "Medium", "Low",
     "Mitigate", "liam",
     "Limited team experience with sentiment models and mapping libraries slows the sentiment "
     "engine and the hotspot map.",
     "Short technical spikes at the start of construction, pair programming, and well-documented "
     "libraries.",
     "A spike takes more than twice its estimate.",
     "Use a simpler pre-trained model, or a route-level chart instead of a map layer.",
     ["1.6.2", "1.8.2"]),
    ("R4.1", "Schedule slippage against the baseline", "Identified in Phase 2", "High", "High",
     "Mitigate", "aryan",
     "Planning deliverables are behind the baseline (the WBS planned for October 13-19 was built "
     "on November 7), compressing construction before the fixed December 5 deadline.",
     "Track progress weekly against the baseline, fast-track work packages that can run in "
     "parallel, and protect the critical path.",
     "A milestone is missed by more than 2 working days, or a critical-path work package slips.",
     "Reduce to the must-have acceptance criteria (scope section 8) and demonstrate unfinished "
     "sources on sample data.",
     ["1.2.4", "1.10.1"]),
    ("R4.2", "Scope creep", "Identified in Phase 2", "Medium", "Medium", "Avoid", "sam",
     "Features outside the scope statement (French support, real-time collection, a mobile app, "
     "CRM integration) are added during construction.",
     "Hold to the scope statement's limits and exclusions; any new request goes through a change "
     "request reviewed with the instructor as sponsor.",
     "A feature not listed in scope section 4 is requested or started.",
     "Record it on a future-phase list and defer it.",
     ["1.3.1"]),
]

FIELDS = ["Probability", "Impact", "Severity", "Response strategy", "Trigger", "Contingency plan"]


def score(r):
    return LEVEL[r["probability"]] * LEVEL[r["impact"]]


def severity(s):
    return "High" if s >= 6 else "Medium" if s >= 3 else "Low"


def build_risks():
    risks = []
    cats = {c[0] for c in CATEGORIES}
    for (code, name, source, p, i, strategy, owner, statement, actions, trigger, contingency,
         wbs) in RISKS:
        assert code.split(".")[0] in cats, code
        assert p in LEVEL and i in LEVEL and owner in TEAM, code
        assert strategy in ("Avoid", "Mitigate", "Transfer", "Accept"), code
        r = dict(code=code, name=name, source=source, probability=p, impact=i, strategy=strategy,
                 owner=owner, statement=statement, actions=actions, trigger=trigger,
                 contingency=contingency, wbs=wbs, category=code.split(".")[0])
        r["score"] = score(r)
        r["severity"] = severity(r["score"])
        risks.append(r)
    return risks


def risk_text(r):
    return "\n".join([
        f"**{r['code']} {r['name']}** ({r['source']})", "",
        f"**Risk:** {r['statement']}", "",
        f"* Probability: {r['probability']}; Impact: {r['impact']}; "
        f"score {r['score']} of 9, severity {r['severity']}",
        f"* Response strategy: {r['strategy']}. {r['actions']}",
        f"* Trigger: {r['trigger']}",
        f"* Contingency plan: {r['contingency']}",
        f"* Risk owner: {person(r['owner'])}",
        f"* Affects WBS: {', '.join(r['wbs'])}",
    ])


def matrix(risks):
    grid = {(p, i): [] for p in LEVEL for i in LEVEL}
    for r in risks:
        grid[(r["probability"], r["impact"])].append(r["code"])
    return grid


def write_csvs(risks, folder):
    cat_name = {c[0]: c[1] for c in CATEGORIES}
    reg = os.path.join(folder, "TRFD_risk_register.csv")
    with open(reg, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["Risk ID", "RBS category", "Risk", "Source", "Risk statement", "Probability",
                    "Impact", "Score (P x I)", "Severity", "Response strategy", "Response actions",
                    "Trigger", "Contingency plan", "Risk owner", "Affected WBS"])
        for r in risks:
            w.writerow([r["code"], f"{r['category']} {cat_name[r['category']]}", r["name"], r["source"],
                        r["statement"], r["probability"], r["impact"], r["score"], r["severity"],
                        r["strategy"], r["actions"], r["trigger"], r["contingency"],
                        person(r["owner"]), ", ".join(r["wbs"])])
    mat = os.path.join(folder, "TRFD_risk_matrix.csv")
    grid = matrix(risks)
    with open(mat, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["Probability \\ Impact", "Low", "Medium", "High"])
        for p in ("High", "Medium", "Low"):
            w.writerow([p] + [", ".join(grid[(p, i)]) for i in ("Low", "Medium", "High")])
    return reg, mat


def print_summary(risks):
    print("\nRisk breakdown structure and register")
    for code, name, _ in CATEGORIES:
        print(f"  {code}  {name}")
        for r in risks:
            if r["category"] == code:
                print(f"    {r['code']:<5} {r['name'][:46]:<46} P={r['probability']:<6} "
                      f"I={r['impact']:<6} {r['score']}/9 {r['severity']:<6} {r['strategy']:<8} "
                      f"{TEAM[r['owner']][0]}")
    grid = matrix(risks)
    cell = 22
    print("\nRisk severity matrix (rows: probability, columns: impact)")
    print(" " * 10 + "".join(f"{i:<{cell}}" for i in ("Low", "Medium", "High")))
    for p in ("High", "Medium", "Low"):
        print(f"  {p:<8}" + "".join(f"{(', '.join(grid[(p, i)]) or '-'):<{cell}}"
                                     for i in ("Low", "Medium", "High")))
    counts = {s: sum(r["severity"] == s for r in risks) for s in ("High", "Medium", "Low")}
    print(f"\n{len(risks)} risks in {len(CATEGORIES)} categories: "
          + ", ".join(f"{n} {s}" for s, n in counts.items())
          + f"  ({sum(r['source'].startswith('Phase 1') for r in risks)} from Phase 1)")


# ---------------------------------------------------------------------------
# 2. OpenProject steps
# ---------------------------------------------------------------------------


def setup_help(url, problem):
    return (f"\n{problem}\n\nOne-time setup (as admin):\n"
            "  1. Administration > Work packages > Types > + Type: name it Risk, save.\n"
            "  2. Administration > Custom fields > Work packages > + New custom field, each with\n"
            "     'For all projects' ticked: Probability, Impact, Severity (List: Low, Medium, High),\n"
            "     Response strategy (List: Avoid, Mitigate, Transfer, Accept), Trigger (Text),\n"
            "     Contingency plan (Long text). List values go in each field's Items tab.\n"
            "  3. Types > Risk > Form configuration: drag the 6 fields from Inactive into a group, save.\n"
            f"  4. {url}/projects/{PROJECT_IDENT}/settings/types: tick Risk, save.\n"
            "Then run this script again.")


def find_setup(op, url):
    step("Project, Risk type and custom fields")
    try:
        project = op.get(f"/api/v3/projects/{PROJECT_IDENT}")
    except ApiError as e:
        if e.status == 404:
            sys.exit(f"\nProject '{PROJECT_IDENT}' not found. Run build_trfd_wbs.py first.")
        raise
    types = {t["name"]: t for t in elements(op.get(f"/api/v3/projects/{project['id']}/types"))}
    if "Risk" not in types:
        sys.exit(setup_help(url, "The Risk type is not enabled in the TRFD project."))
    risk_type = types["Risk"]
    schema = op.get(f"/api/v3/work_packages/schemas/{project['id']}-{risk_type['id']}")
    fields = {}
    for key, prop in schema.items():
        if not key.startswith("customField") or not isinstance(prop, dict) or "name" not in prop:
            continue
        options = {}
        for opt in prop.get("_embedded", {}).get("allowedValues", []):
            options[str(opt.get("value", opt.get("name", ""))).strip().lower()] = href(opt)
        if not options:
            for link in prop.get("_links", {}).get("allowedValues", []) or []:
                if isinstance(link, dict) and link.get("href"):
                    options[str(link.get("title", "")).strip().lower()] = link["href"]
        fields[prop["name"].strip().lower()] = dict(key=key, type=prop.get("type"), options=options)
    missing = [f for f in FIELDS if f.lower() not in fields]
    if missing:
        sys.exit(setup_help(url, "These fields are not on the Risk type's form yet: "
                            + ", ".join(missing) + " (step 3)."))
    found = {f: fields[f.lower()] for f in FIELDS}
    needed = {"Probability": LEVEL, "Impact": LEVEL, "Severity": LEVEL,
              "Response strategy": ("Avoid", "Mitigate", "Transfer", "Accept")}
    for f, values in needed.items():
        absent = [v for v in values if v.lower() not in found[f]["options"]]
        if absent:
            sys.exit(setup_help(url, f"Custom field '{f}' is missing the list value(s) "
                                     f"{', '.join(absent)} (its Items tab)."))
    print(f"  Project id {project['id']}, Risk type id {risk_type['id']}")
    print("  Fields: " + ", ".join(f"{f} = {found[f]['key']}" for f in FIELDS))
    return project, risk_type, found


def clear_risks(op, project, risk_type, reset):
    flt = q([{"type": {"operator": "=", "values": [str(risk_type["id"])]}},
             {"status": {"operator": "*", "values": []}}])
    existing = elements(op.get(f"/api/v3/projects/{project['id']}/work_packages?pageSize=1000"
                               f"&filters={flt}"))
    if not existing:
        return
    if not reset:
        sys.exit(f"\nThe project already has {len(existing)} Risk work packages. Run with --reset to "
                 "delete them (only Risk work packages; the WBS is not touched) and rebuild.")
    step(f"Reset: deleting {len(existing)} existing Risk work packages")
    for wp in sorted(existing, key=lambda w: -w["id"]):
        try:
            op.delete(f"/api/v3/work_packages/{wp['id']}")
        except ApiError as e:
            if e.status != 404:
                raise


def team_hrefs(op):
    users = {}
    for key, (_, _, login) in TEAM.items():
        try:
            found = elements(op.get("/api/v3/users?filters=" +
                                    q([{"login": {"operator": "=", "values": [login]}}])))
            if found:
                users[key] = href(found[0])
        except ApiError:
            pass
    if len(users) < len(TEAM):
        print("  ! Some team accounts were not found; their risks will have no Assignee")
    return users


def wbs_ids(op, project):
    wps = elements(op.get(f"/api/v3/projects/{project['id']}/work_packages?pageSize=1000"
                          f"&filters={q([])}"))
    return {wp["subject"].split(" ", 1)[0]: wp["id"] for wp in wps}


def field_value(body, links, field, value):
    if field["type"] == "CustomOption":
        links[field["key"]] = {"href": field["options"][value.lower()]}
    elif field["type"] == "Formattable":
        body[field["key"]] = {"format": "markdown", "raw": value}
    else:
        body[field["key"]] = value


def create_risks(op, project, risk_type, fields, users, risks):
    step("Risk breakdown structure and risk register")
    path = f"/api/v3/projects/{project['id']}/work_packages?notify=false"
    type_link = {"href": href(risk_type)}
    ids = {}
    for code, name, desc in CATEGORIES:
        wp = op.post(path, {"subject": f"{code} {name}", "scheduleManually": True,
                            "description": {"format": "markdown",
                                            "raw": f"**{code} {name}** (risk breakdown structure "
                                                   f"category)\n\n{desc}"},
                            "_links": {"type": type_link}}, note=f"{code} {name}")
        ids[code] = wp["id"]
        for r in [r for r in risks if r["category"] == code]:
            body = {"subject": f"{r['code']} {r['name']}", "scheduleManually": True,
                    "description": {"format": "markdown", "raw": risk_text(r)}}
            links = {"type": type_link, "parent": {"href": f"/api/v3/work_packages/{ids[code]}"}}
            if r["owner"] in users:
                links["assignee"] = {"href": users[r["owner"]]}
            field_value(body, links, fields["Probability"], r["probability"])
            field_value(body, links, fields["Impact"], r["impact"])
            field_value(body, links, fields["Severity"], r["severity"])
            field_value(body, links, fields["Response strategy"], r["strategy"])
            field_value(body, links, fields["Trigger"], r["trigger"])
            field_value(body, links, fields["Contingency plan"], r["contingency"])
            body["_links"] = links
            try:
                wp = op.post(path, body, note=f"{r['code']} {r['name']}"[:60])
            except ApiError as e:
                sys.exit(f"\nCould not create {r['code']}: {e.detail()}")
            ids[r["code"]] = wp["id"]
    return ids


def link_to_wbs(op, risks, ids, wbs):
    step("Links from risks to the WBS work packages they affect")
    n, missing = 0, set()
    for r in risks:
        for code in r["wbs"]:
            if code not in wbs:
                missing.add(code)
                continue
            try:
                op.post(f"/api/v3/work_packages/{ids[r['code']]}/relations",
                        {"type": "relates", "_links": {"to": {"href": f"/api/v3/work_packages/{wbs[code]}"}}},
                        note=f"{r['code']} relates to {code}")
                n += 1
            except ApiError as e:
                if not (e.status == 422 and "taken" in e.detail().lower()):
                    print(f"  ! {r['code']} -> {code}: {e.detail()}")
    print(f"  {n} links created" + (f"; WBS items not found: {', '.join(sorted(missing))}"
                                    f" (run build_trfd_wbs.py first)" if missing else ""))


def create_views(op, project, risk_type, fields):
    step("Saved views")
    try:
        have = {x["name"] for x in elements(op.get(
            "/api/v3/queries?filters=" + q([{"project": {"operator": "=", "values": [str(project["id"])]}}])))}
    except ApiError:
        have = set()
    col = lambda name: {"href": f"/api/v3/queries/columns/{name}"}
    cf = {f: fields[f]["key"] for f in FIELDS}
    type_filter = {"_links": {"filter": {"href": "/api/v3/queries/filters/type"},
                              "operator": {"href": "/api/v3/queries/operators/="},
                              "values": [{"href": href(risk_type)}]}}
    risks_only = {"_links": {"filter": {"href": f"/api/v3/queries/filters/{cf['Probability']}"},
                             "operator": {"href": "/api/v3/queries/operators/*"}}}
    views = [
        ("TRFD Risk register", [type_filter, risks_only], False, None,
         ["id", "subject", cf["Probability"], cf["Impact"], cf["Severity"], cf["Response strategy"],
          cf["Trigger"], "assignee"]),
        ("TRFD Risk breakdown structure", [type_filter], True, None,
         ["id", "subject", cf["Severity"], cf["Response strategy"], "assignee"]),
        ("TRFD Risk severity", [type_filter, risks_only], False, cf["Severity"],
         ["id", "subject", cf["Probability"], cf["Impact"], cf["Response strategy"], "assignee"]),
    ]
    for name, filters, hierarchy, group, cols in views:
        if name in have:
            print(f"  = {name} (already exists)")
            continue
        body = {"name": name, "public": True, "filters": filters, "showHierarchies": hierarchy,
                "timelineVisible": False,
                "_links": {"project": {"href": href(project)}, "columns": [col(c) for c in cols],
                           "sortBy": [{"href": "/api/v3/queries/sort_bys/id-asc"}]}}
        if group:
            body["_links"]["groupBy"] = {"href": f"/api/v3/queries/group_bys/{group}"}
        try:
            query = op.post("/api/v3/queries", body)
        except ApiError as e:
            print(f"  ! Could not save '{name}' ({e.detail()}). Filter the work package list by "
                  "Type = Risk by hand instead.")
            continue
        try:
            op.post("/api/v3/views/work_packages_table", {"_links": {"query": {"href": href(query)}}})
        except ApiError:
            pass
        print(f"  + {name}")


def main():
    ap = argparse.ArgumentParser(description="Build the TRFD risk portfolio in OpenProject")
    ap.add_argument("--url", default=os.environ.get("OP_URL", "http://localhost:8080"))
    ap.add_argument("--token", default=os.environ.get("OP_API_KEY"))
    ap.add_argument("--dry-run", action="store_true", help="no API calls; print the register, write CSVs")
    ap.add_argument("--reset", action="store_true", help="delete existing Risk work packages first")
    ap.add_argument("--quiet", action="store_true", help="do not print each API request")
    ap.add_argument("--out", default=os.path.dirname(os.path.abspath(__file__)),
                    help="folder for the CSV files")
    a = ap.parse_args()

    risks = build_risks()
    reg, mat = write_csvs(risks, a.out)
    print(f"Risk register written to {reg}\nSeverity matrix written to {mat}")
    if a.dry_run:
        print_summary(risks)
        return
    if not a.token:
        sys.exit("\nSet your API token first, e.g. in PowerShell:\n"
                 '  $env:OP_API_KEY = "paste-your-token-here"')

    op = OpenProject(a.url, a.token.strip(), verbose=not a.quiet)
    step(f"Connecting to {op.url}")
    me = op.login()
    print(f"  Signed in as {me.get('name')}")
    project, risk_type, fields = find_setup(op, op.url)
    clear_risks(op, project, risk_type, a.reset)
    users = team_hrefs(op)
    ids = create_risks(op, project, risk_type, fields, users, risks)
    link_to_wbs(op, risks, ids, wbs_ids(op, project))
    create_views(op, project, risk_type, fields)
    print_summary(risks)
    print(f"\n{op.calls} API requests sent.\nDone. Open {op.url}/projects/{PROJECT_IDENT}/work_packages "
          "and pick 'TRFD Risk register', 'TRFD Risk breakdown structure' or 'TRFD Risk severity' "
          "in the left sidebar.")


if __name__ == "__main__":
    main()
