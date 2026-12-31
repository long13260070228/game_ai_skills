# V1.2 活动、异步与 UI 复核

针对已有 GameEx 实现选择检查。调研阶段先定位已编译的同类模块，实施后对最终受影响的类再查一次。新功能尚未落地时，设计采用 [活动边界](business.md) 与实际协议推演。原有设计审核、手动授权、ILRuntime 绑定预检和 [增量复核](verification.md) 仍分别执行。

三个命令都在目标 Unity 根运行，支持 `--root`、`--json`。0 表示已检查部分未输出待核或风险项，1 表示有待核、静态风险或契约不符，2 表示参数、声明或工程结构无法解析。读输出中的证据、行号和边界。命令不会改源码、重建资源缓存、发请求或运行游戏。

## 05 活动与跨天

```powershell
$toolsDir = Join-Path $HOME '.codex/skills/unity-client-dev/scripts'
python -B -X utf8 "$toolsDir/activity_probe.py" --window UISignWin --entry SignBtn --matrix
python -B -X utf8 "$toolsDir/activity_probe.py" --window UILingxiaoPavilionWin --entry LingxiaoPavilionBoardEntry --also LingxiaoPavilionView --matrix
```

[activity_probe.py](../scripts/activity_probe.py) 根据窗口泛型反查数据，可用 `--data` 核对预期类型。每个大厅、场内、合集入口各传一次 `--entry`，对子视图或额外所有者使用 `--also`。窗口、入口和数据已包含在生命周期复核中。

1. 从窗口取数、ResponseKey、DataManager 实例和注册核实归属。服务器键和活动开关键分别核对。沿 SocketRequestApp 的成功与更新开关追到数据分发、业务回调，再查 DataBase 的全量、增量及广播约定。业务回调过滤可能晚于数据写入。
2. 区分状态请求发起、NextDay 发送、状态回包、活动详情和红点请求。确认真正订阅的处理程序与继承路径。无直接 NextDay 订阅时检查 OnUpdate、计时器、外部调度和重连恢复，不能仅凭基类有 OnNextDay 推断已接入。
3. 多处请求是静态候选。按账号、期次、操作、activeName、tab、发起时点和窗口实例对照实际日志。检查在途直接返回是否导致调用方等不到回调，以及入口直发是否绕过数据层。状态、详情和红点分别计数。
4. `--matrix` 生成七个未执行场景。按活动协议增减结算期、场内独立弹窗队列、补领等条件。真实验收逐条补充设备、主包、热更版本、起始状态、操作、观察记录与结论。没有运行的项目保留“未运行”。

## 06 请求、领奖与生命周期

V2.0.3 起，活动、生命周期和 UI 检查默认使用 GameEx Debug 显式宏，另用 --configuration Release 对照。清理调用遇到同名重载时查 Roslyn 符号，不能定位时不把其他重载的释放当作已配对。匿名事件订阅需核对保存的委托实例。锁候选须有提前返回及后续赋值，另查请求前复位、按钮禁用、请求归属与异常路径。该规则不证明所有分支的防重都正确。

```powershell
python -B -X utf8 "$toolsDir/lifecycle_probe.py" --owner UISignWin SignBtn
python -B -X utf8 "$toolsDir/lifecycle_probe.py" --owner UIThreeDayGiftWin --data DataThreeDayGift
python -B -X utf8 "$toolsDir/lifecycle_probe.py" --owner UILingxiaoPavilionWin LingxiaoPavilionView
```

[lifecycle_probe.py](../scripts/lifecycle_probe.py) 从已编译所有者及可追踪基类取证。多个窗口拥有不同奖励接口时分开运行，`--data` 仅用于指定实际 RequestDraw 接收者。

| 报告线索 | 还需确认 |
| --- | --- |
| 请求锁、直发领奖、Safe 或 Unsafe 回包 | 按每个操作单独检查，区分按钮禁用、共享锁、服务端防重。连点、超时、失败重试、旧实例销毁、重复推送时检查解锁责任。Safe 回调可能被跳过，Unsafe 数据回调可能与 UI 无关 |
| 框架已弹奖、回调再次展示 | 核实真实重载、成功条件、关闭回调和同一笔奖励。数据入账和展示分别验证，核对服务端结果 |
| 命名监听、定时器、Tween、加载句柄、RunAction | 核实同一对象与委托、同一 ID 或句柄。查 OnDisable、OnDestroy、Dispose 的执行条件及宿主是否调用子视图清理。核对自动释放、池化复用、失败释放和所有权转移 |
| 仅发现其他清理位置、重绑、匿名回调 | 对照基类与重写方法，确认 base 调用、RemoveAllListeners 副作用、重新启用后的配对。重复打开关闭和场景切换后记录活跃监听与任务数量 |

[csharp_scan.py](../scripts/csharp_scan.py) 读取显式 Compile 项，采用文本和括号定位、短类型名、方法名和有限的调用追踪。遇到重名、partial、重载、复杂泛型、条件编译、反射、动态分发或链式封装，需回到源码核实。证据只表明找到相应位置。缺少证据时明确复现条件，不能推断问题必现。

## 07 UI 与 Prefab

### Unity Prefab Parser MCP

服务 `unity-prefab-parser` 使用 [luckynee/unity-prefab-parser-mcp 源码](https://github.com/luckynee/unity-prefab-parser-mcp.git)。`unity-prefab-parser-mcp` Skill 的安装来源见[首次使用流程](../SKILL.md)。两者独立检查，不能把服务仓库作为 Skill 目录安装。

1. 优先复用已有配置和可用的服务目录。接口不可见时先核对服务是否启用、Node 路径、`dist/index.js` 和会话加载状态。已禁用或限制接口时保留原设置。已有远程服务时无需为会话调用重复安装。
2. 需要安装服务时，在 Unity 工程和 Skill 目录之外选择独立位置。按仓库的 `package.json` 核对 Node 版本。仅在源码缺失时使用 `git clone https://github.com/luckynee/unity-prefab-parser-mcp.git`。进入源码目录，按 README 执行 `npm install`、`npm run build`，确认生成 `dist/index.js`。任一步失败都先报告，不登记无效入口。
3. 对尚未注册的本地服务，可用 `codex mcp add unity-prefab-parser -- node "<dist/index.js 的绝对路径>"` 登记，替换为实际路径。重载后核对四个接口。UGUI 性能和资源审查脚本的 `--server` 传源码根目录，不能传入口文件。只做环境检查时不运行初始化或扫描。

### UI 绑定复核

先从真实开窗、菜单配置或资源路由定位 prefab。可用时按 unity-prefab-parser-mcp 的流程浏览目录、列出资源并 parse_unity_file。以 compact 看结构，必要时检查 standard 和原始序列化字段。缓存缺失或陈旧时核实项目与 .meta，遵守只读范围。不得仅凭 MCP 输出省略的默认值或 Unknown 断言节点缺失。

```powershell
python -B -X utf8 "$toolsDir/ui_probe.py" --owner UISignWin
python -B -X utf8 "$toolsDir/ui_probe.py" --owner SignBtn --prefab Assets/Res/Prefab/MenuBtn/SignBtn.prefab --check '.::ILR=SignBtn'
python -B -X utf8 "$toolsDir/ui_probe.py" --prefab Assets/Res/Prefab/Sign/UISignWin.prefab --check 'UIWindow/TodaySign/CoinCont{0..5}/ImageIcon::Image'
python -B -X utf8 "$toolsDir/ui_probe.py" --owner LingxiaoPavilionView --prefab Assets/PackageRes/LingwuWorld/lingxiaoPavilion/UILingxiaoPavilionWin.prefab --anchor 'root.transform=.' --anchor '_window=UIWindow'
```

- [ui_probe.py](../scripts/ui_probe.py) 从显式编译文件查找直接 OpenWindow 调用和 PrefabPath 常量。追踪字面 Find 后唯一赋值的局部变量、GetComponent、BindBtn 和热更行为。重赋值、动态 AddComponent、无法确定的宿主须人工复核。默认以 prefab 根作为 Go.transform 和 transform。其他实例须先确认绑定宿主，再用 `--anchor 变量=路径` 明确。检查窗口之外的构造视图、模板及独立行为。Require 和 FindText 仅支持已识别的局部包装形态。
- `--check` 可重复。路径以根为起点，点号表示根，仅写路径检查层级。用 `::组件` 或 `::ILR=类名` 检查脚本。数字范围含两端，必须由配置或真实代码确定。未核实服务端列表长度时保留越界风险。手工样本通过不会消除动态路径提示。
- [prefab_tree.py](../scripts/prefab_tree.py) 读取 Unity 文本对象 ID、Transform 父级和部分嵌套改名、ClassName 覆盖。复用本地 MCP 索引并复核 GUID，读取 UGUI 和 TMP 的本地包元数据。遇到同级重名、未知脚本、缓存不匹配、复杂变体或增删覆盖时先核实原始文件或 Unity 实例。静态层级不符还要核查可选节点、动态实例化、替代节点及空值保护。
- 交付时区分静态匹配、需确认、可复现缺陷与运行未覆盖项。显示状态、控件交互、运行时资源可用性、事件顺序和真实主包行为须另测。
