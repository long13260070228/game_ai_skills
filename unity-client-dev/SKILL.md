---
name: unity-client-dev
description: 本地 Unity 工程所有代码实现任务必须使用本 Skill。首次开发自动补装缺失的 Unity 专项 Skill、OpenSpec CLI 和核心 Skill，检查 MCP 及工程接入情况。适用于 newproject_client、ff3d_client、god2d_client 和其他 Unity 工程的新功能、Bug 修复、优化、重构、代码片段、补丁和测试。Unity 需求采用已有 OpenSpec 工作流时，配合探索、提案、实施、续做、验收及归档。热更编码前优先核查 ILRuntime 注册、委托、泛型与跨域适配，避免引入未确认的绑定依赖。实施前核对设计审核与主工程、ILRuntime、MotionFramework 手动授权，交付前自审验证。也用于只读接口查询和代码审查。
---

# Unity 客户端业务开发与复核 · V2.2.1

在目标工程内完成需求。将用户给出的设计、现有模块及协议作为依据，区分业务要求、当前实现和改进建议。下文路径除特别标注外均相对工程根。

**热更编码前优先检查 ILRuntime。** 涉及 ILRuntime 的设计、实现、代码片段和评审，先读 [ILRuntime 热更绑定预检](references/ilruntime.md)。先查目标主包可用的注册和精确签名，再决定调用方式。缺少必要注册或无法确认时，不写入该依赖。优先改用已确认的等价实现。没有替代方案时，暂停受影响部分，列出缺口并按第 1、6 项处理，禁止自行补注册或生成绑定。

## 首次使用与工程标记

1. 先读已有项目指令。从工作目录或指定路径向上定位同时含 `Assets/` 和 `ProjectSettings/ProjectVersion.txt` 的最近工程。多工程时用 `--root` 指定本次目标，参考工程保持只读。
2. **每个会话首次在该工程开发时，自动检查并补齐缺失项，即使工程已有标记。** 调用 [工程入口](scripts/ensure_project.py)，按任务只选下列一种模式。只读检查后转入开发时补做安装检查。同一工程与环境未变时复用结果，切换工程或环境变化后重查。非默认安装位置使用本 SKILL.md 同级的 scripts 目录。

```powershell
$skillDir = Join-Path $HOME '.codex/skills/unity-client-dev'
# 开发或用户要求补装时使用
python -B -X utf8 "$skillDir/scripts/ensure_project.py" --root . --install-missing
# 仅查询、评审、方案讨论或用户要求只检查时使用
python -B -X utf8 "$skillDir/scripts/ensure_project.py" --root . --check
```

3. **补装范围。** [安装脚本](scripts/dependency_install.py) 先查工程级和用户级目录。仅补缺失项到 `$CODEX_HOME/skills`（默认 `~/.codex/skills`），已有目录保留。通过 Git 和 Codex 的 skill-installer 从 [touchatoms/game_ai_skills 的 main 分支](https://github.com/touchatoms/game_ai_skills/tree/main) 分别获取 `ugui-static-performance`、`unity-prefab-parser-mcp` 和 `game_ai_unity_resource_audit/unity-resource-audit`。按内层目录名校验 SKILL.md。远端尚未发布、权限不足或安装失败时报告具体路径，继续其他项，不切换到未经指定的仓库。
4. **OpenSpec。** 系统未找到 CLI 且 npm 全局目录也无该包时，使用 `npm install -g @fission-ai/openspec@1.3.1` 匹配现有 1.x 流程。已有版本不升级、不降级。缺少[四个核心 Skill](references/openspec.md) 时，仅在临时目录运行 `openspec init --tools codex --profile core` 并复制缺项。保留目标工程原状，不对它运行 init 或 update。可选的 `openspec-continue-change`、`openspec-sync-specs` 只报告。缺少 npm、Git、Python 或安装器时说明对应影响和补齐建议，参考 [OpenSpec 官方说明](https://github.com/Fission-AI/OpenSpec#quick-start)。
5. **复查和汇报。** [本地检查](scripts/dependency_check.py) 区分安装文件、CLI 版本与工程 `openspec/changes` 目录。对照会话 Skill 清单，刚安装的 Skill 提示下一轮核对加载。通过会话工具发现核对 `unity-prefab-parser` 的 `init_unity_project`、`browse_unity_project`、`list_unity_assets`、`parse_unity_file` 四个接口。配置存在、接口可见、调用成功分别说明。简报补装结果和剩余缺项，继续不依赖缺项的工作。
   - **MCP 服务源码**来自 [luckynee/unity-prefab-parser-mcp](https://github.com/luckynee/unity-prefab-parser-mcp.git)。第 3 项的同名 Skill 提供使用指引。缺少服务或构建入口时，给出该源码地址，按[服务安装与复查](references/business-verification.md#unity-prefab-parser-mcp)协助处理。`--check` 和 `--install-missing` 均不自行拉取服务源码、改写 MCP 配置或扫描资源。
6. **工程标记。** `--check` 不安装、不写入。只登记规范或明确禁止安装但允许写工程时，省略两项模式参数。可写模式保留原文，只补缺少的 `MARKER`、`RULE` 和 `ILR_RULE`。目标为根目录非空的 `AGENTS.override.md`，否则为 `AGENTS.md`。退出码仅反映标记状态，0 为完整，1 为待补齐，2 为定位或读写异常。无 Python 时手动核对，允许时按脚本补标。无法定位时不在其他目录写入。检查和标记不授予权限，始终执行六项规范。

## 所有代码改动必须遵循本规范

凡涉及代码实现，包括直接在回复中给出本工程可用的实现代码、生成补丁、增加、修改、移动或删除代码，都必须在编写前使用本 Skill。覆盖 Unity 主工程、GameEx 热更层、公共组件、编辑器工具、构建脚本及测试代码。改动大小、紧急程度、用户是否点名 Skill 都不影响适用性。通过 OpenSpec 或其他工作流进入实现阶段时，同样执行本规范。

按下列六项依次分析方案。**动手写代码前，先核对第 1 项授权和第 6 项设计审核。** 两项分别判断，命中两项就必须同时满足。待确认时只做调研、方案、图纸和验证计划，明确列出待审核或待授权内容，暂停相关实现。

## 六项开发规范

1. **核心逻辑写入热更工程。** 核心业务、状态和交互逻辑写在 `Game/Scripts`，复用现有接口。需要在 Unity 主工程、ILRuntime 或 MotionFramework 新增接口或做任何调整时，先同步原因、改动范围、影响与替代方案，取得对应范围的明确手动授权后方可实施。调用现有接口与修改其实现分开判断。
2. **统一管理窗口与活动数据。** 所有功能和活动弹窗都走框架窗口管理，直接或间接继承 `WindowBase`。活动窗用 `WindowActivityBase<T>`，新活动数据继承 `DataActivityBase`，由 `DataManager` 统一管理。按 [活动边界](references/business.md) 处理跨天刷新、到期关闭、入口图标消失、红点、排队弹窗和迟到回包。
3. **设计可复用接口。** 每个新需求先检索 [公共组件和接口](references/components.md)，识别可独立复用的能力，说明接口、调用方、依赖和生命周期。适合共享的实现纳入现有公共组件库，业务特有规则留在所属模块。新增或调整公共能力按第 6 项执行。
4. **补齐说明注释。** 本次新增或修改的每个手写类和其中的关键方法都要有准确的说明注释。类说明职责与使用边界，方法说明意图、关键约束及副作用，变更行为时同步更新。具体写法见 [C# 编写与命名规范](references/csharp-style.md)。
5. **优先简洁、美观、易识别、易理解。** 用清楚的领域命名、统一排版和直接的控制流表达设计。拆分混杂职责，减少嵌套、重复逻辑和无实际用途的封装。让调用者能从接口识别数据来源、业务动作和结果。
6. **设计先行，人工审核通过后再编码。** 新功能、原有功能需求重大变更、框架层变动、公共组件或公共库的新增、优化和变更，均须依据本次需求新绘或更新**设计框架结构图**和**设计类图**。按 [设计、审核与手动授权](references/design-review.md) 提交两图并等待审核人员明确通过，随后按获批设计实施。范围或设计发生实质变化时，更新两图并重新审核受影响部分。

## 执行顺序

**复用现有 OpenSpec 工作流。** 用户点名 OpenSpec、使用 /opsx 命令、指定变更或当前需求明确属于已有变更时，先按 [OpenSpec 接入](references/openspec.md) 使用对应原生技能。已有 OpenSpec 的工程开展新需求分步研发时沿用其提案与实施流程。由 OpenSpec 管理需求、设计、规格、任务勾选和归档，客户端检查按阶段接入，不重复建计划或进度表。仅因存在一个活动变更不能把无关修复并入其中。普通局部修复、查询和评审沿用原入口。

实施或续做前重新读取原生 apply 上下文，逐项核实第 1、6 项及目标包证据。文档齐备、任务完成、客户端验证和发布条件分别汇报。仅查询进度时不创建、勾选或归档变更。

GameEx 实施任务按 [任务起点、范围与隔离编译](references/verification.md) 执行。首次写入前记录工作区起点，按拟改文件检查第 1、6 项。交付前用同一快照对比实际范围与新增编译差异，具备条件时隔离验证 Debug 和 Release。脚本只提供证据，不能授予权限。只读咨询不创建任务快照。非 Git 或不支持的工程用实际 diff 和项目验证方式代替，说明覆盖限制。

- **调研与设计**。明确目标、现有契约、复用点、实现层和影响范围。先列出将新增或改变的跨域签名，按 [绑定预检](references/ilruntime.md) 确认支持。判断是否触发第 1、6 项。需要审核时本阶段交付设计和待确认事项。
- **实施**。适用的审核和授权均满足后再开始。涉及 C# 先读 [C# 编写与命名规范](references/csharp-style.md)，其他语言按对应目录的语言规范执行。实施中发现新增受限范围，先暂停相关部分并重新判断。
- **自审与验证**。按 [复核与验证](references/review.md) 对照需求和已批准设计检查实际改动。按最终 diff 复查新增跨域依赖，区分静态证据、编译和目标 ILRuntime 实测，说明未覆盖项。

只读查询、方案讨论和代码评审不修改实现。纯文档、纯美术和独立资源审计无需执行代码改动流程。若排查转入修复，先判断上述适用条件。

## 确定范围

- 开发、修复、优化和重构均只做满足目标所需的改动。评审先报能复现或能从代码证明的问题，附文件行号、触发条件、影响和修复建议。
- Unity 根目录确定后，再检查 `Game/GameEx_Project.csproj` 和 `Game/Scripts/Main.cs` 识别 GameEx 框架。其他 Unity 工程按真实程序集、热更边界、基类和管理器映射六项要求，不凭空新建 GameEx 目录或调用不存在的接口。没有热更层且需要改主工程时，先按第 1 项同步并取得手动授权。
- 先看适用的项目指令、Git 状态、目标目录的 .editorconfig，以及已有且相关的 openspec 设计、任务、协议或 UI 契约。按实际影响判断审批要求，不能仅按改动行数判断。
- 从入口或业务词干反查实际调用链。优先在同项目找一个已纳入编译、交互和数据来源相近的模块。遇到移植、同名模块、找不到范例或要选择编译方式时读 [工程差异及范例](references/projects.md)。当前分支的定义与真实调用优先。
- 先从代码、配置及已有契约补齐信息。仍缺正式接口号、数据含义、关键资源绑定或验收规则时，明确缺口并推进独立部分。避免编造接口、节点、服务端结果或静默成功的占位逻辑。

## 按任务查阅

涉及多版本主包、热更产物兼容或签到、领奖、玩法重连回归时，按 [主包兼容与业务回归](references/release.md) 核对 fullReview 与新增签名、调用位置。区分声明、原件、隔离片段、仅填报、Play Mode 和目标包实测。增量为空不抵消全量阻断。按运行批次与构建核对实际记录，缺失证据时保留未知或未运行，不能据此放行。

GameEx 查询公共能力、调整共享实现、重构、评估性能或复核 C# 质量时，按 [接口、架构与性能复核](references/architecture.md) 选择 Roslyn 查询及增量对照。公共变更实施前保存所选类型的语义快照，实施后核对方法、属性、事件、常量、调用方增减和实际依赖。分开说明行为风险、性能证据、序列化改名风险与风格建议。无真实采集时标注性能未测。

涉及活动、领奖、异步回调、资源清理或 UI 绑定时，按 [业务复核](references/business-verification.md) 选择对应只读工具，调研时核对原实现，交付时复查实际受影响类。活动任务生成验收矩阵。涉及 Prefab 时结合真实加载路径、现有解析工具和序列化证据。将工具线索、已确认问题、实际运行结果分开说明。

| 任务 | 定位与决策 |
| --- | --- |
| ILRuntime 热更、跨域回调或运行时报错 | 先读 [绑定预检](references/ilruntime.md)，用 [只读查询脚本](scripts/ilr_probe.py) 查精确重载、泛型和注册线索 |
| 编写、修改或复核 C# | 按 [C# 编写与命名规范](references/csharp-style.md) 检查命名、格式、接口用法和改名风险 |
| 接入功能、定位逻辑或处理协议 | 读 [业务接入](references/business.md)，追踪入口、状态归属、消息分发、回包、失败和重登 |
| UI、热更行为、工具或通用组件 | 读 [组件与公共接口](references/components.md)，核对定义、参数、调用样例和清理责任 |
| 修改后自审或只读审查 | 读 [复核与验证](references/review.md)，按变更范围选检查项 |
| GameEx 编码前和交付前 | 读 [工程验证流程](references/verification.md)，快照、范围、增量和隔离编译 |
| 用户想了解怎样提需求 | 见 [调用示例](references/prompts.md)。用户可以直接描述业务，无需填表 |

## 快速定位

`scripts/client_probe.py` 仅适用于 GameEx 热更工程，是独立的只读 Python 3 工具。以下命令在工程根运行，如安装位置不同，将 `$skillDir` 指向本 SKILL.md 所在目录。可用 `--root` 指定工程根或子目录。

```powershell
$skillDir = Join-Path $HOME '.codex/skills/unity-client-dev'
python -X utf8 "$skillDir/scripts/client_probe.py" --find UISignWin SignBtn BindBtn --limit 6
python -X utf8 "$skillDir/scripts/client_probe.py" --check Game/Scripts/Window/Windows/UISignWin.cs
```

`--find` 按字面词干检索 Game/Scripts，列出候选声明和每个文件的一处引用。用方法名查定义，用功能词干查注册，再打开实际源码核对重载和副作用。无结果时用 `rg -n -F` 查 Assets/Scripts、Assets/ILR、插件、配置或 prefab。`--check` 无路径时比较全量显式 Compile 项，返回 0 表示所选路径一致，1 表示有差异，2 表示输入或工程结构不支持。它不执行编译，也不验证运行时绑定。

## 实施和交付

1. 按任务追踪“谁触发、谁拥有状态、谁更新显示、谁释放”。选择已有封装前确认前置条件和副作用。已有业务入口能完成的工作直接调用，新增公共抽象需有实际复用需求。
2. C# 以当前工程契约和生效的 .editorconfig 为准，参考 Google C# 指南。新类型、方法、公开成员和常量字段默认用 `PascalCase`，非公开字段与属性用 `_camelCase`，参数和局部变量用 `camelCase`。保留框架命名、协议键和序列化绑定，遵循四空格缩进和换行花括号。
3. 新建、移动、删除热更 C# 文件时同步维护 `Game/GameEx_Project.csproj` 的显式引用。涉及主工程、生成绑定或框架调整时核对第 1、6 项，验证时也要检查构建写入位置。
4. 对本次 diff 做针对性检查。答复说明实现或结论、关键文件、复用接口、已执行验证及未覆盖项。有外部依赖时指出具体待联调字段或操作。简单查询直接给调用位置与用法。
