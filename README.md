# 履历星球 · AI 简历工作台

面向中文求职者的 AI 简历工作台。产品围绕真实事实建立“经历采集 → 事实母版 →
基础简历 → JD 分析与动态追问 → 岗位定制 → ATS 检查 → Word/PDF 导出”闭环。

## 当前能力

- 支持 AI 访谈、快速填写和上传旧简历三种输入方式
- 姓名和联系方式为最低必填项，其余信息可稍后补充
- 基于用户真实经历润色、提炼和重组，不编造经历、技能或数据
- 维护可编辑的事实母版，修改后可重新同步基础简历
- 支持 JD 文字、截图和文档解析，并提供岗位要求、匹配度、硬伤与投递策略分析
- 针对信息缺口发起动态追问，再由用户决定是否生成岗位定制版
- 支持模块级 AI 修改、修改建议预览、确认应用和撤销
- 提供事实审计、ATS/关键词检查、一页排版检查
- 支持中文简历照片、Word 和 PDF 导出
- 图片简历与 JD 截图使用本地 OCR，不依赖云端识别

## 技术栈

- 前端：Next.js、React、TypeScript
- 后端：FastAPI、Pydantic、OpenAI Python SDK（DeepSeek 兼容接口）
- 文档：python-docx、ReportLab、pypdf
- OCR：RapidOCR、ONNX Runtime、Pillow
- 测试：Pytest、Node.js smoke test

## 本地运行

### 1. 配置 Python 后端

```bash
python -m pip install -r requirements.txt
copy .env.example .env
```

在 `.env` 中填写：

```env
DEEPSEEK_API_KEY=你的密钥
DEEPSEEK_BASE_URL=https://api.deepseek.com
```

启动后端：

```bash
python -m uvicorn src.api.resume_api:app --host 127.0.0.1 --port 8000
```

### 2. 启动 Next.js 前端

```bash
cd web
pnpm install
pnpm dev
```

访问 `http://localhost:3000`。

## 验证

```bash
python -m pytest tests/test_resume.py -q
cd web
pnpm build
pnpm exec tsc --ignoreConfig lib/resume-sections.ts --target ES2022 --module commonjs --outDir .tmp-tests --skipLibCheck
node tools/test-resume-sections.cjs .tmp-tests/resume-sections.js
```

## 项目结构

```text
resume-planet/
├── src/
│   ├── api/resume_api.py     # FastAPI 接口
│   └── resume/               # 生成、审计、OCR、导出和草稿逻辑
├── web/                      # Next.js 前端
├── tests/test_resume.py      # 后端测试
├── tools/                    # 冒烟测试与导出验证工具
├── requirements.txt
└── .env.example
```

## 数据边界

系统可以对真实经历进行专业转译、能力提炼和顺序调整；未确认的经历、技能、头衔和
数据不得作为事实写入最终简历。需要补充的信息应通过追问获得，而不是由模型推测。
