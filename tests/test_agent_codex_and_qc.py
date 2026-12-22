"""Tests for Codex CLI JSONL runner, cancellation, EvolutionMemory, and QC bundler."""
import asyncio
import json
import sys
from pathlib import Path

import pytest

from reelduct.agent.engines.programmatic.agy_runner import parse_agy_json_line, run_agy_exec
from reelduct.agent.engines.programmatic.codex_runner import parse_codex_json_line, run_codex_exec
from reelduct.agent.engines.programmatic.qc import build_source_bundle, inspect_video_qc
from reelduct.agent.evolution import EvolutionMemory


def test_parse_codex_json_line():
    assert parse_codex_json_line("not json") is None
    ev = parse_codex_json_line('{"type":"thread.started","thread_id":"thr_123"}')
    assert ev is not None and ev["thread_id"] == "thr_123"


def test_evolution_memory_sync_and_prompt(tmp_path: Path):
    mem = EvolutionMemory(tmp_path / "evolution.json")
    mem.sync_from_server(
        [
            {"id": "1", "category": "visual", "title": "大字体", "instruction": "标题不小于 56px", "enabled": True},
            {"id": "2", "category": "pacing", "title": "禁用规则", "instruction": "不应出现", "enabled": False},
        ]
    )
    rendered = mem.render_prompt_section()
    assert "大字体" in rendered
    assert "禁用规则" not in rendered


def test_source_bundle_and_missing_video_qc(tmp_path: Path):
    ws = tmp_path / "ws"
    (ws / "src").mkdir(parents=True)
    (ws / "storyboard.json").write_text('{"scenes":[]}', encoding="utf-8")
    (ws / "src" / "Video.tsx").write_text("export const A = 1;", encoding="utf-8")

    bundle_path = build_source_bundle(ws, ws / "out" / "source_bundle.json")
    bundle = json.loads(bundle_path.read_text(encoding="utf-8"))
    assert "storyboard.json" in bundle
    assert "src/Video.tsx" in bundle

    qc = inspect_video_qc(ws / "out" / "final.mp4")
    assert qc.passed is False
    assert any("missing" in i.lower() for i in qc.issues)


@pytest.mark.asyncio
async def test_mock_codex_runner_streams_events_and_captures_thread_id(tmp_path: Path):
    # Create a tiny cross-platform Python mock script masquerading as Codex CLI
    mock_script = tmp_path / "mock_codex.py"
    mock_script.write_text(
        """
import json, sys
_prompt = sys.stdin.read()
events = [
    {"type": "thread.started", "thread_id": "thr_mock_999"},
    {"type": "item.completed", "item": {"type": "reasoning", "text": "Planning 3 scenes"}},
    {"type": "item.started", "item": {"type": "command_execution", "command": "node scripts/tts.mjs"}},
    {"type": "item.completed", "item": {"type": "command_execution", "command": "node scripts/tts.mjs", "exit_code": 0, "status": "completed", "aggregated_output": "[tts] done"}},
    {"type": "item.completed", "item": {"type": "file_change", "changes": [{"path": "src/Video.tsx"}]}},
    {"type": "item.completed", "item": {"type": "agent_message", "text": "视频制作完成，共 3 幕"}},
]
for e in events:
    print(json.dumps(e, ensure_ascii=False), flush=True)
""".strip(),
        encoding="utf-8",
    )

    # Wrap with tiny batch/shell runner? Even simpler: invoke python directly by writing a tiny cmd/sh shim
    if sys.platform == "win32":
        shim = tmp_path / "mock_codex.cmd"
        shim.write_text(f'@echo off\n"{sys.executable}" "{mock_script}" %*\n', encoding="utf-8")
    else:
        shim = tmp_path / "mock_codex.sh"
        shim.write_text(f'#!/usr/bin/env bash\nexec "{sys.executable}" "{mock_script}" "$@"\n', encoding="utf-8")
        shim.chmod(0o755)

    captured = []

    async def emit(stage, kind, title, detail, progress, meta):
        captured.append((stage, kind, title, detail, progress))

    res = await run_codex_exec(
        codex_bin=str(shim),
        workspace=tmp_path,
        prompt="hello world",
        env={},
        emit=emit,
        cancel_event=asyncio.Event(),
        timeout_sec=30,
    )
    assert res.returncode == 0
    assert res.thread_id == "thr_mock_999"
    assert "视频制作完成" in res.last_message
    assert any(stage == "tts" for stage, *_ in captured)
    assert "src/Video.tsx" in res.files_changed


@pytest.mark.asyncio
async def test_mock_agy_runner_streams_events_and_captures_conversation_id(tmp_path: Path):
    assert parse_agy_json_line("bad") is None
    mock_script = tmp_path / "mock_agy.py"
    mock_script.write_text(
        """
import json, sys
argv = sys.argv[1:]
assert "--model" in argv and "Gemini 4 Neon" in argv
events = [
    {"event": "init", "conversation_id": "conv_agy_777", "init": {"cwd": "."}},
    {"event": "step_update", "step_update": {"conversation_id": "conv_agy_777", "step_type": "run_command", "state": "DONE", "command": "node scripts/tts.mjs"}},
    {"event": "step_update", "step_update": {"conversation_id": "conv_agy_777", "step_type": "agent_response", "state": "DONE", "text_delta": "Antigravity 视频生成完成"}},
    {"event": "result", "result": {"conversation_id": "conv_agy_777", "status": "SUCCESS", "response": "Antigravity 视频生成完成", "usage": {"total_tokens": 1234}}},
]
for e in events:
    print(json.dumps(e, ensure_ascii=False), flush=True)
""".strip(),
        encoding="utf-8",
    )
    if sys.platform == "win32":
        shim = tmp_path / "mock_agy.cmd"
        shim.write_text(f'@echo off\n"{sys.executable}" "{mock_script}" %*\n', encoding="utf-8")
    else:
        shim = tmp_path / "mock_agy.sh"
        shim.write_text(f'#!/usr/bin/env bash\nexec "{sys.executable}" "{mock_script}" "$@"\n', encoding="utf-8")
        shim.chmod(0o755)

    captured = []

    async def emit(stage, kind, title, detail, progress, meta):
        captured.append((stage, kind, title, detail, progress))

    res = await run_agy_exec(
        agy_bin=str(shim),
        workspace=tmp_path,
        prompt="build video",
        env={},
        emit=emit,
        cancel_event=asyncio.Event(),
        model="Gemini 4 Neon",
        reasoning_effort="high",
        timeout_sec=30,
    )
    assert res.returncode == 0
    assert res.conversation_id == "conv_agy_777"
    assert "Antigravity 视频生成完成" in res.last_message
    assert any(stage == "tts" for stage, *_ in captured)
