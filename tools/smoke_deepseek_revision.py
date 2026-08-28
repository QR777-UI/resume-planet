"""用合成内容验证正式局部修改接口，不读取或发送用户简历。"""

from __future__ import annotations

import json
from urllib.request import Request, urlopen


base_payload = {
    "resume": "# 测试用户\n\n## 项目经历\n\n**知识助手｜产品设计与开发**\n\n- 独立完成需求梳理、原型设计与功能测试，交付可用版本。\n- 根据用户反馈持续优化信息结构与核心流程。",
    "target_kind": "entry",
    "target_label": "项目经历 · 知识助手",
    "target_text": "**知识助手｜产品设计与开发**\n\n- 独立完成需求梳理、原型设计与功能测试，交付可用版本。\n- 根据用户反馈持续优化信息结构与核心流程。",
    "fact_master": [
        {
            "id": "f1",
            "section": "项目经历",
            "text": "独立完成需求梳理、原型设计与功能测试，交付可用版本；根据用户反馈持续优化信息结构与核心流程",
            "source": "合成测试",
            "status": "confirmed",
        }
    ],
    "jd": "",
}

instructions = [
    "压缩冗余表达，保留关键信息和事实。",
    "改成动作清晰、适合 HR 快速阅读的专业表达，不增加新事实。",
    "突出这段经历直接支持的能力和价值，不增加动作、工具、数字或结果。",
]
for instruction in instructions:
    payload = {**base_payload, "instruction": instruction}
    request = Request(
        "http://127.0.0.1:8000/api/resume/revise-fragment",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urlopen(request, timeout=90) as response:
        result = json.loads(response.read().decode("utf-8"))
        print(json.dumps({
            "instruction": instruction,
            "status": response.status,
            "changed": result.get("revised_text", "").strip() != base_payload["target_text"].strip(),
            "summary": result.get("summary", ""),
            "revised_text": result.get("revised_text", ""),
            "audit": result.get("audit", {}).get("status"),
            "corrections": len(result.get("audit", {}).get("corrections", [])),
        }, ensure_ascii=False))
