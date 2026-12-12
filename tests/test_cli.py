from __future__ import annotations

import json

from typer.testing import CliRunner

import app.cli as cli
from app.core import paths


def test_show_config_uses_user_config_when_path_is_omitted(monkeypatch, tmp_path):
    runtime_config = tmp_path / "configs" / "default.yaml"
    runtime_config.parent.mkdir(parents=True)
    runtime_config.write_text(
        "captcha:\n  provider: bingtop\n  username: runtime-user\n  password: runtime-pass\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(paths, "config_path", lambda: runtime_config)

    result = CliRunner().invoke(cli.app, ["show-config"])

    assert result.exit_code == 0, result.stdout
    payload = json.loads(result.stdout)
    assert payload["captcha"]["provider"] == "bingtop"
    assert payload["captcha"]["username"] == "runtime-user"


def test_serve_defaults_to_frontend_backend_port(monkeypatch):
    captured: dict[str, object] = {}

    monkeypatch.setattr(cli, "setup_logging", lambda *args, **kwargs: None)

    import uvicorn

    def fake_run(*args, **kwargs):
        captured.update(kwargs)

    monkeypatch.setattr(uvicorn, "run", fake_run)

    result = CliRunner().invoke(cli.app, ["serve"])

    assert result.exit_code == 0, result.stdout
    assert captured["port"] == 8756


def test_cli_crawl_respects_config_enrich_detail_false(monkeypatch, tmp_path):
    """Spec 10：配置文件设置 crawl.enrich_detail: false 时，CLI 不得用默认值覆盖成 True。"""
    cfg_file = tmp_path / "cfg.yaml"
    cfg_file.write_text(
        "crawl:\n  cities: [北京]\n  max_pages: 1\n  enrich_detail: false\n",
        encoding="utf-8",
    )
    captured: dict[str, object] = {}

    async def fake_run_crawl(job, cfg):
        from app.core.clock import utc_now
        from app.models import CrawlResult

        captured["job"] = job
        captured["cfg"] = cfg
        return CrawlResult(job=job, started_at=utc_now(), finished_at=utc_now())

    monkeypatch.setattr(cli, "setup_logging", lambda *args, **kwargs: None)
    monkeypatch.setattr(cli, "run_crawl", fake_run_crawl)

    result = CliRunner().invoke(
        cli.app,
        ["crawl", "-s", "daeyes", "--config", str(cfg_file)],
    )
    assert result.exit_code == 0, result.stdout
    assert captured["job"].enrich_detail is False
    assert captured["cfg"].crawl.enrich_detail is False

    result_override = CliRunner().invoke(
        cli.app,
        ["crawl", "-s", "daeyes", "--config", str(cfg_file), "--enrich-detail"],
    )
    assert result_override.exit_code == 0, result_override.stdout
    assert captured["job"].enrich_detail is True
    assert captured["cfg"].crawl.enrich_detail is True

