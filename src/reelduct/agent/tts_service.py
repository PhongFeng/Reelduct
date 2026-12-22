"""Local MLX-native Qwen3-TTS HTTP daemon with canonical reference-audio voice anchoring (ICL)."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from reelduct.core.models import QWEN3_VOICES

logger = logging.getLogger("reelduct.tts")

DEFAULT_TTS_MODEL = "mlx-community/Qwen3-TTS-12Hz-1.7B-Base-bf16"
DEFAULT_ANCHOR_SOURCE_MODEL = "mlx-community/Qwen3-TTS-12Hz-1.7B-CustomVoice-8bit"

DEFAULT_SEED = 42
DEFAULT_TEMPERATURE = 0.6
DEFAULT_TOP_P = 0.85
DEFAULT_TOP_K = 30
DEFAULT_ICL_REPETITION_PENALTY = 1.5
DEFAULT_CUSTOM_REPETITION_PENALTY = 1.05
DEFAULT_SAMPLE_RATE = 24000

# Clean, neutral studio-narration anchor scripts (~6.5-9.0s each) per language
DEFAULT_ANCHOR_TEXT_BY_LANG: dict[str, str] = {
    "Chinese": "欢迎来到演播室。今天我们通过清晰的图表与数据，为你拆解核心原理。",
    "English": "Welcome to the studio. Today we will walk through the core architecture with clear visuals and data.",
    "Japanese": "スタジオへようこそ。本日はわかりやすい図解とデータで、核となる仕組みをご紹介します。",
    "Korean": "스튜디오에 오신 것을 환영합니다. 오늘은 명확한 도표와 데이터로 핵심 원리를 설명해 드리겠습니다.",
}


@dataclass(frozen=True)
class VoiceAnchor:
    speaker: str
    language: str
    wav_path: Path
    ref_text: str
    sha256: str
    duration_sec: float = 0.0
    source_model: str = ""


class SynthesizeRequest(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    speaker: str = "Vivian"
    language: str = "Chinese"
    instruct: str = ""
    ref_audio_path: str | None = None
    ref_text: str | None = None
    seed: int | None = None
    temperature: float | None = None
    top_p: float | None = None
    top_k: int | None = None
    repetition_penalty: float | None = None
    output_path: str | None = None
    return_base64: bool = False


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _trim_and_polish_waveform(waveform: Any, sample_rate: int = DEFAULT_SAMPLE_RATE) -> Any:
    """Apply gentle edge silence trim, short de-click fade, and peak protection."""
    import numpy as np

    arr = np.asarray(waveform, dtype=np.float32).reshape(-1)
    if arr.size == 0:
        return arr

    # Gentle edge trim while preserving 40ms lead-in and 80ms natural tail
    abs_arr = np.abs(arr)
    peak = float(np.max(abs_arr))
    if peak > 1e-4:
        thresh = max(peak * 0.008, 0.003)
        active = np.flatnonzero(abs_arr > thresh)
        if active.size > 0:
            lead = int(sample_rate * 0.04)
            tail = int(sample_rate * 0.08)
            start = max(0, int(active[0]) - lead)
            end = min(arr.size, int(active[-1]) + tail)
            if end > start:
                arr = arr[start:end]

    # 8ms cosine fade-in / fade-out to avoid hard clicks between scenes
    fade_n = min(int(sample_rate * 0.008), arr.size // 4)
    if fade_n > 1:
        ramp = np.linspace(0.0, 1.0, fade_n, dtype=np.float32)
        arr = arr.copy()
        arr[:fade_n] *= ramp
        arr[-fade_n:] *= ramp[::-1]

    # Light peak limiter if near clipping
    peak = float(np.max(np.abs(arr)))
    if peak > 0.96:
        arr = arr * (0.94 / peak)

    return arr


def _normalize_anchor_wav_with_ffmpeg(src_wav: Path, dst_wav: Path) -> bool:
    """Normalize an anchor clip to clean 24kHz mono -16 LUFS with minimal tail silence."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return False
    cmd = [
        ffmpeg,
        "-y",
        "-i",
        str(src_wav),
        "-af",
        "highpass=f=70,loudnorm=I=-16:TP=-1.5:LRA=7,apad=pad_dur=0.10",
        "-ar",
        str(DEFAULT_SAMPLE_RATE),
        "-ac",
        "1",
        "-c:a",
        "pcm_s16le",
        str(dst_wav),
    ]
    res = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    return res.returncode == 0 and dst_wav.is_file() and dst_wav.stat().st_size > 1000


def _seed_mlx(seed: int) -> None:
    try:
        import mlx.core as mx

        mx.random.seed(int(seed))
    except Exception:
        pass
    try:
        import numpy as np

        np.random.seed(int(seed) & 0xFFFFFFFF)
    except Exception:
        pass


def discover_voice_anchors(anchors_dir: Path) -> dict[str, VoiceAnchor]:
    """Scan anchors_dir for canonical `<speaker>.wav` + `<speaker>.json` voice anchors."""
    anchors: dict[str, VoiceAnchor] = {}
    if not anchors_dir.is_dir():
        return anchors

    for meta_path in sorted(anchors_dir.glob("*.json")):
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except Exception:
            continue
        speaker = str(meta.get("speaker") or meta_path.stem).strip()
        ref_text = str(meta.get("ref_text") or "").strip()
        wav_name = str(meta.get("wav_file") or f"{meta_path.stem}.wav")
        wav_path = (anchors_dir / wav_name).resolve()
        if not speaker or not ref_text or not wav_path.is_file() or wav_path.stat().st_size < 2000:
            continue
        sha = str(meta.get("sha256") or "") or _file_sha256(wav_path)
        anchors[speaker] = VoiceAnchor(
            speaker=speaker,
            language=str(meta.get("language") or "Chinese"),
            wav_path=wav_path,
            ref_text=ref_text,
            sha256=sha,
            duration_sec=float(meta.get("duration_sec") or 0.0),
            source_model=str(meta.get("source_model") or ""),
        )
    return anchors


def bootstrap_voice_anchors(
    *,
    anchors_dir: Path,
    source_model_id: str = DEFAULT_ANCHOR_SOURCE_MODEL,
    speakers: list[str] | None = None,
    force: bool = False,
    seed: int = DEFAULT_SEED,
) -> list[dict[str, Any]]:
    """Generate and persist studio-grade canonical reference WAV anchors for built-in voices."""
    import numpy as np
    import soundfile as sf
    from mlx_audio.tts.utils import load_model

    anchors_dir = anchors_dir.expanduser().resolve()
    anchors_dir.mkdir(parents=True, exist_ok=True)

    target_presets = [
        v for v in QWEN3_VOICES if (not speakers or v.id in speakers or v.id.lower() in {s.lower() for s in speakers})
    ]
    if not target_presets:
        raise ValueError(f"No matching speakers found in {speakers}")

    existing = discover_voice_anchors(anchors_dir)
    pending = [v for v in target_presets if force or v.id not in existing]
    results: list[dict[str, Any]] = []

    for v in target_presets:
        if not force and v.id in existing:
            a = existing[v.id]
            results.append(
                {
                    "speaker": a.speaker,
                    "status": "existing",
                    "duration_sec": a.duration_sec,
                    "wav_path": str(a.wav_path),
                    "sha256": a.sha256[:16],
                }
            )

    if not pending:
        logger.info("All %d voice anchors already present in %s", len(target_presets), anchors_dir)
        return results

    logger.info("Bootstrapping %d voice anchors using %s -> %s", len(pending), source_model_id, anchors_dir)
    model = load_model(source_model_id)

    for idx, preset in enumerate(pending, start=1):
        ref_text = DEFAULT_ANCHOR_TEXT_BY_LANG.get(preset.language, DEFAULT_ANCHOR_TEXT_BY_LANG["Chinese"])
        logger.info("(%d/%d) Generating canonical anchor for %s (%s)...", idx, len(pending), preset.id, preset.language)

        waveform = None
        sr = DEFAULT_SAMPLE_RATE
        used_seed = seed
        attempt_temps = (0.60, 0.68, 0.75, 0.82)
        for attempt, temp in enumerate(attempt_temps):
            used_seed = seed + attempt * 17
            _seed_mlx(used_seed)
            chunks = list(
                model.generate_custom_voice(
                    text=ref_text,
                    speaker=preset.id,
                    language=preset.language,
                    instruct=None,
                    temperature=temp,
                    top_p=0.85,
                    top_k=30,
                    repetition_penalty=1.08,
                    max_tokens=200,
                )
            )
            if not chunks:
                continue
            sr = int(getattr(chunks[0], "sample_rate", DEFAULT_SAMPLE_RATE) or DEFAULT_SAMPLE_RATE)
            arrays = [np.asarray(ch.audio, dtype=np.float32).reshape(-1) for ch in chunks]
            arrays = [a for a in arrays if a.size > 0]
            if not arrays:
                continue
            cand = _trim_and_polish_waveform(np.concatenate(arrays), sample_rate=sr)
            cand_dur = len(cand) / sr
            if 4.2 <= cand_dur <= 13.0:
                waveform = cand
                break
            logger.warning(
                "Anchor candidate for %s out of range (%.2fs, temp=%.2f, seed=%d); retrying...",
                preset.id,
                cand_dur,
                temp,
                used_seed,
            )
            waveform = cand

        if waveform is None or waveform.size == 0:
            raise RuntimeError(f"Anchor waveform generation failed for {preset.id}")

        final_wav = anchors_dir / f"{preset.id}.wav"
        meta_file = anchors_dir / f"{preset.id}.json"

        with tempfile.TemporaryDirectory() as td:
            raw_wav = Path(td) / "raw.wav"
            norm_wav = Path(td) / "norm.wav"
            sf.write(str(raw_wav), waveform, sr, subtype="PCM_16")
            if _normalize_anchor_wav_with_ffmpeg(raw_wav, norm_wav):
                shutil.copy2(norm_wav, final_wav)
            else:
                shutil.copy2(raw_wav, final_wav)

        info = sf.info(str(final_wav))
        sha = _file_sha256(final_wav)
        meta = {
            "speaker": preset.id,
            "language": preset.language,
            "ref_text": ref_text,
            "wav_file": final_wav.name,
            "sample_rate": int(info.samplerate),
            "duration_sec": round(float(info.duration), 4),
            "sha256": sha,
            "source_model": source_model_id,
            "seed": used_seed,
        }
        meta_file.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        logger.info("Anchor ready: %s -> %.2fs (%s)", preset.id, info.duration, sha[:12])
        results.append(
            {
                "speaker": preset.id,
                "status": "generated",
                "duration_sec": round(float(info.duration), 3),
                "wav_path": str(final_wav),
                "sha256": sha[:16],
            }
        )

    return results


class Qwen3MLXEngine:
    """Lazy/preloaded MLX Qwen3-TTS engine supporting Base-bf16 ICL voice anchoring & CustomVoice."""

    def __init__(
        self,
        model_id: str,
        cache_dir: Path,
        anchors_dir: Path | None = None,
    ) -> None:
        self.model_id = model_id
        self.cache_dir = cache_dir.expanduser().resolve()
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.anchors_dir = (anchors_dir.expanduser().resolve() if anchors_dir else (self.cache_dir / "anchors"))
        self.anchors_dir.mkdir(parents=True, exist_ok=True)
        self._model: Any = None
        self._lock = asyncio.Lock()
        self._load_error: str | None = None
        self._loaded_at: float | None = None
        # Cache loaded 24kHz mono mx.array anchors so mlx_audio's internal _icl_cache hits on scenes 2..N
        self._anchor_array_cache: dict[tuple[str, int, int], Any] = {}

    @property
    def loaded(self) -> bool:
        return self._model is not None

    @property
    def model_type(self) -> str:
        if self._model is not None:
            return str(getattr(getattr(self._model, "config", None), "tts_model_type", "base") or "base")
        low = self.model_id.lower()
        if "customvoice" in low:
            return "custom_voice"
        if "voicedesign" in low:
            return "voice_design"
        return "base"

    def list_anchors(self) -> dict[str, VoiceAnchor]:
        return discover_voice_anchors(self.anchors_dir)

    def _ensure_loaded_sync(self) -> Any:
        if self._model is not None:
            return self._model
        logger.info("Loading local MLX Qwen3-TTS model: %s", self.model_id)
        try:
            from mlx_audio.tts.utils import load_model

            self._model = load_model(self.model_id)
            self._loaded_at = time.time()
            self._load_error = None
            logger.info(
                "MLX Qwen3-TTS loaded successfully: %s (type=%s, anchors=%d)",
                self.model_id,
                self.model_type,
                len(self.list_anchors()),
            )
            return self._model
        except Exception as exc:
            self._load_error = f"{type(exc).__name__}: {exc}"
            logger.exception("Failed loading MLX Qwen3-TTS model %s", self.model_id)
            raise

    def _resolve_anchor(self, req: SynthesizeRequest) -> VoiceAnchor:
        if req.ref_audio_path and req.ref_text:
            p = Path(req.ref_audio_path).expanduser().resolve()
            if not p.is_file():
                raise FileNotFoundError(f"Custom ref_audio_path not found: {p}")
            return VoiceAnchor(
                speaker=req.speaker,
                language=req.language,
                wav_path=p,
                ref_text=req.ref_text.strip(),
                sha256=_file_sha256(p),
            )

        anchors = self.list_anchors()
        if req.speaker in anchors:
            return anchors[req.speaker]
        for k, v in anchors.items():
            if k.lower() == req.speaker.lower():
                return v
        if "Vivian" in anchors:
            logger.warning("No anchor for speaker '%s'; falling back to 'Vivian' anchor", req.speaker)
            return anchors["Vivian"]
        if anchors:
            first = next(iter(anchors.values()))
            logger.warning("No anchor for speaker '%s'; falling back to '%s'", req.speaker, first.speaker)
            return first
        raise RuntimeError(
            f"No voice anchors found in {self.anchors_dir} for Base ICL model '{self.model_id}'. "
            "Run `reelduct tts-anchors` to generate canonical voice anchors."
        )

    def _load_anchor_audio(self, wav_path: Path, sample_rate: int) -> Any:
        st = wav_path.stat()
        ck = (str(wav_path), st.st_mtime_ns, sample_rate)
        if ck in self._anchor_array_cache:
            return self._anchor_array_cache[ck]

        try:
            from mlx_audio.tts.models.qwen3_tts.qwen3_tts import load_audio

            arr = load_audio(str(wav_path), sample_rate=sample_rate)
        except Exception:
            import mlx.core as mx
            import numpy as np
            import soundfile as sf

            data, _ = sf.read(str(wav_path), dtype="float32", always_2d=False)
            if getattr(data, "ndim", 1) > 1:
                data = np.mean(data, axis=1)
            arr = mx.array(np.asarray(data, dtype=np.float32), dtype=mx.float32)

        self._anchor_array_cache[ck] = arr
        return arr

    def _resolve_sampling(self, req: SynthesizeRequest, is_icl: bool) -> dict[str, Any]:
        seed = DEFAULT_SEED if req.seed is None else int(req.seed)
        temperature = DEFAULT_TEMPERATURE if req.temperature is None else float(req.temperature)
        top_p = DEFAULT_TOP_P if req.top_p is None else float(req.top_p)
        top_k = DEFAULT_TOP_K if req.top_k is None else int(req.top_k)
        default_rp = DEFAULT_ICL_REPETITION_PENALTY if is_icl else DEFAULT_CUSTOM_REPETITION_PENALTY
        rep_penalty = default_rp if req.repetition_penalty is None else float(req.repetition_penalty)
        return {
            "seed": seed,
            "temperature": temperature,
            "top_p": top_p,
            "top_k": top_k,
            "repetition_penalty": rep_penalty,
        }

    def _cache_key(
        self,
        *,
        mode: str,
        anchor_hash: str,
        req: SynthesizeRequest,
        sampling: dict[str, Any],
    ) -> str:
        instruct_part = "" if mode == "base_icl" else req.instruct.strip()
        payload = (
            f"v2|{self.model_id}|{mode}|{anchor_hash}|{req.speaker}|{req.language}|{instruct_part}|"
            f"s={sampling['seed']}|t={sampling['temperature']:.3f}|p={sampling['top_p']:.3f}|"
            f"k={sampling['top_k']}|rp={sampling['repetition_penalty']:.3f}|{req.text.strip()}"
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:32]

    def _synthesize_sync(self, req: SynthesizeRequest) -> dict[str, Any]:
        import numpy as np
        import soundfile as sf

        model = self._ensure_loaded_sync()
        mtype = self.model_type
        is_icl = mtype == "base" or bool(req.ref_audio_path and req.ref_text and mtype == "base")
        mode = "base_icl" if is_icl else mtype

        anchor: VoiceAnchor | None = self._resolve_anchor(req) if is_icl else None
        anchor_hash = anchor.sha256[:16] if anchor else "none"
        sampling = self._resolve_sampling(req, is_icl=is_icl)

        key = self._cache_key(mode=mode, anchor_hash=anchor_hash, req=req, sampling=sampling)
        cache_wav = self.cache_dir / f"{key}.wav"
        cached = cache_wav.is_file() and cache_wav.stat().st_size > 1000

        if not cached:
            t0 = time.monotonic()
            target_sr = int(getattr(model, "sample_rate", DEFAULT_SAMPLE_RATE) or DEFAULT_SAMPLE_RATE)
            text_clean = req.text.strip()
            safe_max_tokens = max(200, min(2048, int(len(text_clean) * 8) + 160))

            def _run_once(run_seed: int, run_temp: float) -> tuple[Any, int]:
                _seed_mlx(run_seed)
                if is_icl:
                    assert anchor is not None
                    ref_audio_arr = self._load_anchor_audio(anchor.wav_path, target_sr)
                    # Qwen3-TTS Base ICL forbids passing `voice` or `instruct`.
                    ch_list = list(
                        model.generate(
                            text=text_clean,
                            lang_code=req.language or "auto",
                            ref_audio=ref_audio_arr,
                            ref_text=anchor.ref_text,
                            temperature=run_temp,
                            top_p=sampling["top_p"],
                            top_k=sampling["top_k"],
                            repetition_penalty=sampling["repetition_penalty"],
                            max_tokens=safe_max_tokens,
                        )
                    )
                elif hasattr(model, "generate_custom_voice"):
                    gen_kwargs: dict[str, Any] = {
                        "text": text_clean,
                        "speaker": req.speaker,
                        "language": req.language,
                        "temperature": run_temp,
                        "top_p": sampling["top_p"],
                        "top_k": sampling["top_k"],
                        "repetition_penalty": sampling["repetition_penalty"],
                        "max_tokens": safe_max_tokens,
                    }
                    if req.instruct.strip():
                        gen_kwargs["instruct"] = req.instruct.strip()
                    ch_list = list(model.generate_custom_voice(**gen_kwargs))
                else:
                    ch_list = list(
                        model.generate(
                            text=text_clean,
                            voice=req.speaker,
                            lang_code=req.language,
                            temperature=run_temp,
                            top_p=sampling["top_p"],
                            top_k=sampling["top_k"],
                            repetition_penalty=sampling["repetition_penalty"],
                            max_tokens=safe_max_tokens,
                        )
                    )
                if not ch_list:
                    raise RuntimeError("Qwen3-TTS returned no audio chunks")
                sr_out = int(getattr(ch_list[0], "sample_rate", target_sr) or target_sr)
                arrs = [np.asarray(ch.audio, dtype=np.float32).reshape(-1) for ch in ch_list]
                arrs = [a for a in arrs if a.size > 0]
                if not arrs:
                    raise RuntimeError("Qwen3-TTS audio waveform is empty")
                return _trim_and_polish_waveform(np.concatenate(arrs), sample_rate=sr_out), sr_out

            waveform, sample_rate = _run_once(sampling["seed"], sampling["temperature"])
            dur_s = len(waveform) / sample_rate
            if len(text_clean) >= 12 and dur_s < 0.7:
                logger.warning(
                    "Suspiciously short TTS clip (%.2fs for %d chars); retrying with nudged seed/temp",
                    dur_s,
                    len(text_clean),
                )
                waveform, sample_rate = _run_once(sampling["seed"] + 13, min(0.78, sampling["temperature"] + 0.14))

            tmp_wav = cache_wav.with_suffix(".tmp.wav")
            sf.write(str(tmp_wav), waveform, sample_rate, subtype="PCM_16")
            tmp_wav.replace(cache_wav)
            elapsed = time.monotonic() - t0
            logger.info(
                "Synthesized TTS key=%s mode=%s speaker=%s anchor=%s seed=%d temp=%.2f chars=%d dur=%.2fs elapsed=%.2fs",
                key[:10],
                mode,
                req.speaker,
                anchor_hash[:8],
                sampling["seed"],
                sampling["temperature"],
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
            "mode": mode,
            "model": self.model_id,
            "speaker": req.speaker,
            "anchor_speaker": anchor.speaker if anchor else req.speaker,
            "anchor_sha256": anchor_hash,
            "seed": sampling["seed"],
            "temperature": sampling["temperature"],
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
    model_id: str = DEFAULT_TTS_MODEL,
    cache_dir: str = "~/Reelduct/cache/tts",
    anchors_dir: str | None = None,
    preload: bool = False,
) -> FastAPI:
    engine = Qwen3MLXEngine(
        model_id=model_id,
        cache_dir=Path(cache_dir),
        anchors_dir=Path(anchors_dir) if anchors_dir else None,
    )
    app = FastAPI(title="Reelduct Local Qwen3-TTS (MLX)", version="0.2.0")
    app.state.engine = engine

    @app.on_event("startup")
    async def _startup() -> None:
        if preload:
            asyncio.create_task(engine.preload())

    @app.get("/health")
    async def health() -> dict[str, Any]:
        anchors = engine.list_anchors()
        return {
            "ok": engine._load_error is None,
            "model": engine.model_id,
            "mode": "base_icl" if engine.model_type == "base" else engine.model_type,
            "loaded": engine.loaded,
            "load_error": engine._load_error,
            "voices": [v.id for v in QWEN3_VOICES],
            "anchors": sorted(anchors.keys()),
            "anchors_dir": str(engine.anchors_dir),
            "defaults": {
                "seed": DEFAULT_SEED,
                "temperature": DEFAULT_TEMPERATURE,
                "top_p": DEFAULT_TOP_P,
                "top_k": DEFAULT_TOP_K,
            },
        }

    @app.get("/v1/voices")
    async def list_voices() -> dict[str, Any]:
        anchors = engine.list_anchors()
        items = []
        for v in QWEN3_VOICES:
            d = v.model_dump()
            a = anchors.get(v.id)
            d["anchored"] = a is not None
            d["anchor_duration_sec"] = a.duration_sec if a else 0.0
            items.append(d)
        return {"voices": items, "mode": "base_icl" if engine.model_type == "base" else engine.model_type}

    @app.get("/v1/anchors")
    async def list_anchors() -> dict[str, Any]:
        anchors = engine.list_anchors()
        return {
            "anchors_dir": str(engine.anchors_dir),
            "anchors": [
                {
                    "speaker": a.speaker,
                    "language": a.language,
                    "duration_sec": a.duration_sec,
                    "ref_text": a.ref_text,
                    "sha256": a.sha256[:16],
                    "source_model": a.source_model,
                }
                for a in anchors.values()
            ],
        }

    @app.post("/v1/synthesize")
    async def synthesize(req: SynthesizeRequest) -> dict[str, Any]:
        try:
            return await engine.synthesize(req)
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"TTS synthesis failed: {exc}") from exc

    return app
