"""Local Evolution Memory store synced between Cloud Control Plane and Compute Node Agent."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any


class EvolutionMemory:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._rules: list[dict[str, Any]] = self._load()

    def _load(self) -> list[dict[str, Any]]:
        if not self.path.is_file():
            return []
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except Exception:
            return []

    def sync_from_server(self, rules: list[dict[str, Any]]) -> None:
        self._rules = [r for r in rules if r.get("enabled", True)]
        self.path.write_text(json.dumps(self._rules, ensure_ascii=False, indent=2), encoding="utf-8")

    def active_rules(self, override: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
        source = override if override is not None else self._rules
        return [r for r in source if r.get("enabled", True)]

    def render_prompt_section(self, override: list[dict[str, Any]] | None = None) -> str:
        rules = self.active_rules(override)
        if not rules:
            return ""
        lines = ["## Reelduct 自进化制片偏好与避坑规则（必须严格遵循）"]
        for idx, r in enumerate(rules, start=1):
            cat = r.get("category", "general")
            title = r.get("title", "")
            instr = r.get("instruction", "")
            lines.append(f"{idx}. [{cat}] **{title}**: {instr}")
        return "\n".join(lines)
