# V2.0.3 公共接口、依赖与质量复核

## 使用条件

适用于有显式编译项的 GameEx 工程。使用 [architecture_probe.py](../scripts/architecture_probe.py) 按需建立索引。先看 [工程验证](verification.md) 的支持范围。依赖本机 Windows Visual Studio Roslyn/csi.exe、对应 .NET Framework 引用程序集及 HintPath 中的已有 DLL。工具复用只读的配置预检，临时文件放在系统临时目录。可用 `--csi` 明确可信的 Visual Studio 脚本宿主。只运行 Skill 自带的 [Roslyn 读取脚本](../scripts/review_index.csx)，不执行游戏源码、目标工程的分析器或构建步骤。

所有命令在目标工程根运行，支持 `--root`。工具缺失、条件编译或项目格式不兼容时，回到 client_probe.py、实际源码与编译验证，说明证据缺口。调用现有接口仍要做目标主包 [绑定预检](ilruntime.md)。Roslyn 可解析不等于 ILRuntime 可用。

## 08 查复用点与实际调用方

```powershell
$toolsDir = Join-Path $HOME '.codex/skills/unity-client-dev/scripts'
$arch = Join-Path $toolsDir 'architecture_probe.py'
python -B -X utf8 $arch --member BindBtn RequestDraw
python -B -X utf8 $arch --owner UtilsUI --member BindBtn --json
python -B -X utf8 $arch --owner DataActivityBase --member RequestDraw --configuration Release
```

- 未知成员名先用 client_probe.py 的 `--find` 按业务词干定位。只传 `--member` 时按精确名称查非私有方法、属性、事件、字段及常量。用 `--owner` 指定所有者后可点名私有成员，`.ctor` 表示构造函数。默认列非私有成员。示例为 `python -B -X utf8 $arch --owner DataSign --member SignDays`。
- 使用 V2.0.3 新建 schema 2 语义快照。旧版本缺少成员签名和访问器信息，不能跨版本比较。分别查 missingCallers 和 addedCallers，新增接口及引用也会提示。属性取值、赋值及初始化按 .get、.set、.init 定位。分析 Update 中的属性分配时将使用者和声明类型同时放入 --owner。静态命中仍需排除 nameof、条件分支和实际未执行路径。
- 核对声明类型、重载、返回值、参数名、默认值与调用示例。当前引用数包括递归、转调、方法组等引用位置，既非独立业务调用方数，也非运行次数。JSON 的 callers 按位置保留原始记录。关注同类型封装背后的回调、清理、请求、释放和奖励展示。effects 只追踪已识别的调用与同类型转调，deferred 表示语法上位于匿名或局部函数内，需查明是否延迟执行。
- 例如 god2d_client 的 Transform 版 BindBtn 会转到 Button 版，检查 RemoveAllListeners 覆盖、点击音效和绑定对象。RequestDraw 在不同类型上使用不同契约，先确认接收者。若实际走 DataActivityBase 的弹奖路径，检查回调是否重复展示。继续用 [V1.2 生命周期工具](business-verification.md) 核对真实持有与清理方。
- 优先复用既有接口或业务层组合。公共实现涉及新增、修复、优化或调整时仍需两图审核。脚本不代表审批结论。

## 08 变更前后与设计对照

```powershell
$owners = @('UtilsUI', 'DataActivityBase')
$start = @(python -B -X utf8 $arch --owner @owners --quality --snapshot)
if ($LASTEXITCODE -eq 2) { throw '未建立语义快照，请核对输入与诊断' }
$start
$symbolsBefore = $start[-1]
# 完成适用的设计审核与授权、按范围实施后，使用同一组类型和配置。
python -B -X utf8 $arch --owner @owners --quality --compare $symbolsBefore --json
```

- 语义快照与 V1.1 的 Git 起点快照分开。记录项目路径、配置、所选类型、声明、摘要、引用和类型依赖，包含本地项目细节，任务结束后可清理。只读接口咨询无需快照。默认 Debug，发布复核以 Release 单独建基准。不要混用不同工作树、分支、主包或预处理宏的证据。
- 完整复核公共改动时不要限定 `--member`。同一方法签名下的声明变化包含默认值与形参名调整。移除或换签名时对照 previous、oldCallers 与 missingCallers，区分真实迁移、调用方改名、宏差异与未解析。源码位置变化本身不会引起调用计数差异。
- 依赖分析按类型进行，`--member` 仅过滤方法清单。新增直接边、引入环的路径、现有反向依赖分开呈现。公共目录到具体窗口、活动、入口或玩法的引用是待审候选，结合实际职责判断。可用 `--shared 类型名` 明确补充所选公共类型。
- 已有设计明确限定某类型可直接依赖哪些工程内类型时，把**已核对**的依赖整理成 JSON，传入 `--design 文件路径`。格式为完整类型名到完整类型名数组，如 `{"Demo.Counter":["Demo.IClock"]}`。只比较列出的源类型，空数组表示该类型不允许直接依赖其他项目类型。设计允许但未观察到的边仅提示。没有设计依据时不自行编造允许清单，不将空结果解释为人工审核通过。
- 索引包含可解析的源码类型和成员引用，可能包含 nameof 等编译期引用。外部程序集内部实现、动态分发的真实接收者、反射、序列化回调和资源路径另查。单环只给一条返回路径。诊断有错或存在同名无法定位的引用时，不得宣称调用方覆盖完整。

## 09 质量与性能

```powershell
python -B -X utf8 $arch --owner UIGiftBoxWin GiftBoxPresentation --member OnUpdate AddRewards --quality
```

[质量检查](../scripts/quality_review.py) 作用于所选类型的全部方法。将窗口与其协作者一起选入才能传播调用上下文。按以下顺序核实。

1. 先复核行为、依赖、兼容性与改名风险。检查疑似序列化字段、消失的旧字段、协议键、反射和 Prefab 引用。公开字段未必实际序列化，不自动改名。
2. 区分循环体、Update 或 Tick 入口、调用链、回调与其他性能线索。查真实频率、列表大小、首次与重开行为、缓存和资源释放。语法上的循环不等于每帧执行，new 或 LINQ 命中也不能直接换算分配量。生命周期风险另用 lifecycle_probe.py 检查。
3. 按 [C# 规范](csharp-style.md) 单列手写类说明、关键方法说明、命名和历史项。规则覆盖常见声明，检查邻接注释，不证明语义准确。按实际 diff、目录 .editorconfig、协议与框架例外复核。禁止批量修正历史风格。
4. 有 UGUI 性能需求时按 ugui-static-performance 的流程从真实 Prefab 取证。资源缺失、绑定或引用审查按 unity-resource-audit 处理，先明确目标和 local/global 范围。specialists 只给建议和来源行，不擅自启动扫描。工具升级本身不构成项目资源审计任务。

命令退出 0 表示未触发架构关注项，1 表示发现诊断、未解析引用、旧接口或调用变化、设计外依赖、新环或需核对的反向依赖，2 表示无法完成。质量线索不改变退出码。控制台用 `--limit` 限制每组展示数，完整证据用 `--json`。

## 同条件性能对比

```powershell
$compare = Join-Path $toolsDir 'perf_compare.py'
python -B -X utf8 $compare --template
# 准备好两组真实采集记录后执行。路径使用实际记录所在位置。
python -B -X utf8 $compare --before $beforeCapture --after $afterCapture --json
```

[perf_compare.py](../scripts/perf_compare.py) 读取本地 JSON 记录，不接管 Unity 或伪造 Profiler 数据。缺少实际记录时明确“性能未测”。记录要求如下。

- build 写每版实际标识，evidence 指向可复查的原始记录。conditions 的所有字段均填非空字符串。使用同一设备、系统、平台、Unity 版本、运行模式、构建模式、分辨率、画质、帧率上限、场景、操作、数据集、采集窗口与分析设置。任一条件不一致停止比较。
- 奖励列表可用固定奖励顺序与数量，记录首次进入和同一会话内关闭重开。明确起止标记、缓存状态、采样时长与 Profiler 设置。first 和 repeat 各为多次独立操作记录数组，未采集阶段填 null。每次可填 open_ms、逐帧 frame_ms 数组、窗口总分配 gc_bytes、创建次数 instances、内存峰值 peak_memory_bytes、同一取样口径的实测 draw_calls。未测字段填 null 或整组省略，禁止填零代替缺测。
- 每次采集按最近秩求 P95 帧时，各指标按操作取中位数。差值为后减前，百分比以改前值为分母，基线为零时不算百分比。对照样本数、波动和开销权衡，不能用静态节点数替代实测 Draw Call。退出 0 表示有可比较数据，1 表示没有配对指标，2 表示输入无效或条件不匹配。
