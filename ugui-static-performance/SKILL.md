---
name: ugui-static-performance
description: 静态扫描 Unity UGUI prefab，通过 unity-prefab-parser MCP 生成节点与资源依赖文档，再推理图集、字体、材质、组件和潜在合批问题。适用于 UGUI 资源性能审查与优化报告，不提供运行帧实测 Draw Call。
---

# UGUI 静态性能分析

执行两个阶段：先生成可追溯的资源事实文档，再由当前模型推理优化。用户给出 prefab/目录即可开始；不要求启动 Unity。

## 扫描
1. 确认项目根目录、目标路径和输出目录。默认输出到 `<项目根目录>/Output/ugui-static-performance/<目标名>-<UTC时间>-<随机标识>/`，HTML 报告、report.json 与扫描证据放在同一运行目录。脚本自动创建父目录，每轮使用新目录避免覆盖；用户明确指定 --out 时遵从。扫描与报告不修改 prefab、材质或业务代码。
2. 阅读 [数据契约](references/data-contract.md)。使用下列脚本自动调用 MCP 并保留输出：
   `node scripts/scan.mjs --project <root> --target <prefab-or-directory> --server <unity-prefab-parser-mcp-directory>`
   本环境 Node 为 D:/Nodejs/node.exe，server 为 D:/WorkSpace/unity-prefab-parser-mcp。路径可覆盖；可选 `--out <new-output-dir>` 覆盖默认输出目录。不把项目示例硬编码为分析目标。
3. 脚本通过 SDK stdio 调用 init、browse、list、parse。若启动工具不可用，发现会话中的同名 MCP 工具并调用，保存原始结果；不要声称未实际调用的步骤已成功。权限限制走环境授权机制。
4. 检查 manifest.json 和 analysis-input.md 的完整性。脚本递归发现嵌套 prefab 并单独解析，但不声称已将 Variant/嵌套覆盖合成为最终实例。存在这些缺口时禁止把直接节点统计作为完整界面批次。
5. 对影响结论的缺口定向补查：以 GUID/fileID 核对原始文件，必要时经 MCP standard 解析依赖；读取材质、字体、Atlas packable 和平台配置。图集候选归属不是最终纹理页。不要把 Unknown 当作 Missing Script。不要直接重复执行全项目扫描。
6. 原始资源大字段仅保留在 raw；向模型提供 analysis-input.md、nodes.json、dependencies.json、findings.json 中相关条目。任何业务脚本补查须标为独立证据，不能把静态默认态推断成运行态。

## 推理与交付
先阅读 [用户提供的 UGUI 优化文档](references/ugui-optimization-source.txt) 与 [美术约束和实施方案](references/art-aware-optimization.md)。前者是用户提供的原则参考，不能替代具体资源证据。源文件为 D:/WorkSpace/UGUI性能优化整理.txt；可访问时检查是否更新并在本次报告记录来源，随 Skill 保存的副本用于源路径不可用时。不要在普通分析中自动修改 Skill 副本。
读取 [推理规则](references/reasoning.md)，根据事实生成 report.json，再运行：
`node scripts/validate-report.mjs --scan <output-dir> --report <report.json>`
校验通过后，阅读 [报告可读性规则](references/report-readability.md)，按 [图表内容模板](assets/report-template.md) 与 [HTML 页面骨架](assets/report-template.html) 输出 performance-report.html；最终链接 HTML 报告并说明未解决的缺口。report.json 保留为结构化审查数据，Markdown 仅在用户要求时另附。
每条优化建议定位完整节点路径及证据 ID，区分 CPU、GC、绘制分组、透明填充和内存。数量由脚本统计，模型解释其意义。
实际 Draw Call 始终为 null。仅在依赖、有效实例状态、纹理页与排序条件足够明确时讨论条件性目标，列公式及视觉代价；未验证重叠顺序时不称“保持视觉可实现”。
报告围绕 Draw Call、Overdraw、Rebuild 分别比较现有证据、保持表现的理论目标、差异、代价和适用条件。不要用一个维度下降代替综合收益；保留必要的字体、特效和交互表现。
用户要求复用已有数据时，跳过扫描阶段，仅读取已有产物重写报告，并声明快照与缺口；不因改排版或补充方案重新扫描资源。

## 结构修改建议与风险

新生成或重写 report.json 使用 schemaVersion: 2，并阅读
[布局、代码结构与风险](references/structure-and-risk.md)。
每项填写 layoutChange、codeChange、risks，按扫描结构提出具体修改及修改后的风险。
不适用时说明理由。旧报告兼容校验，补充方案不重复扫描。
仅优化工具时不扫描项目；分析不自动修改资源或业务代码。
