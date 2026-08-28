const assert = require("node:assert/strict");
const path = require("node:path");
const sections = require(path.resolve(process.cwd(), process.argv[2]));

const original = `# 小林

13800000000

## 核心优势

- 优势 A

## 项目经历

**履历星球｜产品设计与开发｜2026**

- 完成简历工作台

**趋势 Agent｜开发者｜2026**

- 完成趋势分析`;

assert.deepEqual(
  sections.parseResumeSections(original).sections.map((item) => item.title),
  ["核心优势", "项目经历"],
);

const entries = sections.parseResumeEntries(
  sections.parseResumeSections(original).sections[1].body,
);
assert.equal(entries.length, 2);
assert.equal(sections.resumeEntryFields(entries[0]).title, "履历星球｜产品设计与开发｜2026");

const moved = sections.moveResumeEntry(original, 1, 0, 1);
assert.equal(
  sections.resumeEntryFields(
    sections.parseResumeEntries(sections.parseResumeSections(moved).sections[1].body)[0],
  ).title,
  "趋势 Agent｜开发者｜2026",
);

const edited = sections.updateResumeEntry(
  moved,
  1,
  0,
  sections.composeResumeEntry("趋势 Agent｜独立开发｜2026", "- 完成趋势分析与知识检索"),
);
assert.match(edited, /趋势 Agent｜独立开发｜2026/);
assert.match(edited, /完成趋势分析与知识检索/);

const removed = sections.removeResumeEntry(edited, 1, 0);
assert.ok(removed.entry);
assert.equal(
  sections.parseResumeEntries(sections.parseResumeSections(removed.resume).sections[1].body).length,
  1,
);
const restored = sections.insertResumeEntry(removed.resume, 1, 0, removed.entry);
assert.equal(
  sections.parseResumeEntries(sections.parseResumeSections(restored).sections[1].body).length,
  2,
);

const added = sections.appendResumeEntry(
  restored,
  1,
  sections.createResumeEntry("新项目｜负责人｜2026", "完成需求拆解\n交付可用原型"),
);
assert.match(added, /\*\*新项目｜负责人｜2026\*\*/);
assert.match(added, /- 完成需求拆解\n- 交付可用原型/);

const conservative = "负责账号运营并持续优化内容方向。\n- 产出多条内容";
assert.deepEqual(sections.parseResumeEntries(conservative), [conservative]);
assert.equal(sections.removeResumeEntry(`## 工作经历\n\n${conservative}`, 0, 0).entry, null);
assert.equal(sections.isEntrySection("项目经历"), true);
assert.equal(sections.isEntrySection("专业技能"), false);

const originalProject = sections.parseResumeEntries(sections.parseResumeSections(original).sections[1].body)[0];
const reorderedSections = sections.moveResumeSection(original, 1, -1);
const replacedAfterReorder = sections.replaceResumeFragment(
  reorderedSections,
  {kind: "entry", sectionTitle: "项目经历", originalText: originalProject},
  "**履历星球｜产品设计与开发｜2026**\n\n- 独立完成简历工作台并交付可用版本",
);
assert.equal(replacedAfterReorder.status, "replaced");
assert.match(replacedAfterReorder.resume, /独立完成简历工作台并交付可用版本/);

const unchangedFragment = sections.replaceResumeFragment(
  original,
  {kind: "entry", sectionTitle: "项目经历", originalText: originalProject},
  originalProject,
);
assert.equal(unchangedFragment.status, "unchanged");

const staleFragment = sections.replaceResumeFragment(
  original.replace("完成简历工作台", "完成简历产品"),
  {kind: "entry", sectionTitle: "项目经历", originalText: originalProject},
  "新表达",
);
assert.equal(staleFragment.status, "not_found");

console.log("resume section and multi-entry regression passed");
