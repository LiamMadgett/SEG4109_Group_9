# Data Pipeline Diagram

WBS 1.4.3. TRFD uses schema-on-write (ETL): records are cleaned, stripped of personal data, scored and tagged before they are stored in SQLite. The diagram describes the code on `main` as of commit `57b5fe9` (Nov 27, 2026). Table and field definitions are in [DATA_MODEL.md](DATA_MODEL.md).

```mermaid
flowchart LR
    subgraph TRIGGERS["Triggers"]
        direction TB
        NIGHT(["Nightly, 02:00<br/>scheduler.py<br/>retries after 5, 15, 30 min"])
        ADMIN(["Admin page:<br/>run collection now"])
        BOOT(["App start<br/>(pipeline only)"])
    end

    subgraph SOURCES["Public sources"]
        direction TB
        RED["Reddit, through<br/>the Devvit app"]
        APP["App Store<br/>reviews RSS feed"]
        GOO["Google Places API<br/>(review text not stored)"]
    end

    subgraph EXTRACT["1. Extract: packages/ingestion (Node.js)"]
        direction TB
        ADAPT["Source adapters:<br/>one record shape,<br/>reviewer names dropped (TR9)"]
        LOC["Location match:<br/>station names, aliases"]
        JSONL[("reviews.jsonl<br/>raw staging file,<br/>not in Git")]
        ADAPT --> LOC -- "new IDs only" --> JSONL
    end

    subgraph TRANSFORM["2. Transform: collectors.py, pipeline.py (Python)"]
        direction TB
        COL["Collect: enabled sources,<br/>last 12 months"]
        NORM["Normalize: keep text,<br/>timestamp, source (TR9)"]
        DEDUP["De-duplicate by<br/>text fingerprint (TR1)"]
        REL["Relevance filter,<br/>Reddit only (TR2)"]
        PII["Remove personal data:<br/>handles, emails, phones (TR9)"]
        SENT["Score sentiment:<br/>label, confidence (TR3)"]
        TAG["Tag route, stop, category;<br/>flag unresolved items (TR4)"]
        COL --> NORM --> DEDUP --> REL --> PII --> SENT --> TAG
    end

    subgraph LOAD["3. Load: store.py"]
        direction TB
        SAVE["Insert new items;<br/>known fingerprints skipped,<br/>staff overrides kept"]
        DB[("SQLite: feedback,<br/>override_log, users,<br/>runs, settings")]
        SAVE --> DB
    end

    subgraph SERVE["4. Serve"]
        direction TB
        ALERT["Alerts: negative items<br/>per route over the<br/>threshold (alerts.py)"]
        DASH["Dashboard and JSON API,<br/>role-based access (TR6)<br/>app.py"]
        STAFF["Executives, staff,<br/>administrators"]
        ALERT --> DASH --> STAFF
    end

    subgraph REFERENCE["Reference data, refreshed by hand about monthly"]
        direction TB
        FEED["OC Transpo<br/>GTFS Schedule feed"]
        GTFS["gtfs.py"]
        REF[("routes.csv, stops.csv<br/>178 routes, 61 stations")]
        FEED --> GTFS --> REF
    end

    SAMPLE[("sample_feedback.json<br/>synthetic data")]

    SOURCES --> EXTRACT
    TRIGGERS -- "nightly and Admin page" --> EXTRACT
    TRIGGERS -- "then, or directly<br/>on app start" --> TRANSFORM
    EXTRACT --> TRANSFORM
    SAMPLE -. "if a source has no live<br/>records (exclusion 10)" .-> TRANSFORM
    REFERENCE -- "used by tagging" --> TRANSFORM
    TRANSFORM --> LOAD
    LOAD --> SERVE
    SERVE -- "overrides,<br/>settings" --> LOAD

    classDef store fill:#e8f1fd,stroke:#2370cd,color:#191919
    classDef privacy fill:#fde3d3,stroke:#c2410c,color:#191919
    class JSONL,SAMPLE,REF,DB store
    class ADAPT,NORM,PII privacy
```

Blue shapes are data stores. Orange steps are where personal data is removed.

## Steps

| # | Step | Code | Input | Output | Requirement |
| :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | Collect from each source's API or feed | `packages/ingestion/src/sources/` | Provider responses | One record shape, no reviewer name | TR1, TR9, TR10 |
| 2 | Match to a watched location | `packages/ingestion/src/location.js` | Review text, station names and aliases | `locationSpecific`, `locationMatch` | TR4 |
| 3 | Stage | `packages/ingestion/src/store.js` | Records | New lines in `data/reviews.jsonl` | TR1 |
| 4 | Read staged or sample records | `trfd/collectors.py` | `reviews.jsonl`, or `sample_feedback.json` for a source with no live records | Raw records from the last 12 months | TR1, exclusions 6 and 10 |
| 5 | Normalize | `pipeline.normalize` | Raw records | Text, timestamp, source (plus a location hint that is not stored) | TR9 |
| 6 | De-duplicate | `pipeline.deduplicate` | Normalized records | One record per text fingerprint | TR1 |
| 7 | Filter for relevance | `pipeline.is_transit_relevant` | Reddit records | Transit-related records only | TR2 |
| 8 | Remove personal data | `pipeline.scrub_pii` | Text | Text with handles, Reddit profile links, emails and phone numbers replaced | TR9 |
| 9 | Score sentiment | `sentiment.score` | Scrubbed text | Label and confidence | TR3 |
| 10 | Tag | `tagging.tag` | Scrubbed text, location hint, `routes.csv`, `stops.csv` | Route, stop, category, `needs_review` flag | TR4 |
| 11 | Store | `store.save` | Processed records | New rows in `feedback`; one row in `runs` | TR5, TR8 |
| 12 | Check alerts | `alerts.check` | `feedback`, threshold and window from `settings` | Routes over the threshold | Deliverable 11 |
| 13 | Present | `app.py` | SQLite tables | Dashboard pages and JSON | TR6, TR7, TR11 |

## Notes

- **Three triggers start a cycle.** The nightly scheduler and the Admin page can run the Node.js step and then the Python step. Starting the app runs the Python step only.
- **GTFS refresh is a manual command** (`python -m trfd.gtfs`). OC Transpo replaces its feed about once a month; nothing schedules the refresh. The next cycle after a refresh re-tags stored items that staff have not changed.
- **Alerts are calculated, not stored.** They are worked out from `feedback` at the end of a cycle and each time the dashboard is opened. Only the number raised is kept, in `runs`.
- **The staging file holds raw text.** `reviews.jsonl` is written before step 8, so it can contain personal data that a rider typed in a post. It stays out of Git and the Docker build context (ADR-07).
- **Yelp** is collected by the ingestion package when a key is set, but it is not one of the three sources in the scope statement, so step 4 ignores it.

A PNG copy for reports is in [diagrams/data-pipeline.png](diagrams/data-pipeline.png).
