"""用合成内容验证 JD 动态证据访谈接口，不读取或发送用户简历。"""

from __future__ import annotations

import json
from urllib.request import Request, urlopen


payload = {
    "resume": "# 测试用户\n\n## 项目经历\n\n- 参与知识助手需求梳理与功能测试",
    "jd": "产品助理：负责用户需求分析、产品方案与项目推进。",
    "requirement": "用户需求分析能力",
    "question": "你是否做过用户需求分析？请说说真实场景。",
    "answer": "做过，在知识助手项目里访谈过几位测试用户。",
    "history": [],
    "fact_master": [{
        "id": "f1",
        "section": "项目经历",
        "text": "参与知识助手需求梳理与功能测试",
        "source": "合成测试",
        "status": "confirmed",
    }],
    "follow_up_count": 0,
}
request = Request(
    "http://127.0.0.1:8000/api/jd/interview/evaluate",
    data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
    headers={"Content-Type": "application/json"},
)
with urlopen(request, timeout=90) as response:
    result = json.loads(response.read().decode("utf-8"))
    print(json.dumps({"status_code": response.status, **result}, ensure_ascii=False))
