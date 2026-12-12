"""Run existing public crawlers with a replayable, per-source audit trail.

One process owns each source database. HTTP responses and discovered projects are
captured locally so coverage can be checked without repeating all detail calls.
"""
from __future__ import annotations

import argparse
import asyncio
import gzip
import hashlib
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str), encoding="utf-8")


async def collect(source: str, root: Path, round_name: str, retry_ids: set[str]):
    from app.core.config import AppConfig
    from app.crawlers.public_http import discard_reason
    from app.models import CrawlJob, RawShowItem, SourcePlatform
    import app.services.crawl as service

    home = root / source
    audit = home / round_name
    audit.mkdir(parents=True, exist_ok=True)
    cfg = AppConfig()
    cfg.crawl.max_pages = 0
    cfg.crawl.enrich_detail = True
    cfg.crawl.request_delay_seconds = 1.5
    cfg.crawl.detail_retry_attempts = 3
    cfg.crawl.detail_retry_delay_seconds = 3
    cfg.storage.backend = "sqlite"
    cfg.storage.run_subdir = False
    cfg.storage.db_path = str(home / "daxi.sqlite3")
    cfg.storage.output_dir = str(home)
    cfg.captcha.auto = False
    job = CrawlJob(sources=[SourcePlatform(source)], cities=["北京"], keywords=[],
                   max_pages=0, enrich_detail=True)
    original_factory = service.get_crawler
    state = {"source": source, "round": round_name, "started_at": datetime.now(timezone.utc).isoformat(),
             "requests": 0, "listed": 0, "enriched": 0, "complete": 0, "incomplete": 0,
             "list_finished": False, "last_title": ""}

    def progress():
        write_json(audit / "progress.json", state)

    def journal(event):
        with (audit / "events.jsonl").open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(event, ensure_ascii=False, default=str) + "\n")

    def instrument(src, session, config):
        crawler = original_factory(src, session, config)
        original_request, original_list, original_enrich = crawler.request, crawler.iter_list, crawler.enrich

        async def request(client, method, url, **kwargs):
            state["requests"] += 1
            number = state["requests"]
            entry = {"event": "http", "number": number, "method": method, "url": url,
                     "params": kwargs.get("params"), "json": kwargs.get("json")}
            try:
                response = await original_request(client, method, url, **kwargs)
                body_path = audit / "http" / f"{number:05}.body.gz"
                body_path.parent.mkdir(parents=True, exist_ok=True)
                body_path.write_bytes(gzip.compress(response.content))
                entry.update(status=response.status_code, body=str(body_path.relative_to(root)),
                             bytes=len(response.content), sha256=hashlib.sha256(response.content).hexdigest())
                journal(entry)
                progress()
                return response
            except Exception as exc:
                entry["error"] = repr(exc)
                journal(entry)
                progress()
                raise

        async def listing(client, **kwargs):
            try:
                if retry_ids:
                    candidates = {}
                    for path in sorted(home.glob("*/list-items/*.json")):
                        value = json.loads(path.read_text())
                        if value["source_id"] in retry_ids:
                            candidates[value["source_id"]] = RawShowItem.model_validate(value)
                    missing = retry_ids - candidates.keys()
                    if missing:
                        raise ValueError(f"retry IDs not discovered: {sorted(missing)}")
                    for item in candidates.values():
                        state["listed"] += 1
                        yield item
                else:
                    async for item in original_list(client, **kwargs):
                        state["listed"] += 1
                        name = hashlib.sha256(item.source_id.encode()).hexdigest()[:24]
                        write_json(audit / "list-items" / f"{name}.json", item.model_dump(mode="json"))
                        journal({"event": "listed", "source_id": item.source_id, "title": item.title,
                                 "city": item.city, "discard_before_detail": discard_reason(item)})
                        progress()
                        yield item
                state["list_finished"] = True
                progress()
            except Exception as exc:
                state["list_error"] = repr(exc)
                progress()
                raise

        async def enrich(client, item):
            state["last_title"] = item.title
            try:
                result = await original_enrich(client, item)
            except Exception as exc:
                item.raw_payload.setdefault("detail", {}).update(detail_complete=False, error=repr(exc))
                result = item
                raise
            finally:
                result = locals().get("result", item)
                detail = result.raw_payload.get("detail", {})
                state["enriched"] += 1
                state["complete" if detail.get("detail_complete") else "incomplete"] += 1
                name = hashlib.sha256(result.source_id.encode()).hexdigest()[:24]
                write_json(audit / "details" / f"{name}.json", result.model_dump(mode="json"))
                journal({"event": "detail", "source_id": result.source_id, "title": result.title,
                         "complete": detail.get("detail_complete", False),
                         "sessions": len(result.sessions_raw), "discard_after_detail": discard_reason(result)})
                progress()
            return result

        crawler.request, crawler.iter_list, crawler.enrich = request, listing, enrich
        return crawler

    service.get_crawler = instrument
    progress()
    try:
        result = await service.run_crawl(job, cfg)
        write_json(audit / "result.json", result.model_dump(mode="json"))
        state["errors"] = result.errors
    finally:
        service.get_crawler = original_factory
        state["finished_at"] = datetime.now(timezone.utc).isoformat()
        progress()
    print(json.dumps(state, ensure_ascii=False), flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--sources", required=True)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--round", default="initial")
    parser.add_argument("--retry-ids", default="")
    args = parser.parse_args()
    root = args.output.resolve()
    os.environ["DAXI_DATA_DIR"] = str(root / "runtime")
    from app.utils.logging import setup_logging
    setup_logging()
    for source in args.sources.split(","):
        asyncio.run(collect(source, root, args.round, set(filter(None, args.retry_ids.split(",")))))


if __name__ == "__main__":
    main()
