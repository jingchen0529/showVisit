"""测试默认显式使用本地模式，强制授权行为由专门验收用例覆盖。"""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _use_local_mode_for_legacy_tests(monkeypatch: pytest.MonkeyPatch):
    """保持不涉及授权的历史单测可运行，授权验收用例会自行清除该覆盖。"""

    monkeypatch.setenv("DAXI_REQUIRE_LICENSE", "false")
    monkeypatch.delenv("DAXI_SERVER_URL", raising=False)
