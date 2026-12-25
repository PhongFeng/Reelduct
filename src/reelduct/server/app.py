"""FastAPI application factory for Reelduct Cloud Control Plane."""
from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from reelduct import __version__
from reelduct.server.auth import AuthService, LoginRateLimiter
from reelduct.server.config import ServerConfig
from reelduct.server.db import Database
from reelduct.server.hub import NodeHub
from reelduct.server.routes import assets as assets_routes
from reelduct.server.routes import auth as auth_routes
from reelduct.server.routes import node as node_routes
from reelduct.server.routes import public as public_routes
from reelduct.server.routes import studio as studio_routes
from reelduct.server.storage import ArtifactStorage


def create_app(config: ServerConfig | None = None) -> FastAPI:
    cfg = config or ServerConfig.from_env()
    db = Database(cfg.db_path)
    storage = ArtifactStorage(cfg.artifacts_dir)
    auth = AuthService(config=cfg, rate_limiter=LoginRateLimiter())
    hub = NodeHub(db=db)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        # Reset stale node online flags from prior process instances on startup.
        db.mark_all_nodes_offline()
        yield
        await hub.shutdown()
        db.mark_all_nodes_offline()
        db.close()

    app = FastAPI(
        title="Reelduct Control Plane",
        version=__version__,
        docs_url=None if cfg.public_host else "/docs",
        redoc_url=None,
        lifespan=lifespan,
    )
    app.state.config = cfg
    app.state.db = db
    app.state.storage = storage
    app.state.auth = auth
    app.state.hub = hub

    app.include_router(public_routes.router)
    app.include_router(auth_routes.router)
    app.include_router(studio_routes.router)
    app.include_router(assets_routes.router)
    app.include_router(node_routes.router)

    web_dist: Path = cfg.web_dist_dir
    assets_dir = web_dist / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/", include_in_schema=False)
    @app.get("/{full_path:path}", include_in_schema=False)
    async def serve_spa(full_path: str = ""):
        if full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="API endpoint not found")
        if web_dist.is_dir():
            candidate = (web_dist / full_path).resolve()
            if full_path and web_dist in candidate.parents and candidate.is_file():
                cc = "public, max-age=31536000, immutable" if full_path.startswith("assets/") else "public, max-age=3600"
                return FileResponse(candidate, headers={"Cache-Control": cc})
            index_file = web_dist / "index.html"
            if index_file.is_file():
                return FileResponse(index_file, headers={"Cache-Control": "no-cache"})
        return HTMLResponse(
            "<h1>Reelduct Control Plane</h1><p>Frontend bundle not built yet. Run <code>pnpm --dir web build</code>.</p>",
            status_code=200,
        )

    return app
