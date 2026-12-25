"""Skills：按需加载的能力包。

一个 Skill = 名称 + 描述 + 工具白名单 + 追加的系统提示。用途：
- 同一个 Agent 面对不同任务只暴露相关工具子集（省 token、减少误选）
- 把"做某类事的工作方法"沉淀为可复用配置（与 Capability 互补：Capability 是可执行
  步骤 DSL，Skill 是工具组合 + 方法论提示，二者可叠加）

加载：config/skills.yaml（示例见仓库），SkillRegistry.load()。
Runtime 用法：RunConfig.skill = "rag_analysis" → 组装上下文时 tools=registry.schemas(only=skill.tools)
且追加 skill.prompt 到 system 段，skill_activated 事件可观测。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


@dataclass
class Skill:
    name: str
    description: str
    tools: list[str] = field(default_factory=list)  # 工具白名单；空 = 不限制
    prompt: str = ""  # 追加到 system 的方法论提示
    tags: list[str] = field(default_factory=list)


class SkillRegistry:
    def __init__(self, skills: dict[str, Skill] | None = None) -> None:
        self.skills = skills or {}

    @classmethod
    def load(cls, path: Path | None = None) -> SkillRegistry:
        path = path or Path(__file__).resolve().parents[2] / "config" / "skills.yaml"
        if not path.exists():
            return cls()
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        skills: dict[str, Skill] = {}
        for item in raw.get("skills", []):
            skill = Skill(
                name=item["name"],
                description=item.get("description", ""),
                tools=list(item.get("tools") or []),
                prompt=item.get("prompt", ""),
                tags=list(item.get("tags") or []),
            )
            skills[skill.name] = skill
        return cls(skills)

    def get(self, name: str) -> Skill:
        if name not in self.skills:
            raise KeyError(f"unknown skill: {name}. available: {sorted(self.skills)}")
        return self.skills[name]

    def names(self) -> list[str]:
        return sorted(self.skills)

    def to_list(self) -> list[dict[str, Any]]:
        return [
            {"name": s.name, "description": s.description, "tools": s.tools, "tags": s.tags}
            for s in self.skills.values()
        ]
