# Damai Release Safety Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Remove every confirmed release blocker and high-severity data, crawler, API, and frontend contract defect from the approved design.

**Architecture:** Keep the existing crawler and local FastAPI/Tauri structure. Establish stable identities and atomic persistence first, then make crawlers emit recoverable page checkpoints and truthful partial states, and finally wire the frontend to the real API contracts. Use small pure helpers for status, payload mapping, and platform capability decisions so both Python and Node built-in tests can exercise behavior without live services.

**Tech Stack:** Python 3.12, FastAPI, Pydantic v2, SQLite, pytest/pytest-asyncio, Vue 3, Vite, Node built-in test runner, Rust/Tauri.

**Spec:** `docs/superpowers/specs/2026-09-07-damai-release-safety-design.md`

## Global Constraints

- Preserve the existing public crawl request fields and stored Show payload fields; additive response fields are allowed.
- Preserve all source changes that were already uncommitted before this plan.
- Do not stage or commit source files during task execution because task-owned files contain pre-existing work; root reviews the combined patch against the recorded baseline.
- Keep GET/POST-only local CORS compatibility.
- Never substitute a different city, filter, or page limit silently.
- Every production behavior change begins with a focused failing test and a recorded RED result.
- External calls and captcha spend occur only during final controlled verification.

---

### Task 1: Fail-open logging lifecycle

**Files:**
- Modify: `app/utils/logging.py`
- Test: `tests/test_logging.py`

**Interfaces:**
- Produces: `LogManager.get_logger(...) -> logging.Logger` that never raises solely because a file cannot open.
- Produces: `LogManager.shutdown() -> None` that detaches and closes the managed task handler.

- [ ] Write tests that monkeypatch `TimedRotatingFileHandler` to raise `PermissionError`, assert `get_logger("app.test", log_path=tmp_path)` returns a usable logger, attach one handler to two loggers, call shutdown, and assert the handler is absent from both logger handler lists.
- [ ] Run `.venv/bin/python -B -m pytest tests/test_logging.py -q -p no:cacheprovider`; record failures at handler construction and handler retention.
- [ ] Catch `OSError` around both rotating handler constructors. Track logger objects receiving the shared task handler in a `weakref.WeakSet`; shutdown removes the handler from every tracked logger before closing and clears the set.
- [ ] Re-run the focused test and `tests/test_router_crawl.py`; both must pass.

### Task 2: Exact Damai search identity

**Files:**
- Modify: `app/crawlers/damai/crawler.py`
- Test: `tests/test_crawler_parse.py`

**Interfaces:**
- Produces: `DamaiCrawler._is_search_entry_page(page, entry) -> bool` with exact normalized values for `cty`, `ctl`, `tn`, and `keyword`.

- [ ] Add separate tests where expected category, theatre, or keyword is blank and the actual URL retains a non-empty old value; add one test where empty parameters are omitted and one where query order/encoding differs.
- [ ] Run the named tests and confirm each stale-value case currently returns true.
- [ ] Compare `first(expected_q, key)` and `first(actual_q, key)` unconditionally for all four semantic keys. Treat missing and blank as `""`; continue ignoring pagination keys.
- [ ] Re-run all `tests/test_crawler_parse.py` tests.

### Task 3: Showstart ticket-window status and detail model

**Files:**
- Modify: `app/crawlers/showstart/crawler.py`
- Modify: `app/pipeline/normalize.py`
- Test: `tests/test_showstart_crawler.py`
- Test: `tests/test_normalize.py`

**Interfaces:**
- Produces: `_ticket_window_status(ticket, now) -> tuple[str, bool]` and aggregate `_status_from_tickets(tickets, now=None) -> str`.
- Produces: tier `status/salable`, session status, and project `status_raw` from the same decision.

- [ ] Add time-relative tests for active, future, expired, mixed, missing-window, and performance-ended records. Assert both raw project/session status and each tier's status/salable.
- [ ] Run focused tests and verify the expired and future cases fail because `_status_from_tickets` is not connected.
- [ ] Implement per-ticket classification, aggregate it with `onsale` priority, then `presale` when all known windows are future, then `off_sale` when all known windows ended. Apply `ended` after performance end and fall back for incomplete/contradictory windows.
- [ ] Normalize `detail_complete` only when a non-empty, usable detail payload exists; empty detail sets `detail_pending` for Showstart as well as Damai.
- [ ] Re-run Showstart and normalization tests.

### Task 4: Stable project and session identities

**Files:**
- Modify: `app/pipeline/normalize.py`
- Test: `tests/test_normalize.py`
- Test: `tests/test_sqlite_storage.py`

**Interfaces:**
- Produces: `_fallback_source_id(raw) -> str` based on SHA-256.
- Produces: `_session_identity(show, session) -> str` and IDs `<project-id>:s:<16-hex>` with deterministic `:<n>` collision suffixes.

- [ ] Add a subprocess test with `PYTHONHASHSEED=1` and `2` asserting identical fallback IDs.
- [ ] Add tests that insert an earlier session, delete a middle session, reorder equal-time sessions, and move between one and multiple sessions; unchanged sessions must keep IDs.
- [ ] Run the focused tests and record ordinal-ID and randomized-hash failures.
- [ ] Use SHA-256 over canonical source/url/title/venue/time for missing project IDs. Hash `session_id` when present; otherwise hash project ID, normalized start/end, normalized name, and venue. Sort collision peers deterministically before suffixing.
- [ ] Make the storage boundary split any aggregate containing one or more sessions so one-session input cannot keep the unsuffixed project ID.
- [ ] Re-run normalization and SQLite storage tests.

### Task 5: Atomic and scalable checkpoints

**Files:**
- Modify: `app/repositories/storage/base.py`
- Modify: `app/repositories/storage/sqlite_store.py`
- Modify: `app/repositories/storage/json_store.py`
- Modify: `app/services/crawl.py`
- Test: `tests/test_sqlite_storage.py`
- Test: `tests/test_crawl_service.py`

**Interfaces:**
- Produces: `Storage.save_checkpoint(raw_items: list[RawShowItem], shows: list[Show]) -> tuple[Path, Path]`.
- SQLite override persists both datasets in one transaction; default/JSON implementation preserves snapshot semantics.

- [ ] Add 998, 999, 1,000, and 2,000 project tests. Add an injected failure between raw and show writes and assert neither table advances.
- [ ] Run focused tests and record expression-depth failure and partial raw commit.
- [ ] Refactor SQLite raw/show logic into internal methods accepting a connection and no internal commit. Preload existing rows in chunks of at most 300 project keys using bounded OR expressions.
- [ ] Implement `save_checkpoint()` with `BEGIN IMMEDIATE`, both internal writes, one commit, and rollback on any exception. Write JSON mirrors through temporary files and `Path.replace()` only after commit.
- [ ] Replace paired `save_raw()`/`save_shows()` calls in discovered, detail, and final service paths with `save_checkpoint()`.
- [ ] Re-run storage and crawl-service tests.

### Task 6: Safe clear, delete, and real update API

**Files:**
- Modify: `app/repositories/show_repo.py`
- Modify: `app/routers/shows.py`
- Modify: `app/services/crawl_jobs.py`
- Test: `tests/test_router_shows_mutations.py`
- Test: `tests/test_sqlite_storage.py`

**Interfaces:**
- Produces: `ClearRequest.scope: Literal["all", "selected", "filtered"]`.
- Produces: `ShowRepository.update_show(show_id: str, patch: dict[str, Any]) -> dict[str, Any] | None`.
- Produces: `POST /api/shows/{show_id}/update`.

- [ ] Add TestClient tests for invalid scope, empty filtered request, active-crawl 409, selected sibling deletion, immutable identity fields, persisted nested-field update, and indexed-column synchronization.
- [ ] Run the tests and confirm invalid scope/empty filter delete, sibling raw disappears, and update route is missing.
- [ ] Require at least one trimmed filter for filtered scope and reject destructive clear while manager.active is pending/running.
- [ ] After deleting show rows, delete raw only for pairs with no remaining `shows` row. Chunk selected IDs.
- [ ] Validate update input with an explicit patch model; reject `id`, `source`, and `source_id`. Merge allowed core, venue, price, artists, and extras fields, validate through `Show`, then update payload and indexed columns in one transaction.
- [ ] Re-run mutation, repository, and router tests.

### Task 7: Advancing backfill checkpoints

**Files:**
- Modify: `scripts/backfill_detail.py`
- Test: `tests/test_backfill_detail.py`

**Interfaces:**
- Produces: checkpoint loading that honors `state` and `resume_after`, removes completed IDs after every batch, and advances past item 1,000.

- [ ] Add a 1,001-ID test running two batches and asserting ID 1,001 is reached; add a future `resume_after` test.
- [ ] Run the tests and record repetition of the first 1,000 and cooldown violation.
- [ ] Persist the remaining queue after each completed batch, delete the checkpoint only when the remaining queue is empty, and skip future cooldown entries without discarding them.
- [ ] Re-run `tests/test_backfill_detail.py`.

### Task 8: Maoyan city, pagination, keyword, and failure contracts

**Files:**
- Modify: `app/crawlers/maoyan/crawler.py`
- Modify: `app/routers/sources.py`
- Test: `tests/test_crawler_parse.py`
- Test: `tests/test_router_sources.py`

**Interfaces:**
- Produces: `maoyan_supported_cities() -> list[str]` and a source-options response containing Maoyan cities.
- Produces: page-by-page callbacks and `max_pages=0` terminal behavior.

- [ ] Add tests that unknown city raises a descriptive error, six non-empty pages plus an empty page are all requested with limit zero, repeated pages stop with an error, keywords filter normalized titles without duplicate network sequences, page callbacks fire before page two, and page-two transport/non-200/JSON failures propagate.
- [ ] Run focused tests and record fallback-to-Beijing, five-page cap, ignored keyword, deferred callback, and swallowed failure behavior.
- [ ] Reject unsupported cities. Remove the fixed five-page cap. Fingerprint ordered project IDs per page and raise after a repeated non-empty page or emergency ceiling.
- [ ] Fetch a city/category sequence once and apply any-keyword matching to normalized titles. Emit each page through `on_items_discovered` before requesting the next page. Preserve collected data through checkpoints, then propagate material errors.
- [ ] Expose Maoyan cities from the source-options API and re-run focused tests.

### Task 9: Showstart recoverable pagination and malformed records

**Files:**
- Modify: `app/crawlers/showstart/crawler.py`
- Test: `tests/test_showstart_crawler.py`

**Interfaces:**
- Produces: per-page `on_items_discovered` callbacks, repeated-page guard, and per-record isolation.

- [ ] Add tests where page two raises after page one emitted, totalPage is absent and identical pages repeat, one record lacks `id`, and every requested city is unsupported.
- [ ] Run focused tests and verify page one currently has no checkpoint, repeated pages loop, and the malformed record aborts the source.
- [ ] Emit each parsed list page immediately, fingerprint source IDs, stop duplicate pages with a structured error, catch/log individual record validation failures, and raise a source-level error when all city requests are unsupported.
- [ ] Re-run Showstart tests.

### Task 10: Partial job state and bounded history

**Files:**
- Modify: `app/services/crawl_jobs.py`
- Modify: `app/routers/crawl.py`
- Test: `tests/test_router_crawl.py`

**Interfaces:**
- Produces: `JobState.PARTIAL = "partial"`.
- Produces: `JobRecord.to_dict(include_logs: bool = True)`; list uses false, single/active use true.

- [ ] Add tests for results+errors becoming partial, errors with zero results becoming failed, default list omitting log bodies, single job retaining logs, and completed history trimming to 100 records.
- [ ] Run focused tests and record current failed state and unbounded payload/history.
- [ ] Assign partial when persisted raw/show count is positive and errors exist. Retain detailed translated errors. Trim oldest completed jobs after submit/completion while never removing the active job.
- [ ] Make list responses return `log_count` and omit `logs`; keep detailed logs in active/single responses.
- [ ] Re-run job/router tests.

### Task 11: Truthful frontend controls and real mutations

**Files:**
- Create: `web/src/utils/crawlCapabilities.js`
- Create: `web/src/utils/showMutations.js`
- Create: `web/tests/crawlCapabilities.test.js`
- Create: `web/tests/showMutations.test.js`
- Modify: `web/package.json`
- Modify: `web/src/api.js`
- Modify: `web/src/views/CrawlView.vue`
- Modify: `web/src/views/ShowsView.vue`
- Modify: `web/src/components/custom/ShowDetailModal.vue`

**Interfaces:**
- Produces: `supportedCitiesForPlatform(platform, staticCities, sourceOptions)`.
- Produces: `buildShowPatch(editRow)`.
- Consumes: source options, partial state, and update API from Tasks 6, 8, and 10.

- [ ] Add `node --test` tests for platform-aware city lists, Showstart submission without Bingtuo, edit patch nesting, and selected delete payload. Add `npm test` script using `node --test tests/*.test.js`.
- [ ] Run `npm test` and record missing helper failures.
- [ ] Use Maoyan's explicit cities and Showstart's dynamic cities in the selector. Remove the global Bingtuo start guard. Keep credential status informational.
- [ ] Remove the nonfunctional auto-retry switch and all blanket retry marketing copy.
- [ ] Wire single delete to `clearData({scope:"selected", ids: row.id})`, wire edit to the update API with `buildShowPatch`, and reload after success. Keep the row unchanged after errors.
- [ ] Render Showstart detail additions only when populated and include Showstart in the source footer.
- [ ] Display partial jobs distinctly and fetch a single job for detailed logs when selected.
- [ ] Run `npm test` and `npm run build`.

### Task 12: Export, settings secrets, release gates, and documentation

**Files:**
- Modify: `app/services/export.py`
- Modify: `app/routers/settings.py`
- Modify: `tests/test_export.py`
- Modify: `tests/test_settings.py`
- Modify: `.github/workflows/release.yml`
- Modify: `docs/architecture/API文档.md`

**Interfaces:**
- Produces: exact 36-column CSV/XLSX header order.
- Produces: settings response with `has_password` and no stored password value.

- [ ] Add exact header tests for CSV and XLSX. Add settings tests asserting GET/update never return the secret, blank/masked input preserves it, and `clear_password=true` removes it.
- [ ] Run focused tests and record the 14-column and secret-exposure failures.
- [ ] Restore the 36-column header and flattening map from the repository's pre-`f2b7621` implementation, retaining current title and price fixes.
- [ ] Add `clear_password: bool = False`; merge updates with stored settings, preserve on blank/mask, clear only when explicit, and respond with masked state.
- [ ] Add backend pytest, frontend test/build, and Rust test steps before packaging jobs in release CI.
- [ ] Update API docs for update, clear validation, source cities, partial state, list log summaries, and export columns.
- [ ] Re-run focused tests and validate workflow syntax by inspection plus existing stamp tests.

### Task 13: Integrated and live verification

**Files:**
- Verify only; production edits require a new failing regression test and return to the owning task.

- [ ] Run `.venv/bin/python -B -m pytest -q -p no:cacheprovider`.
- [ ] Run `.venv/bin/python -B -m compileall -q app`.
- [ ] Run `npm test` and `npm run build` in `web`.
- [ ] Run `cargo test --manifest-path web/src-tauri/Cargo.toml`.
- [ ] Run `git -c core.fsmonitor=false diff --check` and inspect the final diff against the pre-plan baseline.
- [ ] Start the local backend and frontend, then browser-verify Showstart start without Bingtuo, edit persistence after reload, single deletion after reload, platform-aware cities, partial state, and Showstart detail fields.
- [ ] Run one controlled single-city three-page crawl. If captcha appears, verify payload capture, Bingtop dual upload, drag validation, and continuation. Record health, port, balance response, request chain, counts, and final job state.
