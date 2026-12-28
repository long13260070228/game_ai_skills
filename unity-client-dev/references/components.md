# 组件与公共接口

下列路径相对 `Game/Scripts`。名称用于定位，先看本工程定义与相似调用，尤其是可选参数、返回值、回调时序和销毁逻辑。

## 窗口、面板和热更组件

- 所有功能和活动弹窗必须通过项目窗口管理器完成注册、打开、刷新和关闭。普通窗直接或间接继承 `WindowBase`，活动窗使用 `WindowActivityBase<T>` 并绑定 `DataManager` 持有的 `DataActivityBase` 子类。禁止用手动实例化 prefab、独立 Canvas 或直接显隐替代完整弹窗管理。窗口内部的页签、列表项和子视图由宿主窗口管理。
- 先找 `Utils/UI.cs` 中的 `UI.Show…`，保留开窗前的功能判断、资源检查、预拉、额外参数和失败回调。需要新增窗口时查 `Utils/UtilsWindow.cs` 的 `OpenWindow<T>` 或 `OpenWindow(Type, location, params object[])`、`HasWindow`、`CloseWindow`。沿用同类窗口的 `[Window(...)]` 和 `Window/Windows/Common/EWindowLayer.cs`，核对 `Data/DataWindow.cs` 的 `TypeHelper.GetAttribute<WindowAttribute>` 与 `ILRManager.Instance.CacheGameAttribute`。核对重复打开时 `OnRefresh` 和传入参数。
- 普通窗看 `Window/WindowBase.cs`。默认 `ShowInAction` 查找根下的 `bg` 及 `UIWindow`，前者需要 Graphic。`SetCloseButton()` 的默认路径也有前提。读实际 prefab 和基类再决定是否传按钮、禁用入场动画或采用特殊关闭流程。普通关闭用 `CloseMe`，破产或引导检查只在业务要求时接入。
- 活动窗看 `Window/WindowActivityBase.cs`。在使用前设置活动数据，确认是否主动调用 `AddListeners`，其默认行为包括跨天和代金券支付。覆盖监听方法时保持添加和移除对称，保留需要的基类行为。基类 `OnDestroy` 会调用 `RemoveListeners`。子页优先查 `UI/TabPanelBase.cs`、`UI/TabPanelActivityBase.cs`。
- 热更行为查 `Behaviour/HotBehaviour.cs`、`BhvManager.cs` 和 `Assets/ILR/Scripts/ILRCore/Behaviour/ILRBehaviour.cs`。`Main.CreateBehaviour` 转交 `BhvManager`，短类名会补 `GameEx.`，通过反射创建。检查 prefab 桥接类名、命名空间、构造与绑定。获取热更对象用 `BhvManager.GetBehaviour<T>(go)` 或其路径重载，Unity 组件才用对应的 `GetComponent<T>`。
- `HotBehaviour` 在初始化触发 `Awake`，启用后在更新中触发 `OnEnable`、首次 `Start` 和 `Update`。暂时隐藏与真正销毁有不同清理时机。窗口使用 `OnCreate/OnRefresh/OnUpdate/OnDestroy`。订阅在对应生命周期配对，别把两类回调混用。

## 新需求的复用设计

GameEx 优先按 [接口与依赖复核](architecture.md) 从编译项查实际重载、调用和副作用。对跨类型转调、调用回调、生命周期和动态绑定继续读实现。公开接口的历史调用方用变更前语义快照保留。

1. 把需求拆成具体业务规则和可独立使用的能力。按用途查本表、实际定义和调用方，先判断现有封装能否直接满足要求。
2. 有共享价值时，在设计中说明组件职责、输入输出、回调时机、错误处理、状态归属和释放方式。明确哪些调用方会复用、组件放在哪个现有公共目录，以及为什么需要新增或扩展接口。未发现独立能力时简述原因，保持局部实现。
3. 公共组件只依赖稳定契约。以奖励条目为例，共享部分可负责展示图标、数量和点击回调，活动数据、领取资格和请求仍归业务层。避免公共组件反向依赖某个活动窗口、响应键或付费流程。
4. 改动公共组件或公共库前先按 [设计审核](design-review.md) 输出两图并等待通过。实施后核对既有调用方、默认行为和兼容性，补齐接口注释、示例用法及相关回归验证。仅使用现成组件时按业务本身的范围判断。

## 常用功能索引

| 需求 | 先查 | 使用要点 |
| --- | --- | --- |
| 按钮、长按、置灰 | `Utils/UtilsUI.cs` 的 `BindBtn`、`AddLongPressBtn`、`ButtonEnable`、`SetGray/SetNormal` | `BindBtn` 会清理已有运行时点击监听并包装点击音效。检查是否覆盖了其他逻辑。置灰与禁止交互分别核实 |
| 列表与数量 | `UtilsUI.ClearChildren`、`Behaviour/Common/NumberStepperNode.cs`、`LongPressBtn.cs`、`SplitNumLabel.cs` | `ClearChildren(root)` 默认保留首个模板，传 true 才全部销毁。步进器 `SetData` 参数顺序为回调、当前、最大、最小。检查滚动复用时的旧索引与监听 |
| 金币与货币栏 | `Behaviour/Common/GoldUI.cs`、`EnergyUI.cs`、`VoucherUI.cs`、`StoneUI.cs`、`ExchangeUI.cs` | 核对 prefab 子节点及自动刷新。`GoldUI.SetUpdatable` 和 `SetCoinValue` 可用于区分实时余额及演出数值 |
| 道具及奖励 | `UtilsStuff.ParseStuffList/GetStuffName/GetStuffCount`、`UtilsRes.LoadStuffSprite`、`UtilsWindow.StuffTip`、`UI.ShowGiftBoxWin` | 复用 `Stuff` 模型与 long 数量，先核实回包格式、是否已弹奖及弹窗关闭后的动作 |
| 红点 | `Const/GRedPoint.cs`、`Data/DataRedPoint.cs`、`Utils/UtilsRedPoint.cs`、`Behaviour/Common/RedPoint.cs` | `SetRemind/IsRemind` 控制数据，`UtilsRedPoint.SetRedPoint(transform, keys)` 绑定。区分 `GRedPointType` 和 `RedStatusLocal`，核对首次、领奖、重登及跨天规则，检查 `imageRedPoint` 节点 |
| 提示与文案 | `UtilsWindow.Toast/Alert/AlertTip`、`UtilsLang.GetCodeDesc`、`Lang` | 优先复用错误码文案，确认底层是否已有提示，检查弹窗确认与关闭动作 |
| 资源与图集 | `Utils/UtilsRes.cs` 的 `CheckLocationValid`、`LoadPrefab`、`LoadPrefabAsync`、`LoadSprite`、`LoadTextSync` | 同步 prefab 封装会实例化，异步版本返回加载句柄，传 parent 不代表已挂载。核对加载失败、实例化、失效回调和句柄归属，避免重复释放 |
| 配置与开关 | `Utils/ConfigJsonManager.cs` 的 `Load`、`Utils/FeatureSwitcher.cs`、`Config/Config.cs`、`Utils/LocalSave.cs` | 区分表配置、渠道开关、全局配置和本地偏好。查真实加载路径及键，处理缺表、缺行和用户隔离 |
| 倒计时与延迟 | `Utils/Timestamp.cs`、`Utils/TimerMgr.cs` | `Timestamp.now()` 按服务端校时返回毫秒，确认结束时间单位后再转秒。`Main.TimerMgr.Schedule` 返回 ID，及时 `Unschedule`。到期仅触发一次刷新 |
| 数据与全局事件 | `DataBase.OnUpdate/OnReset`、`EventManager.Instance.AddListener/RemoveListener`、`Const/GGlobalEvent.cs`、`Event/GlobalEventMessageDefine.cs` | 有直接数据更新事件时先考虑复用。移除时使用同一委托。关闭时处理计时器、协程和动画回调 |
| 支付与记录 | `Utils/PayManager.cs`、`PayManager.Pay`、`ShopPayInfo`、`Utils/UtilsDataCollection.cs`、`Utility/HotLogger.cs` | 参照同商品支付路径、支付锁、来源字段和成功事件。区分真实支付与券购买。成功事件和请求回调避免重复刷新或发奖 |

## 绑定复核

从实际加载路径打开 prefab，按同一个父节点的相对路径逐级核对类型、大小写、默认显隐、嵌套实例和覆盖。优先复用现有解析工具或 Unity 检查。只搜到节点名不足以验证层级。缺资源时明确列出待绑定的路径、组件和行为。新增 Unity 资源按项目维护 .meta 与 GUID，移动资源保留对应 .meta。热更目录位于 Assets 外，遵循其现有管理方式。
