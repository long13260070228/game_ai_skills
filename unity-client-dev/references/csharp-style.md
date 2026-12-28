# Unity 客户端 C# 编写与命名规范

参考 [Google C# 风格指南](https://google.github.io/styleguide/csharpguide.html)，结合 newproject_client、ff3d_client 和 god2d_client 的现有配置与 GameEx 框架。下文是三个工程的开发建议，适用于新增、实质修改和评审的手写 C#。

## 使用顺序

ILRuntime 热更代码先执行 [绑定预检](ilruntime.md)。重构中更换重载、泛型集合、LINQ 操作、委托或接口实现时重新核对跨域签名。优先保持已验证的调用方式，不为缩短代码引入未确认的依赖。

1. 先确认用户要求和已有契约。检查基类、接口、协议、序列化、反射、资源及外部调用对名称和类型的依赖。
2. 查目标文件生效的 `.editorconfig`、编译选项和模块约定。热更目录看 `Game/.editorconfig`，Unity 端看根目录及更近的配置。已有规则与下表不同，以当前工程为准。
3. 新逻辑采用下列默认写法。就地修复时保留无关代码的原貌，避免整文件重排。评审中区分编译错误、行为风险和风格建议。`silent` 与 `suggestion` 本身不代表编译失败。

## Google 建议与项目取舍

| 项目 | Google 指南 | 本 Skill 的处理 |
| --- | --- | --- |
| 版式 | 两空格，开括号同行，`else` 紧跟右括号 | 三仓使用四空格，左花括号和 `else/catch/finally` 各另起一行 |
| 常量字段 | 按可见性命名，`const` 不改变规则 | 三仓建议所有 `const` 字段用 `PascalCase`，含私有常量。局部常量用 `camelCase` |
| 缩写 | 缩写按普通单词处理 | 新名称用 `ItemId`、`RpcClient`、`JsonData`。保留 `UIXxxWin`、`ILRManager`、`GAppRequestType` 等框架写法 |
| 类型推断 | 根据读者能否看出类型选择 `var` | 三仓对 `var` 设为静默偏好。构造和明显返回类型可用 `var`，金额、数量、时间和数值运算优先让类型及单位清楚 |
| 表达式体 | 简单属性和短方法可精简 | 新增方法和构造函数优先用代码块。单行只读属性可用 `=>` |
| 行长 | 建议控制在 100 列 | 新代码以 100 列为换行参考。长资源路径与协议字面量保持可检索，不据此判定编译失败 |

## 命名速查

以下示例说明新代码写法，具体接口先在目标工程查证。

| 对象 | 默认写法 | 例子 |
| --- | --- | --- |
| 命名空间、类、结构体、枚举及枚举值 | `PascalCase`，类型用业务名词 | `GameEx`、`RewardState`、`Claimed` |
| 接口、泛型参数 | 接口用 `I` 前缀，泛型用 `T` 或 `T` 加用途 | `IRewardSource`、`TItem` |
| 文件与目录 | 新文件与主要类型同名，目录沿用模块结构 | `UIWeeklyCardWin.cs`、`WeeklyCard` |
| 数据、窗口、按钮、开窗入口 | 延续同功能词干与模块前后缀 | `DataWeeklyCard`、`UIWeeklyCardWin`、`WeeklyCardBtn`、`UI.ShowWeeklyCardWin` |
| 方法、局部函数 | `PascalCase`，用动词表达操作 | `RefreshRewardList`、`TryGetReward` |
| 公开字段和属性、事件 | `PascalCase`，状态、事件和动作分开 | `RewardCount`、`CanClaim`、`RewardClaimed` |
| 非公开字段和属性 | `_camelCase`，包括 private、protected、internal，静态和只读同样处理，常量字段例外 | `_claimButton`、`_activityData`、`_isRequesting` |
| 参数、局部变量、lambda 参数 | `camelCase` | `rewardId`、`remainingSeconds`、`response` |
| 布尔值 | 用能判断真假的短语，避免双重否定 | `IsExpired`、`HasReward`、`CanClaim`、`_isClaiming` |
| 时间、数量、集合 | 标明单位和业务对象，集合用复数或说明索引关系 | `endTimeMs`、`delaySeconds`、`rewardCount`、`rewardsById` |
| 监听方法和回调参数 | 处理函数用 `On…`，委托参数说明调用时机 | `OnClaimClicked`、`OnNextDay`、`onClosed`、`successCallback` |

- 优先用当前业务词汇。若新字段 `_ButtonHelp` 实际指帮助按钮，建议 `_helpButton`。若 `time` 存的是毫秒截止时间，建议 `endTimeMs`。同一方法中避免用 `data1`、`data2`、`flag` 掩盖不同业务含义。
- 对外接口、重写方法和框架回调保持已有拼写与签名。新参数也要检查命名实参调用。部分数据类型处于全局命名空间，短名热更行为由 `BhvManager` 补 `GameEx.`，不能按文件夹机械拼接命名空间。
- 将 C# 标识符和外部键分开考虑。`DataManager.Instance.dataSign`、`GRedPointType.SIGN`、`Timestamp.now()` 和 `"rewardList"` 按目标项目原义使用。新增同族成员先查同表规则。保留既有枚举数值和协议大小写。
- 真正需要改名时，追踪 `nameof`、反射字符串、命名实参、序列化字段、UnityEvent、动画事件、Prefab 路径、存档以及生成绑定。对 Unity 序列化字段考虑项目支持的迁移方式并验证旧资源读回。移动脚本时保留对应 .meta，热更源文件同步更新 csproj。生成文件从源定义或生成流程维护。

## 可读性与说明注释

优先让代码简洁、排版统一、职责容易识别。保持主流程清晰，按业务意图组织方法，用提前返回处理边界，避免多层嵌套和含义不明的布尔组合。用一个明确的状态来源驱动显示，减少重复判断和跨层依赖。抽取组件后应让调用更容易理解。

- 本次新增或修改的每个手写类都要有说明注释，包括嵌套类。说明职责、使用场景，以及需要调用方了解的生命周期或数据归属。已有注释准确时保留，行为变化时同步更新。
- 每个关键方法都要添加说明注释，包括公共接口、核心计算、初始化与销毁、协议发送与合并、跨天刷新、领奖、支付、状态转换及关键回调。写清作用、非显然的输入输出、单位、调用条件、失败分支或副作用。简单访问器按需补充。
- C# 类和公开关键方法优先用 `/// <summary>`，私有关键方法可用紧邻声明的 `//` 注释。注释解释约束和原因，避免只复述方法名。自动生成代码在源定义或模板侧处理，遵守对应审批范围。

## 代码组织与表达

- 使用 UTF-8、空格缩进和文件末尾换行。`using` 放在命名空间之前，`System` 组在前，组内按名称排序，删除本次引入的重复或无用引用。明确可见性，修饰符顺序按生效配置。
- 新类一般依次组织嵌套类型与事件、常量与静态或只读字段、实例状态与属性、构造、方法。同组优先公开接口。窗口生命周期、事件订阅与移除按本模块惯例相邻排列。
- 控制流使用花括号，即便只有一次 `return`。一行一条语句，避免链式赋值。关键字后、逗号后、二元运算符两侧留空格，调用名与左括号之间不加空格。长参数列表按首参对齐或另起一行缩进一级。特性单独写在声明上方。
- 名称稳定且编译期已知的值可用 `const`，仅在初始化时确定的引用可用 `readonly`。可变配置从原配置源读取。`readonly` 限制字段重新赋值，集合内容仍可能改变。
- 方法围绕单一业务意图组织，先处理无效输入和已结束状态。多个含义模糊的布尔实参可用命名参数，例如 `UtilsUI.ClearChildren(root, clearAll: true)`。只有确实需要删除首个模板时才这样传。
- 读取失败与合法零值要能区分，可用 `Try…` 加末尾的 `out`。只在需要改变调用方变量本身时传 `ref`。复杂结果优先沿用已有数据类型。金额、道具数与时间按契约选择数值类型，计算前确认单位和中间表达式的精度。
- 只遍历一次的输入可用 `IEnumerable<T>`，需要计数或随机访问时考虑 `IReadOnlyCollection<T>` 或 `IReadOnlyList<T>`。已有公共 API 要求具体类型时按真实签名传入。避免边枚举边删除，避免高频刷新反复使用长 LINQ 链、`ToList()` 或字符串拼接。
- 简单就地回调可用 lambda，复杂、复用或需解除订阅的逻辑用具名方法。可空委托用 `callback?.Invoke()`。访问窗口前独立核对对象寿命和当前绑定，委托判空不能代替 `Go.IsDestroyed()` 检查。

## 示例 · 倒计时显示

下面是独立示例，展示私有常量、只读字段、参数单位和到期分支。示例按不足一秒显示一秒处理，真实业务沿用已有倒计时规则和工具，不要求添加此类。

```csharp
namespace GameEx
{
    /// <summary>为奖励界面计算显示秒数，领取资格仍由活动数据判断。</summary>
    public sealed class RewardCountdown
    {
        private const long MillisecondsPerSecond = 1000;
        private readonly long _endTimeMs;

        /// <summary>使用服务端给出的毫秒截止时间初始化倒计时。</summary>
        public RewardCountdown(long endTimeMs)
        {
            _endTimeMs = endTimeMs;
        }

        /// <summary>按服务端毫秒时间向上取整，最后不足一秒显示一秒，到期返回零。</summary>
        public long GetRemainingSeconds(long serverTimeMs)
        {
            if (serverTimeMs >= _endTimeMs)
            {
                return 0;
            }

            long remainingMs = _endTimeMs - serverTimeMs;
            return 1 + (remainingMs - 1) / MillisecondsPerSecond;
        }
    }
}
```

## 复核示例

- 新增私有字段 `private Button ClaimBtn;` 且无外部绑定，建议改为 `_claimButton`。这是命名建议。
- 若将 `"rewardList"` 改为 `"RewardList"`，先对照协议和实际取值路径。已确认服务端仍返回原键时，按奖励解析风险报告，给出受影响的请求与界面。
- 沿用已有 `UI.ShowSignWin()` 或 `dataUserSign` 属于框架适配，无需为统一大小写另加包装层。
