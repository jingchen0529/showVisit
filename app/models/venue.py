"""场馆值对象 —— 随 Show 序列化进 shows.payload，并投影到 shows.city / shows.venue_name。"""

from __future__ import annotations

from pydantic import BaseModel


class Venue(BaseModel):
    name: str = ""
    city: str = ""
    address: str = ""
    # 经纬度可选
    lat: float | None = None
    lng: float | None = None
