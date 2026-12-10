from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from tailnet_app_kit.declaration import load_declaration
from tailnet_app_kit.live import CachedReader, attach_live
from tailnet_app_kit.member import attach_member, run_member


def read_state() -> dict[str, object]:
    return {"items": []}


def create_app(root: Path, read: Callable[[], object] = read_state) -> FastAPI:
    declaration = load_declaration(root / "webapp.toml")
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    attach_member(app, declaration)
    attach_live(
        app, CachedReader(read, interval_seconds=declaration.poll_interval_seconds)
    )
    app.mount("/", StaticFiles(directory=root / "dist", html=True), name="frontend")
    return app


def main() -> None:
    run_member(create_app(Path.cwd()))
