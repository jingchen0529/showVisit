"""vue-vben-admin v5 标准响应结构封装。"""

from __future__ import annotations

from typing import Any

from fastapi.responses import JSONResponse


def vben_ok(data: Any = None, message: str = "ok") -> dict[str, Any]:
    return {"code": 0, "data": data, "error": None, "message": message}


def vben_error(
    message: str,
    *,
    code: int = -1,
    status_code: int = 400,
    error: Any = None,
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={
            "code": code,
            "data": None,
            "error": error or message,
            "message": message,
        },
    )
