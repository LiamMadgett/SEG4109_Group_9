# Data Model: ERD and Data Dictionary

WBS 1.4.2. Describes the code on `main` as of commit `57b5fe9` (Nov 27, 2026). Column names, types and null rules were read from a database created by `trfd/store.py`.

TRFD uses **schema-on-write (ETL)**: every record is validated, stripped of personal data, scored and tagged before it is stored, and the tables have a fixed schema. Raw data is not loaded for later transformation (ELT), because TR9 requires personal data to be removed before storage. The steps are in [DATA_PIPELINE.md](DATA_PIPELINE.md).

## 1. Entity relationship diagram

```mermaid
erDiagram
    FEEDBACK ||--o{ OVERRIDE_LOG : "has changes"
    USERS |o..o{ OVERRIDE_LOG : "made by (username)"
    ROUTES_CSV |o..o{ FEEDBACK : "tagged as route"
    STOPS_CSV |o..o{ FEEDBACK : "tagged as stop"
    ROUTES_CSV |o..o{ STOPS_CSV : "only train line serving"
    REVIEWS_JSONL }o..o| FEEDBACK : "cleaned into"

    FEEDBACK {
        INTEGER id PK
        TEXT source
        TEXT posted_at
        TEXT text
        TEXT sentiment
        REAL confidence
        TEXT route "nullable"
        TEXT stop "nullable"
        TEXT category
        INTEGER needs_review
        TEXT fingerprint UK "nullable"
        TEXT origin
    }
    OVERRIDE_LOG {
        INTEGER id PK
        INTEGER feedback_id FK
        TEXT field
        TEXT old_value "nullable"
        TEXT new_value "nullable"
        TEXT changed_at "nullable"
        TEXT changed_by "nullable"
    }
    USERS {
        INTEGER id PK
        TEXT username UK
        TEXT password_hash
        TEXT role
    }
    RUNS {
        INTEGER id PK
        TEXT kind
        TEXT started_at
        TEXT finished_at "nullable"
        TEXT status
        INTEGER stored "nullable"
        INTEGER alerts "nullable"
        TEXT message "nullable"
    }
    SETTINGS {
        TEXT key PK
        TEXT value
    }
    REVIEWS_JSONL {
        string id PK
        string recordType
        string source
        string externalId "nullable"
        string locationId
        string locationName
        boolean locationSpecific
        string locationMatch "nullable"
        string title
        string text
        number rating "nullable"
        string publishedAt "nullable"
        string sourceUrl "nullable"
        string collectedAt
    }
    ROUTES_CSV {
        string route_id PK
        string name
        string aliases "may be blank"
        string description "may be blank"
        string mode
    }
    STOPS_CSV {
        string stop_name PK
        string route_id "may be blank"
        string aliases
        decimal lat
        decimal lon
        string lines "may be blank"
    }
```

Solid lines are foreign keys declared in the SQLite schema. Dotted lines are links kept by the application code: the reference data and the staging file are outside the database. `RUNS` and `SETTINGS` stand alone. The five SQLite tables are `FEEDBACK`, `OVERRIDE_LOG`, `USERS`, `RUNS` and `SETTINGS`. A PNG copy for reports is in [diagrams/erd.png](diagrams/erd.png).

## 2. Data dictionary: SQLite tables

"Null" says whether the column may be empty.

### 2.1 `feedback`: one cleaned feedback item

Indexes: unique on `fingerprint`; non-unique on `posted_at` and on `route`.

| Column | Type | Null | Allowed values | Comes from |
| :--- | :--- | :--- | :--- | :--- |
| `id` | INTEGER, primary key | No | Autoincrement | SQLite |
| `source` | TEXT | No | `reddit`, `app_store`, `google_maps` | Collector; `app-store` and `google-maps` in the staging file are renamed |
| `posted_at` | TEXT | No | `YYYY-MM-DDTHH:MM:SS`; UTC for live data | `publishedAt`, or `collectedAt` when it is empty |
| `text` | TEXT | No | Free text; extra spaces collapsed; handles, Reddit profile links, emails and phone numbers replaced by `[user removed]`, `[email removed]`, `[phone removed]` | Title and text of the post, after the PII step |
| `sentiment` | TEXT | No | `negative`, `neutral`, `positive` | `sentiment.score`; staff override |
| `confidence` | REAL | No | 0.5 for neutral; 0.7 to 0.95 for other scores; 1.0 after a staff override of the sentiment | `sentiment.score`; staff override |
| `route` | TEXT | Yes | A `route_id` in `routes.csv` | `tagging.tag`; staff override |
| `stop` | TEXT | Yes | A `stop_name` in `stops.csv` | `tagging.tag`; staff override |
| `category` | TEXT | No | `delays`, `cleanliness`, `safety`, `driver_conduct`, `accessibility`, `fares`, `app_quality`, `other` | `tagging.classify_issue`; staff override |
| `needs_review` | INTEGER | No | 1 = in the manual tagging queue, 0 = not | 1 when no route and no stop is found, unless the category is `app_quality` or `fares`; 0 after a staff save |
| `fingerprint` | TEXT, unique | Yes | 64 hexadecimal characters | SHA-256 of the stored text, lower case, letters and digits only. Declared nullable, but the code always fills it |
| `origin` | TEXT, default `sample` | No | `live`, `sample` | Whether the collector read live or sample data |

### 2.2 `override_log`: one staff change to one field

| Column | Type | Null | Allowed values | Comes from |
| :--- | :--- | :--- | :--- | :--- |
| `id` | INTEGER, primary key | No | Autoincrement | SQLite |
| `feedback_id` | INTEGER, foreign key to `feedback.id` | No | Existing feedback item | Item being corrected |
| `field` | TEXT | No | `sentiment`, `route`, `stop`, `category` | Field that changed |
| `old_value` | TEXT | Yes | Value before the change; null if it was blank | `feedback` |
| `new_value` | TEXT | Yes | Value after the change; null if cleared | Staff form or API |
| `changed_at` | TEXT, default current time | Yes | `YYYY-MM-DD HH:MM:SS`, UTC | SQLite |
| `changed_by` | TEXT | Yes | A `users.username` at the time of the change | Signed-in user |

### 2.3 `users`: dashboard accounts (TR6)

| Column | Type | Null | Allowed values | Comes from |
| :--- | :--- | :--- | :--- | :--- |
| `id` | INTEGER, primary key | No | Autoincrement | SQLite |
| `username` | TEXT, unique | No | Not blank | Admin page; one demo account per role on a new database |
| `password_hash` | TEXT | No | Werkzeug hash; the password itself is never stored | `generate_password_hash` |
| `role` | TEXT | No | `executive`, `staff`, `admin` | Admin page |

### 2.4 `runs`: one row per pipeline cycle (TR1, TR8)

| Column | Type | Null | Allowed values | Comes from |
| :--- | :--- | :--- | :--- | :--- |
| `id` | INTEGER, primary key | No | Autoincrement | SQLite |
| `kind` | TEXT | No | `nightly`, `manual`, `startup` | Trigger of the cycle |
| `started_at` | TEXT | No | `YYYY-MM-DDTHH:MM:SS`, local time | Start of the cycle, before the Node.js step when it runs |
| `finished_at` | TEXT | Yes | Same format; null while running | End of the cycle |
| `status` | TEXT, default `running` | No | `running`, `ok`, `failed` | Pipeline |
| `stored` | INTEGER | Yes | 0 or more; null while running | New feedback rows |
| `alerts` | INTEGER | Yes | 0 or more; null while running | Routes over the threshold |
| `message` | TEXT | Yes | Summary, or the error type and text | Pipeline and ingestion status |

### 2.5 `settings`: key and value pairs

| Column | Type | Null | Allowed values | Comes from |
| :--- | :--- | :--- | :--- | :--- |
| `key` | TEXT, primary key | No in practice (SQLite does not enforce it on a text key) | See below | Application |
| `value` | TEXT | No | See below | Application |

| `key` | `value` | Default | Set by |
| :--- | :--- | :--- | :--- |
| `alert_threshold` | Whole number, 1 or more | 3 (`TRFD_ALERT_THRESHOLD`) | Admin page |
| `alert_window_days` | 0 to 365; 0 counts all feedback | 30 | Admin page |
| `sources_enabled` | Comma-separated list of sources | All three | Admin page |
| `source_status` | JSON: mode (`live`, `sample`, `disabled`) and record count per source | None | Pipeline |
| `reference_version` | First 12 characters of the SHA-256 of `routes.csv` and `stops.csv` | None | Pipeline |

## 3. Data dictionary: files

### 3.1 `data/reviews.jsonl`: staging file

One JSON object per line, written by `packages/ingestion`. Never committed.

| Field | Type | Null | Allowed values | Comes from |
| :--- | :--- | :--- | :--- | :--- |
| `id` | string, unique | No | `source:externalId`; a SHA-256 hash replaces the ID when the source gives none | `ingest.js` |
| `recordType` | string | No | `review`, `collection-reference` (Google Places) | `ingest.js`, `google-maps.js` |
| `source` | string | No | `reddit`, `app-store`, `google-maps`, `yelp` (not loaded) | Adapter |
| `externalId` | string | Yes | ID at the source | Source |
| `locationId` | string | No | `id` in the locations file | Locations file |
| `locationName` | string | No | `name` in the locations file | Locations file |
| `locationSpecific` | boolean | No | true if the text names the location or the source ID identifies it | `location.js` |
| `locationMatch` | string | Yes | Matched alias, or `provider-place-id` | `location.js` |
| `title` | string | No | May be blank | Source |
| `text` | string | No | Raw text, before personal data is removed | Source |
| `rating` | number | Yes | 1 to 5; null for Reddit | Source |
| `publishedAt` | string | Yes | ISO 8601 | Source |
| `sourceUrl` | string | Yes | Link to the post or app | Source |
| `collectedAt` | string | No | ISO 8601, UTC | `ingest.js` |

A `collection-reference` record has only `id`, `recordType`, `source`, `locationId`, `placeId`, `collectedAt` and `note`. It holds no review text, because Google's terms do not allow it to be stored. The pipeline reads `title`, `text`, `source`, `recordType`, `publishedAt`, `collectedAt`, `locationSpecific` and `locationName`; the other fields are never loaded into SQLite.

### 3.2 `data/sample_feedback.json`: synthetic records (exclusion 10)

| Field | Type | Null | Allowed values |
| :--- | :--- | :--- | :--- |
| `source` | string | No | `reddit`, `app_store`, `google_maps` |
| `author` | string | May be absent | Fabricated name; dropped by the normalize step |
| `posted_at` | string | No | `YYYY-MM-DDTHH:MM:SS` |
| `text` | string | No | Fabricated feedback |

### 3.3 `data/routes.csv`: 178 routes (3 O-Train lines, 175 bus routes)

Built by `trfd/gtfs.py` from OC Transpo's GTFS Schedule feed.

| Field | Type | Blank | Allowed values | GTFS field |
| :--- | :--- | :--- | :--- | :--- |
| `route_id` | string, unique | No | Public route number, such as `1`, `88`, `R1` | `routes.route_short_name` |
| `name` | string | No | `Route n` or `O-Train Line n` | Built from the route number |
| `aliases` | string | Yes | Names riders use, separated by `\|` | Generated and hand-written |
| `description` | string | Yes | Ends of the route | `routes.route_long_name` |
| `mode` | string | No | `train`, `bus` | `routes.route_type` (0, 1 and 2 are trains) |

### 3.4 `data/stops.csv`: 61 stations

| Field | Type | Blank | Allowed values | GTFS field |
| :--- | :--- | :--- | :--- | :--- |
| `stop_name` | string, unique | No | Station name in English | `stops.stop_name` where `location_type` = 1 |
| `route_id` | string | Yes | The train line, only when exactly one serves the station | `stop_times`, `trips` |
| `aliases` | string | No | Names riders use, separated by `\|` | Generated and hand-written |
| `lat`, `lon` | decimal | No | Degrees, 5 decimals | `stops.stop_lat`, `stops.stop_lon` |
| `lines` | string | Yes | All train lines at the station, separated by spaces | `stop_times`, `trips` |

## 4. Integrity rules and known limits

- **Uniqueness:** the unique index on `fingerprint` and `INSERT OR IGNORE` make a repeated cycle store nothing new, so staff overrides are never overwritten.
- **Allowed values are checked in code, not by the database.** `store.validate` and `store.create_user` reject values outside the lists; the tables have no CHECK constraints.
- **The foreign key is declared but not enforced.** SQLite only enforces foreign keys after `PRAGMA foreign_keys = ON`, which `store.connect` does not set. `remove_sample`, which deletes sample items, deletes their log rows first. The only other delete is the one-time upgrade of a database from the first prototype, which clears `feedback` and leaves any old log rows behind.
- **Route and stop are not foreign keys**, because the reference lists are CSV files. A route dropped from the GTFS feed is removed from items at the next cycle (`store.retag`), except items staff have corrected.
- **TR9 and the staging file:** TR9 keeps only text, timestamp and source. SQLite adds only values derived from them, plus `origin`. The staging file also holds `title`, `rating` and `sourceUrl`, and its text has not been scrubbed yet.
- **Text with no letters a to z or digits** (for example only emoji) has an empty fingerprint, so only the first such item is kept. English text is not affected (exclusion 5).
- **Timestamps:** `posted_at` (live) and `changed_at` are UTC; `runs` uses local time, which TR8 is measured in.
