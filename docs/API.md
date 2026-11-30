# API Specification

WBS 1.4.5, scope deliverable 12. Describes the code on `main` as of commit `d11624e` (Nov 29, 2026). The responses in sections 2 to 5 were taken from the running app on the sample dataset. Field definitions are in [DATA_MODEL.md](DATA_MODEL.md).

## 1. Conventions

| Item | Rule |
| :--- | :--- |
| Base address | `http://localhost:5000` (`http://localhost:8080` with the Docker command in the README) |
| Format | JSON, UTF-8. Dates are `YYYY-MM-DDTHH:MM:SS` |
| Sign-in | Session cookie from `POST /login`. Required for everything except `/health` and `/login` |
| Roles (TR6) | `executive` reads; `staff` also overrides; `admin` also manages. A higher role can do what a lower one can |
| Forms | HTML forms carry a `csrf` token from the page. The JSON API accepts only `application/json` instead |
| Errors | `{"error": "..."}` with the status codes below. A wrong HTTP method returns 405 as an HTML page |

| Status | Meaning on `/api/` |
| :--- | :--- |
| 200 | Done |
| 400 | A value is not allowed |
| 401 | Not signed in |
| 403 | The role is too low |
| 404 | No such item or address |
| 405 | Wrong HTTP method |
| 415 | The body is not a JSON object |

### Endpoints

| Method and path | Role | Returns | Purpose |
| :--- | :--- | :--- | :--- |
| `GET /health` | None | JSON | Check that the app is running |
| `GET /api/feedback` | executive | JSON | Feedback items, filtered |
| `GET /api/hotspots` | executive | JSON | Hotspots by route and station, and alerts |
| `POST /api/feedback/<id>/override` | staff | JSON | Correct an item (TR5) |
| `GET, POST /login`, `POST /logout` | None | HTML | Sign in and out |
| `GET /` | executive | HTML | Dashboard |
| `GET /feedback` | executive | HTML | Feedback table and manual queue |
| `GET /feedback/<id>` | executive | HTML | One item and its override history |
| `POST /feedback/<id>` | staff | HTML | Retagging form (TR5) |
| `GET /admin`, `POST /admin/...` | admin | HTML | Settings, users, run collection |

## 2. `GET /health`

200: `{"status": "ok"}`. No sign-in.

## 3. `GET /api/feedback`

Feedback items, newest first. There is no paging. All parameters are optional and are combined with AND.

| Parameter | Value | Effect |
| :--- | :--- | :--- |
| `source` | `reddit`, `app_store`, `google_maps` | One source |
| `sentiment` | `negative`, `neutral`, `positive` | One sentiment |
| `route` | A `route_id`, such as `1`, `88`, `R1` | One route |
| `stop` | A `stop_name`, such as `Hurdman` | One station |
| `category` | A category from the data dictionary | One issue category |
| `needs_review` | `1` | Manual tagging queue only (TR4) |
| `q` | Text | Items whose text contains it |
| `days` | Whole number | Items from the last n days |

A value that matches nothing returns `[]`. A `days` value that is not a whole number, and any other parameter, is ignored.

Example: `GET /api/feedback?sentiment=negative&route=1&days=365`

```json
[
  {
    "id": 86,
    "source": "google_maps",
    "posted_at": "2026-11-23T11:45:00",
    "text": "Trash was left around Hurdman platform and the entrance felt unsafe.",
    "sentiment": "negative",
    "confidence": 0.7,
    "route": "1",
    "stop": "Hurdman",
    "category": "cleanliness",
    "needs_review": 0,
    "origin": "sample",
    "fingerprint": "400280596307049927b24964f8232a638ed7426f1eafe485dc1dd64ea28fac01"
  }
]
```

(The first of 15 items. `route` and `stop` are `null` when not resolved.) Error: 401.

## 4. `GET /api/hotspots`

No parameters. Returns one object with three lists:

| List | One entry is | Fields |
| :--- | :--- | :--- |
| `hotspots` | Negative items for a route and category, worst first | `route`, `category`, `negative` |
| `stops` | A station, for the map | `stop`, `route` (nullable), `lines` (list), `lat`, `lon`, `total`, `negative` |
| `alerts` | A route at or over the alert threshold in the alert window | `route`, `negative` |

```json
{
  "hotspots": [{"route": "1", "category": "accessibility", "negative": 6}],
  "stops": [{"stop": "Airport", "route": "4", "lines": ["4"], "lat": 45.3234, "lon": -75.66817, "total": 0, "negative": 0}],
  "alerts": [{"route": "1", "negative": 9}]
}
```

(The first entry of each list.) Error: 401.

## 5. `POST /api/feedback/<id>/override`

Corrects an item. The old value is kept in `override_log` with the user and time (TR5). Saving takes the item out of the manual queue.

Body: a JSON object with any of these fields. Other fields are ignored.

| Field | Allowed values | Notes |
| :--- | :--- | :--- |
| `sentiment` | `negative`, `neutral`, `positive` | Sets `confidence` to 1.0 |
| `category` | A category from the data dictionary | |
| `route` | A `route_id` in `routes.csv`, or `null` | `null` or blank clears it |
| `stop` | A `stop_name` in `stops.csv`, or `null` | `null` or blank clears it |

200: the updated item, with the fields shown in section 3.

| Request | Response |
| :--- | :--- |
| `{"route": "7", "category": "delays"}` | 200, with `"route": "7"`, `"category": "delays"`, `"needs_review": 0` |
| `{"sentiment": "positive"}` | 200, with `"sentiment": "positive"`, `"confidence": 1.0` |
| `{"route": null}` | 200, with `"route": null` |
| `{}` | 200; nothing changes except `"needs_review": 0` |
| `{"route": "999"}` | 400 `{"error": "Unknown route: 999"}` |
| `{"route": 7}` | 400 `{"error": "route must be text"}` |
| `[1]`, invalid JSON, or a form | 415 `{"error": "Send a JSON object, for example {\"route\": \"97\"}."}` |
| Any body, signed out | 401 `{"error": "Sign in required."}` |
| Any body, as `executive` | 403 |
| An `id` that does not exist | 404 `{"error": "No feedback item with that ID."}` |

## 6. HTML forms

All need a `csrf` field taken from the page; without it the response is 400. The status after success is 302.

| Form | Role | Fields |
| :--- | :--- | :--- |
| `POST /login?next=<path>` | None | `username`, `password`. A wrong password shows the form again (200) |
| `POST /logout` | None | |
| `POST /feedback/<id>` | staff | `sentiment`, `route`, `stop`, `category`, `next` |
| `POST /admin/settings` | admin | `alert_threshold` (1 or more), `alert_window_days` (0 to 365), `source_reddit`, `source_app_store`, `source_google_maps` (at least one) |
| `POST /admin/users` | admin | `username`, `password`, `role` |
| `POST /admin/users/<id>/delete` | admin | Your own account cannot be deleted |
| `POST /admin/run` | admin | `ingest` (when set, runs the Node.js step first) |

Signed out, these and the pages redirect to `/login` (302). A role that is too low gets 403.

## 7. Example client (PowerShell)

```powershell
$url = "http://localhost:5000"
$page = Invoke-WebRequest "$url/login" -SessionVariable s -UseBasicParsing
$csrf = [regex]::Match($page.Content, 'name="csrf" value="([^"]+)"').Groups[1].Value
$form = @{ username = "staff"; password = "trfd-demo"; csrf = $csrf }
Invoke-WebRequest "$url/login" -Method Post -Body $form -WebSession $s -UseBasicParsing | Out-Null

$queue = Invoke-RestMethod "$url/api/feedback?needs_review=1" -WebSession $s
$id = $queue[0].id
Invoke-RestMethod "$url/api/feedback/$id/override" -Method Post -WebSession $s `
    -ContentType "application/json" -Body '{"category": "delays"}'
```

## 8. Internal interfaces

### 8.1 Reddit collector (`packages/reddit-devvit`)

`POST /external/reviews/search` on the Devvit app, called by the ingestion package. Read from the code; it has not been run live, because it needs Reddit's approval.

| Item | Value |
| :--- | :--- |
| Header | `Authorization: Bearer devvit_at_...` (managed app token) |
| Body | `query` (required), `subreddit` (default `all`), `limit` (1 to 100, default 25) |
| 200 | `{"posts": [{"id", "title", "body", "author", "createdAt", "permalink"}]}`, newest first |
| 400 | `{"error": "query is required"}` |

`author` is dropped by the ingestion package and never stored (TR9).

### 8.2 Ingestion to pipeline

The Node.js package writes `data/reviews.jsonl`, one JSON record per line, and the Python pipeline reads it. The record is defined in [DATA_MODEL.md](DATA_MODEL.md), section 3.1. The command prints a summary: `{"fetched": 34, "stored": 34, "errors": []}`.

### 8.3 Python modules

| Function | Input | Returns |
| :--- | :--- | :--- |
| `collectors.collect(enabled, path)` | Enabled sources, staging file | Raw records, and the mode of each source |
| `pipeline.process(raw_records)` | Raw records | Cleaned, scored and tagged records |
| `pipeline.run_cycle(db_path, kind, note, started_at)` | Database, trigger | New items stored, alerts raised |
| `sentiment.score(text)` | Scrubbed text | Label, confidence |
| `tagging.tag(text, hint, source)` | Scrubbed text, location hint | `route`, `stop`, `category`, `needs_review` |
| `store.save(conn, records)` | Processed records | Number of new items |
| `store.query(conn, limit, **filters)` | Filters of section 3 | Items |
| `store.override(conn, feedback_id, changes, user)` | Changes of section 5 | Updated item, or `None` |
| `alerts.check(conn, threshold, window_days)` | Settings by default | Routes over the threshold |
| `scheduler.nightly_cycle(db_path, kind)` | Database | Ingestion status, new items, alerts |
