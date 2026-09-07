# Damai release safety and data integrity design

Date: 2026-09-07
Status: approved in chat for specification; implementation pending written-spec review

## Goal

Make the current working tree safe to release by closing the confirmed crawler, storage, API, and frontend contract gaps without discarding or rewriting the existing 13-file uncommitted change set.

The implementation covers confirmed P0 and high-severity findings. Broad module decomposition, visual redesign, and unrelated cleanup remain out of scope.

## Compatibility constraints

- Preserve the existing public crawl request fields and existing stored Show payload fields.
- Additive response fields are allowed; existing clients must continue to work.
- Keep local-first operation and the current GET/POST-only CORS policy.
- Never silently substitute a different city, filter, or page limit.
- A task may report partial completion, but must not report full success after a material crawl failure.
- Existing databases must migrate on normal recrawl without a manual destructive reset.
- Preserve all pre-existing uncommitted user changes and build each fix as a focused patch on top.

## 1. Current-change release blockers

### Logging lifecycle

`get_logger()` may remain the shared entry point, but file logging is optional infrastructure. Directory creation and file-handler construction must both catch `OSError`; failure to open `server.log` or `task.log` falls back to console/root logging and never prevents module import or service startup.

`LogManager.shutdown()` must remove its task handler from every logger before closing it, reset the cached handler, and allow a later `get_logger()` call to create a working handler. Tests cover an unwritable path, repeated initialization, shutdown, and reinitialization.

### Damai search document identity

The active search page must match host, path, city, category, theatre, and keyword for the requested entry. Missing and blank query parameters normalize to the same empty value. An actual non-empty filter never matches an expected empty filter. Pagination-only parameters remain ignored.

Tests cover stale city, stale category, stale theatre, stale keyword, encoding/order differences, and canonical omission of empty values.

### Showstart sale status

For a show whose performance has ended, `ended` wins. Otherwise ticket sale windows determine state:

- any currently open window: `onsale`;
- all windows start in the future: `presale`;
- all windows ended: `off_sale`;
- incomplete or contradictory windows: fall back to the performance-time rule.

Each ticket tier receives the corresponding status and `salable` value from its own window. Project and session status use the aggregate rule. Tests freeze time and cover active, future, expired, mixed, missing, and already-performed cases.

### Showstart detail presentation

The details UI exposes the newly persisted end time, description, venue contact, coordinates when present, pictures, original price, sale window, and ticket instruction. Empty fields are omitted rather than rendered as blank labels. The source footer includes Showstart.

## 2. Data safety and stable identity

### Clear request validation

`scope` is restricted to `all`, `selected`, or `filtered`. `selected` requires at least one ID. `filtered` requires at least one effective filter after trimming. Invalid scopes and empty filtered requests return HTTP 422/400 and perform no writes.

While a crawl is active, destructive clear operations return HTTP 409. This is the first-line guard against clear/checkpoint races in the single-process desktop service.

### Atomic checkpoints and large batches

SQLite key lookups are chunked below expression and variable limits. A 2,000-project checkpoint must succeed.

Add a storage-level checkpoint operation that persists raw items and normalized shows in one SQLite transaction. The crawler callback and final flush use that operation, so injected failures leave both tables in the previous complete state. JSON snapshots are written after the database commit and use atomic file replacement.

### Stable show and session IDs

Project fallback IDs use SHA-256 over stable canonical source fields instead of Python `hash()`.

Split-session IDs use a deterministic session identity:

1. platform `session_id` when available;
2. otherwise normalized start/end time, session name, venue, and source project ID;
3. a deterministic collision suffix only when two sessions have the same identity within one project.

The public form is `<project-id>:s:<16-hex-digest>` with an optional deterministic collision suffix. On recrawl, storage already replaces all rows for `(source, source_id)`, so ordinal IDs migrate naturally without duplicate siblings. Tests cover inserting an earlier session, deleting a middle session, reordered equal-time sessions, and single/multiple-session transitions.

### Safe deletion

Deleting selected or filtered split rows deletes a raw item only when no remaining show row references its `(source, source_id)`. Single-row UI deletion calls the existing selected-clear API and reloads the current page.

### Editable records

Add a POST update endpoint compatible with the local CORS policy. It validates an editable Show payload, updates both payload JSON and indexed query columns in one transaction, and returns the stored record. The frontend maps flat edit fields back into `venue`, `price`, `artists`, `extras`, and core fields, calls the endpoint, and reloads the row. Identity/source fields stay immutable.

## 3. Platform contracts and recovery

### Platform-aware cities

Maoyan unknown cities are rejected or skipped with a structured task error; they never fall back to Beijing. The frontend city selector uses Maoyan's explicit supported set and Showstart's dynamic options. For multiple platforms, the UI shows/selects the union and the backend reports unsupported platform/city pairs instead of substituting data.

### Pagination and keyword semantics

`max_pages=0` means continue until a trustworthy terminal condition for every platform. Each all-pages loop stops on an empty page, declared final page, or repeated page fingerprint; it has a high emergency ceiling with a clear error rather than looping forever.

Maoyan fetches each city/category page sequence once. When keywords are supplied, it applies normalized title matching to the collected records and does not repeat identical network requests for every keyword. Keyword limitations are visible in task output.

### Failure and checkpoint semantics

Damai, Maoyan, and Showstart emit discovered page items immediately. A later page failure preserves earlier page checkpoints and records a structured error. Job state adds `partial` for runs with persisted results plus errors; runs with no persisted result and an error remain `failed`. The UI displays partial status and error counts.

Showstart malformed records are isolated per item. Empty or failed detail responses set `detail_pending`; they do not claim `detail_complete`. Damai/Showstart detail failures contribute to partial status.

### Backfill progress

Backfill processes checkpoint IDs in advancing chunks and persists the remaining queue after each chunk. It respects cooldown/resume metadata. A 1,001-item checkpoint reaches the final item on the second batch instead of repeating the first 1,000.

## 4. Frontend truthfulness and export contract

Bingtuo credential status is informational. It does not block Showstart, manual captcha mode, or local solver modes. Provider requirements are enforced by the backend configuration actually used for the selected source.

The nonfunctional auto-retry switch and blanket marketing claim are removed in this patch. Retry behavior will only be exposed again when a backend request field and observable retry policy exist.

The single-delete action calls the backend and refreshes data. Edit success is shown only after the update endpoint returns successfully. Error messages preserve the existing record in the UI.

Restore the documented Beijing 36-column export header and order using the repository's previously implemented template. Add exact CSV and XLSX header tests. The data table may retain UI-only poster/action columns, but exported files must match the 36-column contract.

Settings GET/update responses never return the stored Bingtuo password. Responses expose `has_password`; blank or masked password on update preserves the existing secret, and an explicit clear operation removes it.

## 5. Operational controls

Cap retained completed jobs and exclude full log arrays from the default jobs list response. The single-job endpoint keeps detailed logs. Release CI runs backend tests, frontend build, and Rust tests before packaging.

Update static API documentation for the update endpoint, clear validation, `partial` state, platform city behavior, and 36-column export.

## Verification

Every behavior change starts with a focused failing regression test and follows red-green-refactor. Required final checks:

- complete Python test suite;
- focused 999/1,000/2,000-row SQLite tests and transaction failure injection;
- session-ID stability and deletion provenance tests;
- frontend component tests for credential gating, edit, delete, partial state, and platform cities;
- frontend production build;
- Rust tests;
- `git diff --check` and Python compileall;
- browser verification of Showstart start without Bingtuo, real edit persistence, real single deletion, and restored values after reload;
- one controlled single-city, three-page live crawl, including the real captcha/provider chain if it is triggered.

External calls and captcha spend stay limited to this final controlled verification.
