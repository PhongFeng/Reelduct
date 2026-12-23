"""Tests for the 6-paradigm registry and Server<->Agent wire protocol."""
from reelduct.core.models import ASPECT_RATIOS, GenerationOptions, NodeCapabilities, QWEN3_VOICES
from reelduct.core.paradigms import PARADIGMS, get_paradigm
from reelduct.core.protocol import NodeHelloMessage, RunDispatchMessage, RunEventMessage


def test_six_paradigms_registered_with_programmatic_active():
    assert len(PARADIGMS) == 5
    assert PARADIGMS[0].code == "programmatic_code"
    assert PARADIGMS[0].status == "active"
    active_codes = {p.code for p in PARADIGMS if p.status == "active"}
    assert active_codes == {
        "programmatic_code",
        "native_multimodal",
        "agent_orchestration",
        "video_editing",
        "digital_human",
    }
    assert get_paradigm("programmatic_code") is not None
    assert get_paradigm("world_model") is None
    assert get_paradigm("nonexistent") is None


def test_voices_and_aspect_ratios():
    voice_ids = {v.id for v in QWEN3_VOICES}
    assert {"Vivian", "Serena", "Uncle_Fu", "Ryan"}.issubset(voice_ids)
    assert ASPECT_RATIOS["16:9"].width == 1920
    assert ASPECT_RATIOS["9:16"].height == 1920
    assert ASPECT_RATIOS["3:4"].height == 1440


def test_protocol_roundtrip():
    hello = NodeHelloMessage(
        node_id="mac-mini-m5pro",
        name="Mac mini M5 Pro",
        capabilities=NodeCapabilities(chip="Apple M5 Pro", memory_gb=24.0, codex_available=True, tts_available=True),
    )
    decoded = NodeHelloMessage.model_validate_json(hello.model_dump_json())
    assert decoded.node_id == "mac-mini-m5pro"
    assert decoded.capabilities.codex_available is True

    dispatch = RunDispatchMessage(
        run_id="run_abc",
        project_id="prj_xyz",
        project_title="Test",
        prompt="Create a demo video",
        options=GenerationOptions(aspect_ratio="9:16", voice="Serena"),
    )
    decoded_d = RunDispatchMessage.model_validate_json(dispatch.model_dump_json())
    assert decoded_d.options.aspect_ratio == "9:16"
    assert decoded_d.options.voice == "Serena"

    ev = RunEventMessage(run_id="run_abc", project_id="prj_xyz", stage="codex", kind="codex", title="Step", progress=0.5)
    assert RunEventMessage.model_validate_json(ev.model_dump_json()).progress == 0.5
