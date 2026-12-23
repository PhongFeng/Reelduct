"""VideoEngine plugin abstraction for Reelduct's 6 production paradigms."""
from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable

from reelduct.core.models import QCReport, RunMode
from reelduct.core.protocol import RunDispatchMessage

EmitFn = Callable[[str, str, str, str, float | None, dict[str, Any] | None], Awaitable[None]]


@dataclass
class EngineResult:
    mode: RunMode = "render"
    video_path: Path | None = None
    poster_path: Path | None = None
    qc_path: Path | None = None
    storyboard_path: Path | None = None
    source_bundle_path: Path | None = None
    qc: QCReport | None = None
    storyboard: dict[str, Any] | None = None
    assistant_summary: str = ""
    codex_thread_id: str | None = None
    agy_conversation_id: str | None = None
    qoder_session_id: str | None = None
    cli_backend: str = "codex"
    model_used: str = ""
    learned_lesson: dict[str, str] | None = None
    extra: dict[str, Any] = field(default_factory=dict)


class VideoEngine(ABC):
    paradigm_code: str

    @abstractmethod
    async def execute(
        self,
        dispatch: RunDispatchMessage,
        emit: EmitFn,
        cancel_event: asyncio.Event,
    ) -> EngineResult:
        """Execute a production run and return local artifact paths or approved script."""
