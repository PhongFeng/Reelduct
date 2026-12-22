"""Local MLX-native Qwen3-TTS HTTP daemon for Apple Silicon compute nodes."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import logging
import shutil
import time
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from reelduct.core.models import QWEN3_VOICES

logger = logging.getLogger("reelduct.tts")


class SynthesizeRequest(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    speaker: str = "Vivian"
    language: str = "Chinese"
    instruct: str = ""
    output_path: str | None = None
    return_base64: bool = False


class Qwen3MLXEngine:
    """Lazy/preloaded MLX Qwen3-TTS synthesis engine with content-addressed WAV cache."""

    def __init__(self, model_id: str, cache_dir: Path) -> None:
        self.model_id = model_id
        self.cache_dir = cache_dir.expanduser().resolve()
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._model: Any = None
        self._lock = asyncio.Lock()
        self._load_error: str | None = None
        self._loaded_at: float | None = None

    @property
    def loaded(self) -> bool:
        return self._model is not None

    def _ensure_loaded_sync(self) -> Any:
        if self._model is not None:
            return self._model
        logger.info("Loading local MLX Qwen3-TTS model: %s", self.model_id)
        try:
            from mlx_audio.tts.utils import load_model

            self._model = load_model(self.model_id)
            self._loaded_at = time.time()
            self._load_error = None
            logger.info("MLX Qwen3-TTS loaded successfully: %s", self.model_id)
            return self._model
        except Exception as exc:
            self._load_error = f"{type(exc).__name__}: {exc}"
            logger.exception("Failed loading MLX Qwen3-TTS model %s", self.model_id)
            raise

    def _cache_key(self, text: str, speaker: str, language: str, instruct: str) -> str:
        payload = f"{self.model_id}|{speaker}|{language}|{instruct.strip()}|{text.strip()}"
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:32]

    def _synthesize_sync(self, req: SynthesizeRequest) -> dict[str, Any]:
        import numpy as np
        import soundfile as sf

        key = self._cache_key(req.text, req.speaker, req.language, req.instruct)
        cache_wav = self.cache_dir / f"{key}.wav"
        cached = cache_wav.is_file() and cache_wav.stat().st_size > 1000

        if not cached:
            model = self._ensure_loaded_sync()
            t0 = time.monotonic()
            gen_kwargs: dict[str, Any] = {
                "text": req.text.strip(),
                "speaker": req.speaker,
                "language": req.language,
            }
            if req.instruct.strip():
                gen_kwargs["instruct"] = req.instruct.strip()

            if hasattr(model, "generate_custom_voice"):
                chunks = list(model.generate_custom_voice(**gen_kwargs))
            else:
                chunks = list(
                    model.generate(
                        text=req.text.strip(),
                        voice=req.speaker,
                        lang_code=req.language,
                    )
                )

            if not chunks:
                raise RuntimeError("Qwen3-TTS returned no audio chunks")

            sample_rate = int(getattr(chunks[0], "sample_rate", 24000) or 24000)
            arrays = []
            for ch in chunks:
                arr = np.asarray(ch.audio, dtype=np.float32).reshape(-1)
                if arr.size > 0:
                    arrays.append(arr)
            if not arrays:
                raise RuntimeError("Qwen3-TTS audio waveform is empty")
            waveform = np.concatenate(arrays)
            # Peak normalize lightly if clipping (> 0.98)
            peak = float(np.max(np.abs(waveform)))
            if peak > 0.98:
                waveform = waveform * (0.95 / peak)

            tmp_wav = cache_wav.with_suffix(".tmp.wav")
            sf.write(str(tmp_wav), waveform, sample_rate, subtype="PCM_16")
            tmp_wav.replace(cache_wav)
            elapsed = time.monotonic() - t0
            logger.info(
                "Synthesized TTS key=%s speaker=%s chars=%d dur=%.2fs elapsed=%.2fs",
                key[:10],
                req.speaker,
                len(req.text),
                len(waveform) / sample_rate,
                elapsed,
            )

        info = sf.info(str(cache_wav))
        duration_sec = float(info.duration)
        sample_rate = int(info.samplerate)

        final_path = cache_wav
        if req.output_path:
            dest = Path(req.output_path).expanduser().resolve()
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(cache_wav, dest)
            final_path = dest

        result: dict[str, Any] = {
            "ok": True,
            "cached": cached,
            "model": self.model_id,
            "speaker": req.speaker,
            "language": req.language,
            "sample_rate": sample_rate,
            "duration_sec": round(duration_sec, 4),
            "wav_path": str(final_path),
            "file_size_bytes": final_path.stat().st_size,
        }
        if req.return_base64:
            result["wav_base64"] = base64.b64encode(final_path.read_bytes()).decode("ascii")
        return result

    async def synthesize(self, req: SynthesizeRequest) -> dict[str, Any]:
        async with self._lock:
            return await asyncio.to_thread(self._synthesize_sync, req)

    async def preload(self) -> None:
        async with self._lock:
            await asyncio.to_thread(self._ensure_loaded_sync)


def create_tts_app(
    model_id: str = "mlx-community/Qwen3-TTS-12Hz-1.7B-CustomVoice-8bit",
    cache_dir: str = "~/Reelduct/cache/tts",
    preload: bool = False,
) -> FastAPI:
    engine = Qwen3MLXEngine(model_id=model_id, cache_dir=Path(cache_dir))
    app = FastAPI(title="Reelduct Local Qwen3-TTS (MLX)", version="0.1.0")
    app.state.engine = engine

    @app.on_event("startup")
    async def _startup() -> None:
        if preload:
            asyncio.create_task(engine.preload())

    @app.get("/health")
    async def health() -> dict[str, Any]:
        return {
            "ok": engine._load_error is None,
            "model": engine.model_id,
            "loaded": engine.loaded,
            "load_error": engine._load_error,
            "voices": [v.id for v in QWEN3_VOICES],
        }

    @app.get("/v1/voices")
    async def list_voices() -> dict[str, Any]:
        return {"voices": [v.model_dump() for v in QWEN3_VOICES]}

    @app.post("/v1/synthesize")
    async def synthesize(req: SynthesizeRequest) -> dict[str, Any]:
        try:
            return await engine.synthesize(req)
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"TTS synthesis failed: {exc}") from exc

    return app
