"""LLM 驱动的文档分类与标签提取。模型不可用时返回 None，不阻断入库流程。"""

import logging
from typing import Any

from sqlalchemy.orm import Session

from app.llm.gateway import LLMError, LLMGateway
from app.llm.router import NoModelAvailable

logger = logging.getLogger(__name__)

CATEGORIES = ["投资管理制度", "财务管理制度", "风险管理制度", "经营分析报告", "财务报表", "指标口径说明", "其他"]

PROMPT = """你是企业知识库的分类助手。根据下面的文档内容，判断它的类别并提取关键词标签。

可选类别（只能从中选择一个）：
{categories}

要求：
- 只输出 JSON：{{"title": "文档标题", "category": "类别", "tags": ["标签1", "标签2", "标签3"]}}
- 标签 3～6 个，优先使用业务概念，如：资产负债率、投资关系、风险传导
- title 是简洁的中文标题，不超过 30 字

文档内容：
{excerpt}
"""


def classify_document(gateway: LLMGateway, db: Session | None, text: str) -> dict[str, Any] | None:
    messages = [
        {"role": "system", "content": "你只输出合法的 JSON，不输出任何其他内容。"},
        {"role": "user", "content": PROMPT.format(categories="、".join(CATEGORIES), excerpt=text[:3000])},
    ]
    try:
        result = gateway.chat(messages, task="classification", temperature=0.0, json_mode=True, max_tokens=300, db=db)
        data = result.json()
    except (NoModelAvailable, LLMError, ValueError) as e:
        logger.warning("classification skipped: %s", e)
        return None

    category = data.get("category") if data.get("category") in CATEGORIES else "其他"
    tags = [str(t).strip() for t in data.get("tags") or [] if str(t).strip()]
    return {
        "title": str(data.get("title") or "").strip()[:100],
        "category": category,
        "tags": tags[:8],
        "model": result.model,
    }
