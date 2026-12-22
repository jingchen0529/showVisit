from __future__ import annotations

import base64
import importlib.util
from pathlib import Path
import pytest


def _load_module():
    path = Path(__file__).resolve().parents[1] / "scripts" / "sign_updater_artifact.py"
    spec = importlib.util.spec_from_file_location("sign_updater_artifact", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_normalize_secret_key_accepts_raw_and_base64():
    mod = _load_module()
    raw = "untrusted comment: minisign encrypted secret key\nRWQtestkeydata==\n"
    b64 = base64.b64encode(raw.encode("utf-8")).decode("ascii")

    assert mod.normalize_secret_key(raw) == raw
    assert mod.normalize_secret_key(b64) == raw


def test_normalize_secret_key_rejects_empty_or_invalid():
    mod = _load_module()
    with pytest.raises(ValueError):
        mod.normalize_secret_key("   ")
    with pytest.raises(ValueError):
        mod.normalize_secret_key("not-valid-base64!!!")


def test_encode_signature_single_line_is_single_line_base64():
    mod = _load_module()
    raw_sig = (
        "untrusted comment: signature from minisign secret key\n"
        "RUQf6LRCGA9i559r3g7V1qNyJDApGip8MfqcadIgT9CuhV3EMhHoN1mGTkUidF/z7SrlQgXdy8ofjb7bNJJylDOocrCo8KLzZwo=\n"
        "trusted comment: timestamp:1633700835\tfile:test\tprehashed\n"
        "wLMDjy9FLAuxZ3q4NlEvkgtyhrr0gtTu6KC4KBJdITbbOeAi1zBIYo0v4iTgt8jJpIidRJnp94ABQkJAgAooBQ==\n"
    )
    encoded = mod.encode_signature_single_line(raw_sig)
    assert "\n" not in encoded
    assert base64.b64decode(encoded).decode("utf-8") == raw_sig
