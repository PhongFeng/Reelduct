"""Native Multimodal Video Generation Engine: Qoder general LLM script -> Qoder Agent VideoGen / Direct API -> FFmpeg QC."""
from __future__ import annotations

import asyncio
import json
import re
import shutil
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

from reelduct.agent.config import AgentConfig
from reelduct.agent.engines.base import EmitFn, EngineResult, VideoEngine
from reelduct.agent.engines.native_multimodal.assembler import assemble_native_video
from reelduct.agent.engines.native_multimodal.dashscope_video import (
    DEFAULT_DIRECT_API_BASE_URL,
    DashScopeVideoClient,
    mask_secret_text,
    resolve_dashscope_model,
)
from reelduct.agent.engines.native_multimodal.prompts import (
    build_native_qoder_render_prompt,
    build_native_script_prompt,
    build_videogen_retrieve_prompt,
    resolve_qoder_videogen_size,
)
from reelduct.agent.engines.native_multimodal.qoder_runner import run_qoder_exec
from reelduct.agent.engines.programmatic.qc import inspect_video_qc
from reelduct.agent.evolution import EvolutionMemory
from reelduct.core.models import ASPECT_RATIOS, NATIVE_VIDEO_MODEL_BY_ID
from reelduct.core.protocol import RunDispatchMessage


def _validate_native_storyboard(path: Path) -> tuple[dict[str, Any] | None, str]:
    if not path.is_file():
        return None, "storyboard.json 不存在"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        return None, f"storyboard.json 解析失败: {exc}"
    if not isinstance(data, dict):
        return None, "storyboard.json 根节点必须为 JSON 对象"
    scenes = data.get("scenes")
    if not isinstance(scenes, list) or len(scenes) == 0:
        return None, "storyboard.json 必须包含至少 1 个分镜镜头 (scenes)"
    for idx, sc in enumerate(scenes):
        if not isinstance(sc, dict):
            return None, f"第 {idx + 1} 镜格式错误"
        if not str(sc.get("title") or "").strip():
            return None, f"第 {idx + 1} 镜缺少 title"
        if not str(sc.get("video_prompt") or sc.get("visual_plan") or sc.get("narration") or "").strip():
            return None, f"第 {idx + 1} 镜缺少 video_prompt"
    return data, ""


def _read_manifest(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {"shots": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {"shots": []}
    except Exception:
        return {"shots": []}


def _write_manifest(path: Path, data: dict[str, Any]) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _build_native_source_bundle(ws: Path, out_path: Path) -> Path:
    bundle: dict[str, str] = {}
    for rel in ("storyboard.json", "project.config.json", "generation_manifest.json"):
        p = ws / rel
        if p.is_file():
            content = p.read_text(encoding="utf-8", errors="replace")
            bundle[rel] = mask_secret_text(content)[:80000]
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(bundle, ensure_ascii=False, indent=2), encoding="utf-8")
    return out_path


class NativeMultimodalEngine(VideoEngine):
    paradigm_code = "native_multimodal"

    def __init__(
        self,
        config: AgentConfig,
        memory: EvolutionMemory,
        *,
        videogen_supports_model_arg: bool = False,
    ) -> None:
        self.config = config
        self.memory = memory
        self.videogen_supports_model_arg = videogen_supports_model_arg

    def _prepare_workspace(self, dispatch: RunDispatchMessage) -> Path:
        ws = self.config.workspaces_dir / dispatch.project_id
        (ws / "clips").mkdir(parents=True, exist_ok=True)
        (ws / "assets").mkdir(parents=True, exist_ok=True)
        (ws / "out").mkdir(parents=True, exist_ok=True)

        opts = dispatch.options
        spec = ASPECT_RATIOS[opts.aspect_ratio]
        vm = NATIVE_VIDEO_MODEL_BY_ID.get(opts.video_model)
        proj_cfg = {
            "projectId": dispatch.project_id,
            "runId": dispatch.run_id,
            "title": dispatch.project_title,
            "paradigm": "native_multimodal",
            "aspectRatio": opts.aspect_ratio,
            "width": spec.width,
            "height": spec.height,
            "videoProvider": opts.video_provider,
            "videoModel": opts.video_model,
            "qoderVideoModel": vm.qoder_model_id if vm else "video_happywan",
            "dashscopeVideoModel": resolve_dashscope_model(opts.video_model, opts.direct_api_model_override),
            "videoResolution": opts.video_resolution,
            "qoderVideoSize": resolve_qoder_videogen_size(opts.aspect_ratio, opts.video_resolution),
            "nativeAudioMode": opts.native_audio_mode,
            "voice": opts.voice,
            "language": opts.language,
        }
        (ws / "project.config.json").write_text(
            json.dumps(proj_cfg, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        if dispatch.mode == "render" and dispatch.approved_storyboard is not None:
            (ws / "storyboard.json").write_text(
                json.dumps(dispatch.approved_storyboard, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        return ws

    async def _download_url_if_needed(self, url: str, dest: Path, cancel_event: asyncio.Event) -> bool:
        if not url.startswith(("http://", "https://")):
            src = Path(url)
            if src.is_file() and src.stat().st_size > 1024 and self._looks_like_mp4(src):
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dest)
                return True
            return False
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix(".tmp.mp4")
        try:
            async with httpx.AsyncClient(timeout=180.0, follow_redirects=True) as client:
                async with client.stream("GET", url) as resp:
                    resp.raise_for_status()
                    ctype = (resp.headers.get("content-type") or "").lower()
                    if any(bad in ctype for bad in ("text/html", "application/json", "text/plain")):
                        return False
                    with tmp.open("wb") as fh:
                        async for chunk in resp.aiter_bytes(65536):
                            if cancel_event.is_set():
                                raise asyncio.CancelledError("Cancelled while downloading video")
                            fh.write(chunk)
            if tmp.is_file() and tmp.stat().st_size > 1024 and self._looks_like_mp4(tmp):
                tmp.replace(dest)
                return True
            tmp.unlink(missing_ok=True)
        except Exception:
            tmp.unlink(missing_ok=True)
        return False

    @staticmethod
    def _looks_like_mp4(path: Path) -> bool:
        try:
            head = path.read_bytes()[:32]
            return b"ftyp" in head or head.startswith(b"\x1a\x45\xdf\xa3")
        except Exception:
            return False

    async def _run_qoder_agent_generation(
        self,
        *,
        ws: Path,
        storyboard: dict[str, Any],
        dispatch: RunDispatchMessage,
        evolution_block: str,
        env: dict[str, str],
        emit: EmitFn,
        cancel_event: asyncio.Event,
    ) -> tuple[list[tuple[dict[str, Any], Path]], str | None, str]:
        opts = dispatch.options
        vm = NATIVE_VIDEO_MODEL_BY_ID.get(opts.video_model)
        qoder_video_model = vm.qoder_model_id if vm else "video_happywan"
        target_size = resolve_qoder_videogen_size(opts.aspect_ratio, opts.video_resolution)
        qoder_llm = (opts.model or "").strip() or "Auto"

        render_prompt = build_native_qoder_render_prompt(
            dispatch,
            qoder_video_model=qoder_video_model,
            target_size=target_size,
            supports_model_arg=self.videogen_supports_model_arg,
            evolution_section=evolution_block,
        )

        plugin_dir = self.config.native_skill_plugin_dir if self.config.native_skill_plugin_dir.is_dir() else None
        q_res = await run_qoder_exec(
            qoder_bin=self.config.qoder_bin,
            workspace=ws,
            prompt=render_prompt,
            env=env,
            emit=emit,
            cancel_event=cancel_event,
            session_id=dispatch.qoder_session_id if dispatch.is_followup else None,
            model=qoder_llm,
            plugin_dir=plugin_dir,
            timeout_sec=max(900, self.config.run_timeout_sec),
            stage_label="rendering",
        )
        session_id = q_res.session_id or dispatch.qoder_session_id
        last_msg = q_res.last_message

        # Surface Qoder VideoGen entitlement / submission errors clearly instead of letting FFmpeg fail on missing files
        for terr in q_res.tool_errors:
            if "403" in terr and "pricing" in terr.lower():
                raise RuntimeError(
                    "Qoder CN CLI 内置 VideoGen 返回 HTTP 403（当前登录的 Qoder CN 账号套餐暂未包含 VideoGen 权限，"
                    "详情见 https://qoder.com.cn/pricing?client=qoder）。"
                    "若你已订阅阿里云百炼 Token Plan，请在右上角「算力节点与配置」抽屉填入 Token Plan API Key（sk-sp-...）并切换为「API Key 直连」通道。"
                )
            if "inference.videos.submit" in terr or "video generation" in terr.lower():
                raise RuntimeError(f"Qoder VideoGen 提交失败：{mask_secret_text(terr)[:360]}")

        scenes = storyboard.get("scenes") or []
        manifest_path = ws / "generation_manifest.json"
        clips_dir = ws / "clips"

        def _collect_downloaded_and_pending() -> tuple[dict[str, Path], list[dict[str, str]]]:
            manifest = _read_manifest(manifest_path)
            shot_entries = {
                str(s.get("shot_id") or ""): s
                for s in (manifest.get("shots") or [])
                if isinstance(s, dict)
            }
            ready: dict[str, Path] = {}
            pending: list[dict[str, str]] = []
            for idx, sc in enumerate(scenes, start=1):
                sid = str(sc.get("id") or f"shot_{idx:02d}")
                cand = clips_dir / f"{sid}.mp4"
                if cand.is_file() and cand.stat().st_size > 1024:
                    ready[sid] = cand
                    continue
                entry = shot_entries.get(sid) or {}
                lp = str(entry.get("local_path") or "").strip()
                if lp:
                    lp_path = Path(lp) if Path(lp).is_absolute() else (ws / lp)
                    if lp_path.is_file() and lp_path.stat().st_size > 1024:
                        ready[sid] = lp_path
                        continue
                vid = str(entry.get("video_id") or "").strip()
                if not vid and idx - 1 < len(q_res.video_ids):
                    vid = q_res.video_ids[idx - 1]
                vurl = str(entry.get("video_url") or "").strip()
                if not vurl and idx - 1 < len(q_res.video_urls):
                    vurl = q_res.video_urls[idx - 1]
                pending.append({"shot_id": sid, "video_id": vid, "video_url": vurl})
            return ready, pending

        ready_map, pending = _collect_downloaded_and_pending()

        # First try downloading any directly reported URLs
        for item in list(pending):
            if item["video_url"]:
                dst = clips_dir / f"{item['shot_id']}.mp4"
                if await self._download_url_if_needed(item["video_url"], dst, cancel_event):
                    ready_map[item["shot_id"]] = dst

        ready_map, pending = _collect_downloaded_and_pending()

        # If shots submitted video_ids asynchronously and haven't landed on disk yet, poll via VideoGenRetrieve
        max_retrieve_rounds = 18
        for round_idx in range(1, max_retrieve_rounds + 1):
            retrievable = [p for p in pending if p.get("video_id")]
            if not pending or not retrievable:
                break
            if cancel_event.is_set():
                raise asyncio.CancelledError("Cancelled while waiting for VideoGenRetrieve")
            wait_sec = 12 if round_idx <= 3 else 20
            await emit(
                "rendering",
                "videogen",
                f"等待 Qoder 异步视频渲染（第 {round_idx} 次检视）",
                f"待回收镜头 {len(retrievable)} 个：{', '.join(p['shot_id'] for p in retrievable)}",
                min(0.76, 0.35 + round_idx * 0.025),
                None,
            )
            await asyncio.sleep(wait_sec)
            ret_prompt = build_videogen_retrieve_prompt(retrievable)
            r_res = await run_qoder_exec(
                qoder_bin=self.config.qoder_bin,
                workspace=ws,
                prompt=ret_prompt,
                env=env,
                emit=emit,
                cancel_event=cancel_event,
                session_id=session_id,
                model="Fast",
                plugin_dir=plugin_dir,
                timeout_sec=180,
                stage_label="rendering",
            )
            session_id = r_res.session_id or session_id
            if r_res.last_message:
                last_msg = r_res.last_message

            # Also attempt direct download of any newly spotted URLs
            for idx_u, url in enumerate(r_res.video_urls):
                if idx_u < len(retrievable):
                    sid = retrievable[idx_u]["shot_id"]
                    dst = clips_dir / f"{sid}.mp4"
                    if not dst.is_file():
                        await self._download_url_if_needed(url, dst, cancel_event)

            ready_map, pending = _collect_downloaded_and_pending()

        # Final fallback: check if any mp4 files were saved anywhere inside workspace by Qoder
        if len(ready_map) < len(scenes):
            extra_mp4s = sorted(
                [p for p in ws.rglob("*.mp4") if p.parent.name != "out" and p.parent.name != "normalized" and p.stat().st_size > 1024],
                key=lambda p: p.stat().st_mtime,
            )
            used = {p.resolve() for p in ready_map.values()}
            avail = [p for p in extra_mp4s if p.resolve() not in used]
            for idx, sc in enumerate(scenes, start=1):
                sid = str(sc.get("id") or f"shot_{idx:02d}")
                if sid not in ready_map and avail:
                    ready_map[sid] = avail.pop(0)

        ordered_clips: list[tuple[dict[str, Any], Path]] = []
        missing: list[str] = []
        for idx, sc in enumerate(scenes, start=1):
            sid = str(sc.get("id") or f"shot_{idx:02d}")
            p = ready_map.get(sid)
            if p and p.is_file():
                ordered_clips.append((sc, p))
            else:
                missing.append(sid)

        if missing:
            raise RuntimeError(
                f"Qoder Agent 未能生成并落盘以下镜头：{', '.join(missing)}。"
                f"最后回报：{mask_secret_text(last_msg or q_res.stderr_tail)[:300]}"
            )

        return ordered_clips

    async def _generate_script_via_token_plan_llm(
        self,
        *,
        ws: Path,
        prompt: str,
        preferred_model: str,
        api_key: str,
        base_url: str,
        emit: EmitFn,
    ) -> tuple[dict[str, Any], str]:
        """Fallback OpenAI-compatible script generation using configured Token Plan / DashScope key."""
        parsed = urlparse(base_url.strip() or DEFAULT_DIRECT_API_BASE_URL)
        origin = f"{parsed.scheme}://{parsed.netloc}" if parsed.scheme and parsed.netloc else "https://token-plan.cn-beijing.maas.aliyuncs.com"
        chat_url = f"{origin}/compatible-mode/v1/chat/completions"

        candidates: list[str] = []
        pref_norm = preferred_model.strip().lower()
        if pref_norm and pref_norm not in ("auto", "fast"):
            candidates.append(pref_norm)
        for fallback in ("qwen3.5-plus", "qwen-max", "qwen3-max", "qwen-plus"):
            if fallback not in candidates:
                candidates.append(fallback)

        sys_msg = (
            "你是 Reelduct 首席视觉导演。请严格仅输出一个合法的 JSON 对象（不要用 markdown 代码块外的多余文字），"
            "字段必须完全符合用户提示中要求写入 storyboard.json 的标准结构，包含非空 scenes 数组。"
        )
        headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
        last_err = ""

        async with httpx.AsyncClient(timeout=120.0) as client:
            for model_id in candidates:
                await emit(
                    "scripting",
                    "status",
                    f"使用 Token Plan 通用大模型策划脚本 ({model_id})",
                    "自动切换至已配置的 Token Plan 兼容接口",
                    0.45,
                    {"cli_backend": "direct_api", "model": model_id},
                )
                try:
                    resp = await client.post(
                        chat_url,
                        headers=headers,
                        json={
                            "model": model_id,
                            "messages": [
                                {"role": "system", "content": sys_msg},
                                {"role": "user", "content": prompt},
                            ],
                            "temperature": 0.7,
                        },
                    )
                    if resp.status_code >= 400:
                        last_err = mask_secret_text(f"HTTP {resp.status_code}: {resp.text[:240]}")
                        continue
                    data = resp.json()
                    content = str(((data.get("choices") or [{}])[0].get("message") or {}).get("content") or "").strip()
                    m = re.search(r"\{[\s\S]*\}", content)
                    if not m:
                        last_err = "模型未返回 JSON 对象"
                        continue
                    sb_obj = json.loads(m.group(0))
                    sb_path = ws / "storyboard.json"
                    sb_path.write_text(json.dumps(sb_obj, ensure_ascii=False, indent=2), encoding="utf-8")
                    valid, err = _validate_native_storyboard(sb_path)
                    if valid is not None:
                        return valid, model_id
                    last_err = err
                except Exception as exc:
                    last_err = mask_secret_text(str(exc))

        raise RuntimeError(f"Token Plan 通用大模型分镜策划失败：{last_err}"), session_id, last_msg

    async def _run_direct_api_generation(
        self,
        *,
        ws: Path,
        storyboard: dict[str, Any],
        dispatch: RunDispatchMessage,
        emit: EmitFn,
        cancel_event: asyncio.Event,
    ) -> list[tuple[dict[str, Any], Path]]:
        opts = dispatch.options
        creds = dispatch.provider_credentials or {}
        api_key = (creds.get("api_key") or self.config.video_api_key or "").strip()
        base_url = (creds.get("base_url") or self.config.video_api_base_url or DEFAULT_DIRECT_API_BASE_URL).strip()
        if not api_key:
            raise RuntimeError(
                "当前选择了「API Key 直连」通道，但尚未配置阿里云百炼 / Token Plan API Key。"
                "请先在右上角「算力节点与配置」抽屉填入 API Key，或切换为「Qoder Agent (Token Plan)」通道。"
            )

        model_id = resolve_dashscope_model(opts.video_model, opts.direct_api_model_override)
        client = DashScopeVideoClient(api_key=api_key, base_url=base_url)

        scenes = storyboard.get("scenes") or []
        clips_dir = ws / "clips"
        manifest_shots: list[dict[str, Any]] = []
        ordered_clips: list[tuple[dict[str, Any], Path]] = []

        for idx, sc in enumerate(scenes, start=1):
            sid = str(sc.get("id") or f"shot_{idx:02d}")
            vprompt = str(sc.get("video_prompt") or sc.get("visual_plan") or sc.get("narration") or "").strip()
            audio_cue = str(sc.get("audio_cue") or "").strip()
            if opts.native_audio_mode == "native_audio" and audio_cue and audio_cue not in vprompt:
                vprompt = f"{vprompt}。音频氛围：{audio_cue}"
            dur = int(sc.get("duration_sec") or 5)
            dst = clips_dir / f"{sid}.mp4"
            prog = min(0.75, 0.15 + (idx - 1) / max(len(scenes), 1) * 0.55)
            await emit(
                "rendering",
                "videogen",
                f"直连生成第 {idx}/{len(scenes)} 镜 ({sid})",
                f"模型 {model_id} · {dur}s · {opts.video_resolution}",
                prog,
                {"shot_id": sid, "model": model_id},
            )
            shot_res = await client.generate_shot(
                shot_id=sid,
                prompt=vprompt,
                model=model_id,
                aspect_ratio=opts.aspect_ratio,
                resolution=opts.video_resolution,
                duration_sec=dur,
                audio=(opts.native_audio_mode == "native_audio"),
                dest_path=dst,
                emit=emit,
                cancel_event=cancel_event,
            )
            ordered_clips.append((sc, shot_res.local_path))
            manifest_shots.append(
                {
                    "shot_id": sid,
                    "task_id": shot_res.task_id,
                    "model": shot_res.model,
                    "status": "downloaded",
                    "local_path": f"clips/{sid}.mp4",
                    "duration_seconds": dur,
                }
            )
            _write_manifest(
                ws / "generation_manifest.json",
                {
                    "provider": "direct_api",
                    "base_url": base_url,
                    "requested_model": model_id,
                    "shots": manifest_shots,
                },
            )

        return ordered_clips

    async def _generate_script_via_token_plan_llm(
        self,
        *,
        ws: Path,
        prompt: str,
        preferred_model: str,
        api_key: str,
        base_url: str,
        emit: EmitFn,
    ) -> tuple[dict[str, Any], str]:
        """Fallback OpenAI-compatible script generation using configured Token Plan / DashScope key."""
        parsed = urlparse(base_url.strip() or DEFAULT_DIRECT_API_BASE_URL)
        origin = f"{parsed.scheme}://{parsed.netloc}" if parsed.scheme and parsed.netloc else "https://token-plan.cn-beijing.maas.aliyuncs.com"
        chat_url = f"{origin}/compatible-mode/v1/chat/completions"

        candidates: list[str] = []
        pref_norm = preferred_model.strip().lower()
        if pref_norm and pref_norm not in ("auto", "fast"):
            candidates.append(pref_norm)
        for fallback in ("qwen3.5-plus", "qwen-max", "qwen3-max", "qwen-plus"):
            if fallback not in candidates:
                candidates.append(fallback)

        sys_msg = (
            "你是 Reelduct 首席视觉导演。请严格仅输出一个合法的 JSON 对象（不要用 markdown 代码块外的多余文字），"
            "字段必须完全符合用户提示中要求写入 storyboard.json 的标准结构，包含非空 scenes 数组。"
        )
        headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
        last_err = ""

        async with httpx.AsyncClient(timeout=120.0) as client:
            for model_id in candidates:
                await emit(
                    "scripting",
                    "status",
                    f"使用 Token Plan 通用大模型策划脚本 ({model_id})",
                    "自动切换至已配置的 Token Plan 兼容接口",
                    0.45,
                    {"cli_backend": "direct_api", "model": model_id},
                )
                try:
                    resp = await client.post(
                        chat_url,
                        headers=headers,
                        json={
                            "model": model_id,
                            "messages": [
                                {"role": "system", "content": sys_msg},
                                {"role": "user", "content": prompt},
                            ],
                            "temperature": 0.7,
                        },
                    )
                    if resp.status_code >= 400:
                        last_err = mask_secret_text(f"HTTP {resp.status_code}: {resp.text[:240]}")
                        continue
                    data = resp.json()
                    content = str(((data.get("choices") or [{}])[0].get("message") or {}).get("content") or "").strip()
                    m = re.search(r"\{[\s\S]*\}", content)
                    if not m:
                        last_err = "模型未返回 JSON 对象"
                        continue
                    sb_obj = json.loads(m.group(0))
                    sb_path = ws / "storyboard.json"
                    sb_path.write_text(json.dumps(sb_obj, ensure_ascii=False, indent=2), encoding="utf-8")
                    valid, err = _validate_native_storyboard(sb_path)
                    if valid is not None:
                        return valid, model_id
                    last_err = err
                except Exception as exc:
                    last_err = mask_secret_text(str(exc))

        raise RuntimeError(f"Token Plan 通用大模型分镜策划失败：{last_err}")

    async def execute(
        self,
        dispatch: RunDispatchMessage,
        emit: EmitFn,
        cancel_event: asyncio.Event,
    ) -> EngineResult:
        env = self.config.build_env()
        opts = dispatch.options
        mode = dispatch.mode or "render"
        qoder_llm = (opts.model or "").strip() or "Qwen4-Max"

        stage_init = "准备工作区并调用 Qoder 通用大模型策划影视分镜" if mode == "script" else "准备工作区并锁定已审批多模态分镜"
        await emit("preparing", "status", stage_init, f"项目 {dispatch.project_id}", 0.06, None)
        ws = self._prepare_workspace(dispatch)
        evolution_block = self.memory.render_prompt_section(dispatch.evolution_rules)

        # ============================================================== STAGE 1: SCRIPT (Qoder General LLM)
        if mode == "script":
            prompt = build_native_script_prompt(dispatch, evolution_block)
            await emit(
                "scripting",
                "status",
                "Qoder 通用大模型正在策划影视分镜脚本",
                f"脚本模型: {qoder_llm} · 目标视频模型: {opts.video_model}",
                0.18,
                {"cli_backend": "qoder", "model": qoder_llm},
            )
            q_res = await run_qoder_exec(
                qoder_bin=self.config.qoder_bin,
                workspace=ws,
                prompt=prompt,
                env=env,
                emit=emit,
                cancel_event=cancel_event,
                session_id=dispatch.qoder_session_id if dispatch.is_followup else None,
                model=qoder_llm,
                disallowed_tools=["VideoGen", "VideoGenRetrieve", "ImageGen"],
                timeout_sec=min(360, self.config.run_timeout_sec),
                stage_label="scripting",
            )
            sb_path = ws / "storyboard.json"
            sb_data, err = _validate_native_storyboard(sb_path)
            used_backend = "qoder"
            used_model = qoder_llm

            # If Qoder CN CLI returned 403 / quota error 112 and Token Plan API key is available, fallback seamlessly
            qoder_quota_err = q_res.is_error and (
                q_res.error_code == "112"
                or "403" in q_res.error_message
                or "pricing" in q_res.error_message.lower()
                or "403" in q_res.last_message
            )
            creds = dispatch.provider_credentials or {}
            fallback_key = (creds.get("api_key") or self.config.video_api_key or "").strip()
            fallback_base = (creds.get("base_url") or self.config.video_api_base_url or DEFAULT_DIRECT_API_BASE_URL).strip()

            if sb_data is None and qoder_quota_err:
                if fallback_key:
                    await emit(
                        "scripting",
                        "status",
                        "Qoder CN 账户额度不足，自动切至 Token Plan 通用大模型",
                        "使用已配置的 sk-sp API Key 继续完成分镜脚本策划",
                        0.38,
                        None,
                    )
                    sb_data, used_model = await self._generate_script_via_token_plan_llm(
                        ws=ws,
                        prompt=prompt,
                        preferred_model=qoder_llm,
                        api_key=fallback_key,
                        base_url=fallback_base,
                        emit=emit,
                    )
                    used_backend = "direct_api"
                else:
                    raise RuntimeError(
                        "Qoder CN CLI 返回 HTTP 403 / 额度不足（error_code=112）。"
                        "请充值 Qoder CN 套餐，或在右上角「算力节点与配置」填入阿里云百炼 Token Plan API Key（sk-sp-...）自动接管。"
                    )

            if sb_data is None:
                await emit("scripting", "status", "脚本校验自动修正", err, 0.72, None)
                repair_res = await run_qoder_exec(
                    qoder_bin=self.config.qoder_bin,
                    workspace=ws,
                    prompt=(
                        f"上一轮未能写入合法的 `storyboard.json`（原因：{err}）。"
                        "请立即修复并写入包含非空 `scenes` 数组（每镜含 `id`、`title`、`duration_sec`、`mode`、`video_prompt`、`visual_plan`、`narration`）的合法 JSON。严禁调用 VideoGen/ImageGen。"
                    ),
                    env=env,
                    emit=emit,
                    cancel_event=cancel_event,
                    session_id=q_res.session_id,
                    model=qoder_llm,
                    disallowed_tools=["VideoGen", "VideoGenRetrieve", "ImageGen"],
                    timeout_sec=180,
                    stage_label="scripting",
                )
                q_res.session_id = repair_res.session_id or q_res.session_id
                if repair_res.last_message:
                    q_res.last_message = repair_res.last_message
                sb_data, err = _validate_native_storyboard(sb_path)

            if sb_data is None:
                raise RuntimeError(f"原生多模态分镜脚本校验失败：{err}")

            shot_count = len(sb_data.get("scenes") or [])
            total_planned = sum(int(s.get("duration_sec") or 5) for s in (sb_data.get("scenes") or []))
            summary = (
                (q_res.last_message.strip() if used_backend == "qoder" else "")
                or f"已完成原生多模态分镜策划（共 {shot_count} 镜，预计约 {total_planned} 秒）。请在右侧审阅或编辑每个镜头的画面提示词与秒数，满意后点击「审批并生成视频」。"
            )
            return EngineResult(
                mode="script",
                storyboard_path=sb_path,
                storyboard=sb_data,
                assistant_summary=summary,
                qoder_session_id=q_res.session_id if used_backend == "qoder" else None,
                cli_backend=used_backend,
                model_used=used_model,
            )

        # ============================================================== STAGE 2: RENDER (Wan / HappyWan)
        sb_path = ws / "storyboard.json"
        sb_data, err = _validate_native_storyboard(sb_path)
        if sb_data is None:
            raise RuntimeError(f"无法读取已审批的原生多模态分镜脚本：{err}")

        out_dir = ws / "out"
        final_mp4 = out_dir / "final.mp4"
        poster_jpg = out_dir / "poster.jpg"
        qc_file = out_dir / "qc.json"
        final_mp4.unlink(missing_ok=True)

        session_id = dispatch.qoder_session_id
        provider_summary = ""
        if opts.video_provider == "direct_api":
            ordered_clips = await self._run_direct_api_generation(
                ws=ws,
                storyboard=sb_data,
                dispatch=dispatch,
                emit=emit,
                cancel_event=cancel_event,
            )
            resolved_model_label = resolve_dashscope_model(opts.video_model, opts.direct_api_model_override)
            provider_summary = f"已通过 API Key 直连（{resolved_model_label}）生成 {len(ordered_clips)} 个原生镜头并完成封装。"
        else:
            ordered_clips, session_id, agent_msg = await self._run_qoder_agent_generation(
                ws=ws,
                storyboard=sb_data,
                dispatch=dispatch,
                evolution_block=evolution_block,
                env=env,
                emit=emit,
                cancel_event=cancel_event,
            )
            resolved_model_label = f"qoder:{opts.video_model}"
            provider_summary = agent_msg.strip() or f"已通过 Qoder Agent ({opts.video_model}) 生成 {len(ordered_clips)} 个镜头并完成封装。"

        assembly_report = await assemble_native_video(
            clips=ordered_clips,
            output_mp4=final_mp4,
            poster_jpg=poster_jpg,
            aspect_ratio=opts.aspect_ratio,
            resolution=opts.video_resolution,
            audio_mode=opts.native_audio_mode,
            voice=opts.voice,
            language=opts.language,
            tts_url=self.config.tts_url,
            work_dir=ws,
            env=env,
            emit=emit,
            cancel_event=cancel_event,
        )

        await emit("qc", "qc", "运行确定性质量门禁", "校验视频流、音轨、编码规范与画幅比例", 0.90, None)
        qc = inspect_video_qc(
            final_mp4,
            expected_aspect_ratio=opts.aspect_ratio,
            expected_width=assembly_report["target_width"],
            expected_height=assembly_report["target_height"],
            env=env,
        )
        if not qc.passed:
            raise RuntimeError(f"原生多模态成片未通过确定性质量门禁：{'; '.join(qc.issues)}")

        qc.extra["assembly"] = assembly_report
        qc.extra["video_provider"] = opts.video_provider
        qc.extra["video_model"] = opts.video_model
        qc_file.write_text(qc.model_dump_json(indent=2), encoding="utf-8")
        source_bundle = _build_native_source_bundle(ws, out_dir / "source_bundle.json")

        await emit(
            "qc",
            "qc",
            "质量门禁通过",
            f"{qc.width}x{qc.height} · {qc.duration_sec:.1f}s · {qc.video_codec}/{qc.audio_codec} · {qc.file_size_bytes / (1024*1024):.2f} MB",
            0.94,
            qc.model_dump(),
        )

        summary = (
            f"{provider_summary} 最终成片 {qc.width}x{qc.height}，时长 {qc.duration_sec:.1f}s。"
            if len(provider_summary) < 160
            else provider_summary
        )
        return EngineResult(
            mode="render",
            video_path=final_mp4,
            poster_path=poster_jpg if poster_jpg.is_file() else None,
            qc_path=qc_file,
            storyboard_path=sb_path,
            source_bundle_path=source_bundle,
            qc=qc,
            storyboard=sb_data,
            assistant_summary=summary,
            qoder_session_id=session_id,
            cli_backend="qoder" if opts.video_provider == "qoder_agent" else "direct_api",
            model_used=resolved_model_label,
        )
