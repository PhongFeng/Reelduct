"""Server configuration with fail-closed security defaults."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class ServerConfig:
    host: str
    port: int
    data_dir: Path
    web_dist_dir: Path
    public_host: str
    operator_user: str
    operator_pass_hash: str
    session_secret: str
    session_ttl_sec: int
    node_token: str
    accel_redirect_prefix: str = ""

    @property
    def db_path(self) -> Path:
        return self.data_dir / "reelduct.db"

    @property
    def artifacts_dir(self) -> Path:
        return self.data_dir / "artifacts"

    @property
    def auth_required(self) -> bool:
        """Fail-closed: require operator login whenever deployed publicly or password hash is set."""
        return bool(self.public_host or self.operator_pass_hash)

    @property
    def secure_cookie(self) -> bool:
        return bool(self.public_host)

    @classmethod
    def from_env(cls, overrides: dict[str, object] | None = None) -> "ServerConfig":
        ov = overrides or {}
        data_dir = Path(str(ov.get("data_dir") or os.environ.get("REELDUCT_DATA_DIR") or "./.reelduct-local/server")).expanduser().resolve()
        web_dist = Path(str(ov.get("web_dist_dir") or os.environ.get("REELDUCT_WEB_DIST") or "./web/dist")).expanduser().resolve()
        return cls(
            host=str(ov.get("host") or os.environ.get("REELDUCT_HOST") or "127.0.0.1"),
            port=int(ov.get("port") or os.environ.get("REELDUCT_PORT") or 8787),
            data_dir=data_dir,
            web_dist_dir=web_dist,
            public_host=str(ov.get("public_host") if "public_host" in ov else os.environ.get("REELDUCT_PUBLIC_HOST", "")).strip(),
            operator_user=str(ov.get("operator_user") if "operator_user" in ov else os.environ.get("REELDUCT_OPERATOR_USER", "admin")).strip() or "admin",
            operator_pass_hash=str(ov.get("operator_pass_hash") if "operator_pass_hash" in ov else os.environ.get("REELDUCT_OPERATOR_PASS_HASH", "")).strip(),
            session_secret=str(ov.get("session_secret") if "session_secret" in ov else os.environ.get("REELDUCT_SESSION_SECRET", "")).strip(),
            session_ttl_sec=int(ov.get("session_ttl_sec") or os.environ.get("REELDUCT_SESSION_TTL") or 604800),
            node_token=str(ov.get("node_token") if "node_token" in ov else os.environ.get("REELDUCT_NODE_TOKEN", "")).strip(),
            accel_redirect_prefix=str(
                ov.get("accel_redirect_prefix")
                if "accel_redirect_prefix" in ov
                else os.environ.get("REELDUCT_ACCEL_REDIRECT_PREFIX", "")
            ).strip(),
        )
