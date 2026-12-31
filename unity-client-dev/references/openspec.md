# 在现有 OpenSpec 流程中做 Unity 客户端研发

OpenSpec 保存变更、文档和任务进度。unity-client-dev 提供工程检查、设计审核判断和验证证据。不要为同一需求另建任务清单、进度文件或自定义状态机。已有变更优先复用，保留用户原有描述、任务编号和勾选。按项目 openspec/config.yaml 的语言、模板与约束工作。

## 选择入口

优先读取目标工程 .codex/skills 下对应技能的 SKILL.md，缺失时用同名用户技能。按用户请求使用当前阶段，已有原生技能在运行时直接补入该阶段的客户端检查，避免重复调用。

| 用户意图 | 原生入口 | 客户端接入点 |
|---|---|---|
| 讨论、找原因、评估可行性 | /opsx:explore · $openspec-explore | 查工程、复用、主包与风险，只做分析。用户要求记录时才更新相应材料 |
| 新需求提案、拆分实施步骤 | /opsx:propose · $openspec-propose | 按 schema 依赖顺序写原生材料，纳入业务目标、两图、范围和验收 |
| 开始或继续实施 | /opsx:apply · $openspec-apply-change | 读完整上下文，先核实实施条件，逐项实施、验证并更新原任务 |
| 核对进度、仅验收 | 原生 list、status、instructions apply、validate | 只读对照任务、差异和实际证据，不改任务状态 |
| 明确要求归档 | /opsx:archive · $openspec-archive-change | 核对任务、验收缺口和增量规格，按原技能完成选择、确认、同步与归档 |

先识别当前工作是否属于 OpenSpec。已有明确变更名直接用它。明确要续做但未提供名称时按原生实施技能选取，多个候选有歧义时请用户选择。归档遵循归档技能的明确选择要求。无关变更不能因为是唯一活动项就被自动选中。按[首次使用流程](../SKILL.md)补装本机 CLI 和核心 Skill，目标工程未接入时不自动初始化或更新工程。

## 查询原生状态

可直接使用原生 CLI。也可用 [只读查询脚本](../scripts/openspec_probe.py) 合并结果。已从 CLI 取得等价信息时无需重复运行。以下命令从项目根运行，将 $change 设为已选变更名。

~~~powershell
$probe = "$HOME/.codex/skills/unity-client-dev/scripts/openspec_probe.py"
python -B -X utf8 $probe
python -B -X utf8 $probe --change $change --validate --json
~~~

不传 --change 仅列出活动变更。传入时查询 status 与 instructions apply，--validate 追加严格校验，--root 可指定工程或子目录。JSON 保留原生 status、apply 及可选 validation。返回 0 表示查询成功且未遇到原生阻塞或本次规格校验失败，1 表示 blocked 或严格校验失败，2 表示命令、输入或环境异常。clientReview 为 not_evaluated，不能用返回值批准实施。原生 CLI 版本不兼容时读取其原始结果，说明缺失项。不能执行 CLI 时可只读核对已有文档，不推测状态或制造勾选。

## 提案和设计

按 openspec status --change 与 openspec instructions 提供的 applyRequires、依赖和模板创建或更新原文档。缺少某项原生材料时按当前 schema 补入合适的文档。以 spec-driven 为例。

- proposal 明确业务问题、用户可见结果、边界、复用对象和受影响模块。区分联调依赖与客户端可独立交付内容。
- specs 将需求写成可观察的场景。涉及签到时可分别覆盖仅入口、入口与窗口共存、跨天关闭、旧回包和失败重连。使用 schema 要求的英文标题和关键词，描述按工程语言要求填写。
- design 命中第 6 项时在此更新或链接本次 [两张图与评审说明](design-review.md)。分别列出第 1 项授权、第 6 项审核和 [ILRuntime 绑定依据](ilruntime.md)。记录已有事实，不以文档存在、图形语法或任务勾选判定人工通过。
- tasks 直接使用原生复选框，按可交付业务结果分批，写清每项解决的问题、范围、依赖和验证方式。独立的服务端联调与真机验收可拆成单独任务。避免把全部实现合成一个复选框，也不为每次工具调用创建任务。

## 实施、续做与验收

1. 每次续做重新读取 status 和 instructions apply 的实际 contextFiles 全部文件、任务与 instruction。以当前 schema 为准，不假设固定文件名。文档 isComplete 只描述材料完成情况。blocked 时定位缺少材料，ready 时取与用户范围及依赖相符的未完成项，all_done 时进入验收说明，不自动归档。
2. 按任务描述和所属章节确认本次业务目标，不能用已完成数量推算下一项。核对当前分支、HEAD、已有改动与上次证据。任务重排后重新匹配文本，不依赖临时序号。批准范围未变可沿用真实确认。命中第 1 或第 6 项却无对应确认时只做调研与设计。发现扩围时先更新原设计及受影响任务，重新核实相应确认。
3. 进入代码实施前按 [验证流程](verification.md) 建立或核实工程起点，包含当次要勾选的任务文件。对本次拟改文件核对范围。旧基线失效时说明未覆盖的既有改动。命中公共接口时保留 [Roslyn 语义基线](architecture.md)，按需补 [业务、生命周期和 Prefab 检查](business-verification.md)。
4. 根据原生任务逐项完成。达到该任务写明的验收条件后，立即只更新对应复选框，保留其他改动。完成前重读文件，防止并发修改或重排。任务要求联调但仅通过编译时保持未完成。已独立列出的运行验收不妨碍完成符合条件的实现任务。验证输出沿用现有证据位置，按变更名和任务文本说明关联。
5. 结束或暂停时重新查询原生进度。对照 specs 的场景、实际 diff、适用的隔离编译和 [目标主包与业务回归](release.md)。执行 openspec validate <变更名> --type change --strict --no-interactive。简报已完成业务、当前进度、未验证场景、阻塞原因和可继续的原任务。规格校验不代替客户端测试，任务全勾选不代表可发布。
6. 只有用户明确要求归档时才切换归档技能。将未完成材料、未验收任务、规格同步差异与可选操作如实展示。沿用原生归档和确认方式，不额外创建归档目录或副本。
