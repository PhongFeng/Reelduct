"""Offline tests for Base-bf16 ICL voice anchoring TTS service and light/dark theme prompts."""
from __future__ import annotations

import json
import types
from pathlib import Path

import numpy as np
import soundfile as sf
from fastapi.testclient import TestClient

from reelduct.agent.engines.programmatic.prompts import build_render_prompt, build_script_prompt
from reelduct.agent.tts_service import (
    DEFAULT_ICL_REPETITION_PENALTY,
    DEFAULT_TEMPERATURE,
    DEFAULT_TOP_K,
    DEFAULT_TOP_P,
    Qwen3MLXEngine,
    SynthesizeRequest,
    create_tts_app,
)
from reelduct.core.models import GenerationOptions
from reelduct.core.protocol import RunDispatchMessage


class _DummyChunk:
    def __init__(self, audio: np.ndarray, sample_rate: int = 24000) -> None:
        self.audio = audio
        self.sample_rate = sample_rate


class _FakeBaseQwen3Model:
    """Mock Qwen3-TTS Base model enforcing validate_tts_request rules."""

    def __init__(self) -> None:
        self.config = types.SimpleNamespace(tts_model_type="base")
        self.sample_rate = 24000
        self.calls: list[dict] = []

    def generate(
        self,
        *,
        text: str,
        lang_code: str = "auto",
        ref_audio=None,
        ref_text: str | None = None,
        voice=None,
        instruct=None,
        temperature: float | None = None,
        top_p: float | None = None,
        top_k: int | None = None,
        repetition_penalty: float | None = None,
        max_tokens: int | None = None,
    ):
        assert voice is None, "Base ICL mode must not pass `voice`"
        assert instruct is None, "Base ICL mode must not pass `instruct`"
        assert ref_audio is not None and ref_text, "Base ICL mode requires ref_audio and ref_text"
        self.calls.append(
            {
                "text": text,
                "lang_code": lang_code,
                "ref_audio_id": id(ref_audio),
                "ref_text": ref_text,
                "temperature": temperature,
                "top_p": top_p,
                "top_k": top_k,
                "repetition_penalty": repetition_penalty,
            }
        )
        t = np.linspace(0, 0.8, int(24000 * 0.8), dtype=np.float32)
        wave = 0.25 * np.sin(2 * np.pi * 220 * t).astype(np.float32)
        yield _DummyChunk(wave, sample_rate=24000)


class _FakeCustomVoiceModel:
    def __init__(self) -> None:
        self.config = types.SimpleNamespace(tts_model_type="custom_voice")
        self.sample_rate = 24000
        self.calls: list[dict] = []

    def generate_custom_voice(self, **kwargs):
        self.calls.append(kwargs)
        t = np.linspace(0, 0.6, int(24000 * 0.6), dtype=np.float32)
        wave = 0.2 * np.sin(2 * np.pi * 330 * t).astype(np.float32)
        yield _DummyChunk(wave, sample_rate=24000)


def _write_anchor(anchors_dir: Path, speaker: str, ref_text: str, language: str = "Chinese") -> Path:
    anchors_dir.mkdir(parents=True, exist_ok=True)
    wav_path = anchors_dir / f"{speaker}.wav"
    t = np.linspace(0, 1.2, int(24000 * 1.2), dtype=np.float32)
    wave = 0.2 * np.sin(2 * np.pi * 240 * t).astype(np.float32)
    sf.write(str(wav_path), wave, 24000, subtype="PCM_16")
    meta = {
        "speaker": speaker,
        "language": language,
        "ref_text": ref_text,
        "wav_file": wav_path.name,
        "duration_sec": 1.2,
        "source_model": "mock",
    }
    (anchors_dir / f"{speaker}.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    return wav_path


def test_base_icl_engine_anchors_and_caches_per_scene(tmp_path: Path, monkeypatch):
    anchors_dir = tmp_path / "anchors"
    _write_anchor(anchors_dir, "Vivian", "欢迎来到演播室测试参考音频。")

    engine = Qwen3MLXEngine(
        model_id="mlx-community/Qwen3-TTS-12Hz-1.7B-Base-bf16",
        cache_dir=tmp_path / "cache",
        anchors_dir=anchors_dir,
    )
    fake_model = _FakeBaseQwen3Model()
    engine._model = fake_model

    # Stub anchor loader so offline Windows tests don't require Apple MLX
    def _fake_load(wav_path: Path, sr: int):
        ck = (str(wav_path), wav_path.stat().st_mtime_ns, sr)
        if ck not in engine._anchor_array_cache:
            data, _ = sf.read(str(wav_path), dtype="float32")
            engine._anchor_array_cache[ck] = data
        return engine._anchor_array_cache[ck]

    monkeypatch.setattr(engine, "_load_anchor_audio", _fake_load)

    out1 = tmp_path / "out" / "scene_01.wav"
    out2 = tmp_path / "out" / "scene_02.wav"

    r1 = engine._synthesize_sync(
        SynthesizeRequest(text="第一幕测试旁白", speaker="Vivian", language="Chinese", seed=101, output_path=str(out1))
    )
    r2 = engine._synthesize_sync(
        SynthesizeRequest(text="第二幕测试旁白", speaker="Vivian", language="Chinese", seed=101, output_path=str(out2))
    )
    r1_cached = engine._synthesize_sync(
        SynthesizeRequest(text="第一幕测试旁白", speaker="Vivian", language="Chinese", seed=101)
    )

    assert r1["ok"] and r1["mode"] == "base_icl" and r1["cached"] is False
    assert r2["ok"] and r2["mode"] == "base_icl" and r2["cached"] is False
    assert r1_cached["cached"] is True
    assert out1.is_file() and out2.is_file()
    assert len(fake_model.calls) == 2

    # Same cached anchor array object passed on both scenes (maximizing mlx_audio _icl_cache hit rate)
    assert fake_model.calls[0]["ref_audio_id"] == fake_model.calls[1]["ref_audio_id"]
    assert fake_model.calls[0]["temperature"] == DEFAULT_TEMPERATURE
    assert fake_model.calls[0]["top_p"] == DEFAULT_TOP_P
    assert fake_model.calls[0]["top_k"] == DEFAULT_TOP_K
    assert fake_model.calls[0]["repetition_penalty"] == DEFAULT_ICL_REPETITION_PENALTY


def test_tts_http_app_endpoints_with_base_icl(tmp_path: Path, monkeypatch):
    anchors_dir = tmp_path / "anchors"
    _write_anchor(anchors_dir, "Serena", "你好，这是固定主播参考样本。")

    app = create_tts_app(
        model_id="mlx-community/Qwen3-TTS-12Hz-1.7B-Base-bf16",
        cache_dir=str(tmp_path / "cache"),
        anchors_dir=str(anchors_dir),
    )
    fake_model = _FakeBaseQwen3Model()
    app.state.engine._model = fake_model
    monkeypatch.setattr(
        app.state.engine,
        "_load_anchor_audio",
        lambda wav_path, sr: sf.read(str(wav_path), dtype="float32")[0],
    )

    client = TestClient(app)
    health = client.get("/health").json()
    assert health["ok"] is True
    assert health["mode"] == "base_icl"
    assert "Serena" in health["anchors"]

    anchors_resp = client.get("/v1/anchors").json()
    assert len(anchors_resp["anchors"]) == 1
    assert anchors_resp["anchors"][0]["speaker"] == "Serena"

    syn = client.post(
        "/v1/synthesize",
        json={"text": "接口测试文本", "speaker": "Serena", "language": "Chinese", "seed": 77},
    )
    assert syn.status_code == 200
    payload = syn.json()
    assert payload["mode"] == "base_icl"
    assert payload["anchor_speaker"] == "Serena"
    assert payload["seed"] == 77


def test_custom_voice_fallback_uses_conservative_sampling(tmp_path: Path):
    engine = Qwen3MLXEngine(
        model_id="mlx-community/Qwen3-TTS-12Hz-1.7B-CustomVoice-bf16",
        cache_dir=tmp_path / "cache",
        anchors_dir=tmp_path / "anchors",
    )
    fake_model = _FakeCustomVoiceModel()
    engine._model = fake_model

    res = engine._synthesize_sync(
        SynthesizeRequest(text="兼容模式测试", speaker="Vivian", language="Chinese", instruct="自然平稳")
    )
    assert res["ok"] is True
    assert res["mode"] == "custom_voice"
    assert fake_model.calls[0]["temperature"] == DEFAULT_TEMPERATURE
    assert fake_model.calls[0]["top_p"] == DEFAULT_TOP_P
    assert fake_model.calls[0]["top_k"] == DEFAULT_TOP_K


def test_prompts_default_to_light_adaptive_theme():
    dispatch = RunDispatchMessage(
        run_id="run_test",
        project_id="prj_test",
        project_title="科普视频",
        prompt="介绍一下光速不变原理",
        mode="script",
        options=GenerationOptions(),
    )
    script_prompt = build_script_prompt(dispatch, "")
    assert "#f8fafc" in script_prompt
    assert "不要默认做暗黑科技背景" in script_prompt

    render_dispatch = dispatch.model_copy(update={"mode": "render", "approved_storyboard": {"scenes": []}})
    render_prompt = build_render_prompt(render_dispatch, "")
    assert "切勿无视浅色" in render_prompt
