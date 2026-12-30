"""中央云端服务配置。"""

from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class ServerSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="DAXI_SERVER_",
        env_file=".env",
        extra="ignore",
    )

    host: str = "0.0.0.0"
    port: int = 8800
    # 生产环境指向 PostgreSQL（postgresql+psycopg://user:pass@host:5432/daxi）
    database_url: str = "postgresql+psycopg://postgres@localhost:5432/daxi"
    jwt_secret: str = "daxi-dev-change-this-secret-key-at-least-32-bytes"
    jwt_algorithm: str = "HS256"
    admin_access_token_minutes: int = 120
    admin_refresh_token_days: int = 7
    # 桌面端强联网短令牌：到期或重启必须重新向中央服务端校验
    client_token_minutes: int = 60
    # 授权签发由超级管理员执行，按归属账号限制单次数量与现存未吊销密钥总量。
    license_batch_max: int = 20
    license_owner_quota: int = 100
    # 用于加密中央配置中的打码平台凭据；未显式设置时从 JWT 密钥派生。
    config_encryption_key: str = ""

    bootstrap_admin_user: str = "admin"
    bootstrap_admin_password: str = "Admin@123456"
    bootstrap_admin_name: str = "超级管理员"

    # 版本发布管理：本地包存储目录、公网访问基准地址、GitHub Actions 上传令牌
    releases_dir: str = "data/releases"
    public_base_url: str = ""
    ci_upload_token: str = ""
    max_release_asset_bytes: int = 1024 * 1024 * 1024  # 1 GiB

    cors_origins: str = (
        "http://localhost:5555,http://127.0.0.1:5555,"
        "http://localhost:5173,http://127.0.0.1:5173,"
        "http://localhost:3000,http://127.0.0.1:3000,"
        "tauri://localhost,http://tauri.localhost"
    )

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache(maxsize=1)
def get_settings() -> ServerSettings:
    return ServerSettings()


def clear_settings_cache() -> None:
    get_settings.cache_clear()
