"""Tests for fail-closed operator authentication, rate limiting, and public showcase boundaries."""
from pathlib import Path

from fastapi.testclient import TestClient

from reelduct.server.app import create_app
from reelduct.server.auth import generate_token, hash_password, verify_password
from reelduct.server.config import ServerConfig


def _build_public_app(tmp_path: Path, password: str = "S3cret-Reelduct!"):
    cfg = ServerConfig.from_env(
        {
            "data_dir": str(tmp_path / "data"),
            "web_dist_dir": str(tmp_path / "web_empty"),
            "public_host": "reelduct.agentrib.com",
            "operator_user": "admin",
            "operator_pass_hash": hash_password(password),
            "session_secret": generate_token(24),
            "node_token": "test-node-secret",
        }
    )
    return create_app(cfg), cfg


def test_password_hash_and_verify():
    h = hash_password("my-strong-pass")
    assert h.startswith("scrypt$")
    assert verify_password("my-strong-pass", h) is True
    assert verify_password("wrong-pass", h) is False
    assert verify_password("my-strong-pass", "plain$bad") is False


def test_fail_closed_public_vs_studio_boundaries(tmp_path: Path):
    app, _ = _build_public_app(tmp_path)
    with TestClient(app, base_url="https://reelduct.agentrib.com") as client:
        # Unauthenticated public routes work
        assert client.get("/api/health").status_code == 200
        pub = client.get("/api/public/showcase")
        assert pub.status_code == 200
        assert len(pub.json()["paradigms"]) == 5
        assert pub.json()["items"] == []

        me = client.get("/api/auth/me").json()
        assert me["authenticated"] is False
        assert me["auth_required"] is True

        # Protected studio routes fail closed with 401 and no WWW-Authenticate Basic header
        res = client.get("/api/studio/projects")
        assert res.status_code == 401
        assert "www-authenticate" not in {k.lower() for k in res.headers.keys()}

        # Wrong password rejected
        bad = client.post("/api/auth/login", json={"username": "admin", "password": "wrong"})
        assert bad.status_code == 401

        # Correct password sets HttpOnly cookie and unlocks studio
        ok = client.post("/api/auth/login", json={"username": "admin", "password": "S3cret-Reelduct!"})
        assert ok.status_code == 200
        assert client.get("/api/auth/me").json()["authenticated"] is True
        boot = client.get("/api/studio/bootstrap")
        assert boot.status_code == 200
        assert len(boot.json()["evolution_rules"]) >= 3

        # Logout clears cookie
        client.post("/api/auth/logout")
        assert client.get("/api/studio/projects").status_code == 401


def test_public_media_blocks_unpublished_projects(tmp_path: Path):
    app, _ = _build_public_app(tmp_path)
    db = app.state.db
    storage = app.state.storage
    proj = db.create_project("Private Video")
    run = db.create_run(proj["id"], "Secret prompt", {"aspect_ratio": "16:9"})
    rdir = storage.run_dir(proj["id"], run["id"])
    (rdir / "final.mp4").write_bytes(b"fake-mp4-data")
    (rdir / "source_bundle.json").write_text("{}", encoding="utf-8")
    art = db.create_artifact(proj["id"], run["id"], f"{proj['id']}/{run['id']}/final.mp4", duration_sec=10.0, width=1920, height=1080)
    db.update_project(proj["id"], latest_artifact_id=art["id"], status="ready")

    with TestClient(app, base_url="https://reelduct.agentrib.com") as client:
        # Unpublished project returns 404 on public media & omitted from showcase
        assert client.get(f"/api/public/media/{proj['id']}/{run['id']}/final.mp4").status_code == 404
        assert client.get("/api/public/showcase").json()["items"] == []

        # Publish project -> final.mp4 becomes accessible, but source_bundle.json remains blocked on public endpoint
        db.update_project(proj["id"], published=True)
        assert client.get(f"/api/public/media/{proj['id']}/{run['id']}/final.mp4").status_code == 200
        assert client.get(f"/api/public/media/{proj['id']}/{run['id']}/source_bundle.json").status_code == 404
        showcase = client.get("/api/public/showcase").json()["items"]
        assert len(showcase) == 1
        assert showcase[0]["id"] == proj["id"]
        assert showcase[0]["play_url"] == showcase[0]["video_url"]
        assert showcase[0]["has_web_stream"] is False

        # Verify inline playback vs attachment download headers and immutable caching
        r_play = client.get(f"/api/public/media/{proj['id']}/{run['id']}/final.mp4")
        assert r_play.headers["content-disposition"].startswith("inline;")
        assert "immutable" in r_play.headers["cache-control"]
        r_dl = client.get(f"/api/public/media/{proj['id']}/{run['id']}/final.mp4?download=1")
        assert r_dl.headers["content-disposition"].startswith("attachment;")

        # When web.mp4 and poster_web.jpg exist, showcase prefers them for streaming
        (rdir / "web.mp4").write_bytes(b"compact-mp4")
        (rdir / "poster_web.jpg").write_bytes(b"compact-jpg")
        showcase2 = client.get("/api/public/showcase").json()["items"]
        assert showcase2[0]["has_web_stream"] is True
        assert showcase2[0]["play_url"].endswith("/web.mp4")
        assert showcase2[0]["poster_url"].endswith("/poster_web.jpg")
        assert client.get(showcase2[0]["play_url"]).status_code == 200


def test_accel_redirect_and_lean_project_detail(tmp_path: Path):
    from reelduct.server.media import compute_web_target_size

    assert compute_web_target_size(3840, 2160) == (1280, 720)
    assert compute_web_target_size(1920, 1080) == (1280, 720)
    assert compute_web_target_size(1080, 1920) == (720, 1280)
    assert compute_web_target_size(1080, 1440) == (720, 960)
    assert compute_web_target_size(1280, 720) == (1280, 720)

    cfg = ServerConfig.from_env(
        {
            "data_dir": str(tmp_path / "data"),
            "web_dist_dir": str(tmp_path / "web_empty"),
            "public_host": "",
            "operator_pass_hash": "",
            "node_token": "test-token",
            "accel_redirect_prefix": "/_internal_artifacts",
        }
    )
    app = create_app(cfg)
    db = app.state.db
    storage = app.state.storage
    proj = db.create_project("Accel Test")
    run = db.create_run(proj["id"], "Prompt", {"aspect_ratio": "16:9"})
    for i in range(15):
        db.append_run_event(run["id"], stage="codex", kind="log", title=f"ev-{i}")
    rdir = storage.run_dir(proj["id"], run["id"])
    (rdir / "final.mp4").write_bytes(b"mp4")
    (rdir / "web.mp4").write_bytes(b"web")
    (rdir / "source_bundle.json").write_text('{"a.ts":"x"}', encoding="utf-8")
    art = db.create_artifact(
        proj["id"],
        run["id"],
        f"{proj['id']}/{run['id']}/final.mp4",
        source_relpath=f"{proj['id']}/{run['id']}/source_bundle.json",
    )
    db.update_project(proj["id"], latest_artifact_id=art["id"], published=True)

    with TestClient(app) as client:
        # X-Accel-Redirect emitted for zero-copy Nginx streaming
        r = client.get(f"/api/studio/media/{proj['id']}/{run['id']}/web.mp4")
        assert r.status_code == 200
        assert r.headers["x-accel-redirect"] == f"/_internal_artifacts/{proj['id']}/{run['id']}/web.mp4"
        assert "immutable" in r.headers["cache-control"]

        # Lean project detail skips source_bundle and caps recent events
        lean = client.get(f"/api/studio/projects/{proj['id']}?include_sources=false&events_limit=10").json()
        assert lean["latest_sources"] is None
        assert lean["total_events_count"] == 15
        assert len(lean["latest_events"]) == 10
        assert lean["latest_events"][0]["title"] == "ev-5"
        assert lean["artifacts"][0]["has_web_stream"] is True
        assert lean["artifacts"][0]["play_url"].endswith("/web.mp4")
