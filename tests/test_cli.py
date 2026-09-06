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

