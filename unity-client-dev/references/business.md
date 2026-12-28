# 业务接入

路径相对 `Game/Scripts`，带 Assets 或 Game 的路径从工程根算。仅追踪本次功能涉及的环节。

## 选择代码位置

- **核心逻辑归属**。核心业务、协议状态、交互和活动规则写入热更工程 `Game/Scripts`。主工程、ILRuntime 和 MotionFramework 优先只读查阅、调用现有接口。若必须新增接口或调整实现、桥接、绑定，先按 [设计、审核与手动授权](design-review.md) 同步影响并取得明确手动授权，框架变动还需审核两图。
- **Unity 主工程**。`Assets/Scripts/GameLauncher.cs`、`Assets/ILR/Scripts/ILRCore/ILRManager.cs` 和 `ILRBehaviour` 负责启动、加载或桥接。引擎组件、平台桥和编辑器改动先确认程序集与热更边界。热更工程引用 `Library/ScriptAssemblies` 中的程序集，避免让主工程反向直接引用热更业务类。`Assets/ILR/Scripts/ILRBinding` 内的生成代码按已有生成流程维护。
- **热更入口**。`Main.cs` 的 `GameEx.Main.Start` 创建网络与窗口模块，调用 `DataWindow.Instance.Init()`，加载 SceneHotLauncher。`Update` 驱动 `BhvManager`、`TimerMgr` 和屏幕逻辑。追启动时看 `Behaviour/Scene/SceneHotLauncher.cs` 与 `Controller/LoginSyncInfoTransaction.cs`。无需为单一业务随意扩展主循环。
- **场景与玩法**。大厅入口查 `SceneMain`，捕鱼场查 `Plugins/FishGame/Behaviour/Scene/SceneGame.cs`，房间进入、断线恢复查 `Controller/GameEnterTransaction.cs`、`GameReconnectTransaction.cs` 和 `LoginReconnectTransaction.cs`。按所属插件找现有数据对象、控制器和场景行为。对局状态以服务端同步为准，分离状态推进和展示完成回调。核对退出、重连、旧局迟到回包和同一操作重复提交。

## 新增或修改活动

1. 从需求确认入口位置、开放条件、数据键、请求类型、状态推送、领取和关闭规则。用服务端键、常量、窗口名分别搜索，避免把 UI 名、功能开关、红点键和 `ResponseKey` 互换。
2. 新活动数据类继承 `Data/Activity/DataActivityBase.cs`，由 `Data/DataManager.cs` 统一声明、实例化并按 `ResponseKey` 注册到 `dataHashtable`。窗口、入口、红点和队列读取同一份活动状态，避免各自 new 数据对象。依赖更新事件时确认 `BroadcastEnabled`，实现适用的 `IsExist`、`IsShow`、`Reset`。`ResetAllData` 会遍历已注册对象，重登时检查旧列表、红点和请求锁。已有特殊实现先核对协议与迁移影响，涉及重大调整时先审图。
3. 处理 `DoReplaceData` 与 `DoMergeData` 时分清快照与增量。增量缺字段应保留旧值，显式零值和空列表按契约处理。活动基类处理 `status` 和 `dataActivityStatus`，子类解析也要执行。可先分别取 `base.DoMergeData(data)` 和业务对象 `MergeData(data)` 的返回值再做逻辑或，避免短路跳过处理。返回值影响广播。查 `InfoBase`、`Utils.UpdateValue<T>`、`Utils.ReplaceValue<T>` 支持的类型与缺键行为。
4. 确认状态来源。活动状态看 `Data/Activity/DataActivityStatus.cs`，开关看 `Utils/FeatureSwitcher.cs`，推送看 `Network/SocketGameAppNotify.cs`。只有需要预拉、弹窗队列或场内提示时才接 `Controller/ActivityRequestManager.cs`、`Data/DataWindowQueue.cs` 或相应插件入口。
5. 大厅按钮参考 `Behaviour/MenuBtn/ActivityBtnBase.cs`、`Data/DataMenuBtn.cs`。核对 `MenuBtnInfo` 的路径拼接、可见条件、点击回调、红点和实际 prefab。已有活动改交互时优先复用现有注册。窗口和红点细节见 [组件与公共接口](components.md)。

## 活动边界与跨天处理

从 `DataManager.StartNextDayCountDown` 追踪 `dataActivityStatus.LoadStatus()`、`GMessageEventIds.NextDay` 和红点拉取。跨天通知与网络完成是两个时点。核对 `DataActivityStatus.OnLoadStatusFinished`、状态合并、`OnUpdate` 和活动详情回包顺序。部分工程只在值变化时广播，不能依赖可见性变化来重置每日任务。查清基类、数据层、按钮和已开窗口谁已发请求，明确一次刷新由谁发起，其他对象消费结果。

| 边界 | 需要实现和验证的行为 |
| --- | --- |
| 未开启、恰好开始、临近结束 | 依据服务端时间、活动开关和业务条件统一判定。核对 `Timestamp.now()` 与服务端时间单位。点击、跳转、自动弹出及回包时复查资格 |
| 跨天仍开放 | 更新当日进度、次数、领取资格、倒计时和红点，刷新已开窗口及所有入口。即使显示状态未变化，也要核对每日数据是否刷新 |
| 跨天或日内到期、服务端提前关闭 | 确认关闭后停止交互并通过框架关闭对应窗口。刷新大厅、场内、合集等所有入口，隐藏对应图标及其红点，重算父级聚合状态，清理或跳过该活动的排队弹窗，拦截旧跳转。检查残留占位与点击区域 |
| 结算或补领期 | 按服务端定义区分玩法结束和活动整体关闭。仅保留仍授权的入口和操作，最终关闭后验证图标消失 |
| 切后台越过零点、断线重连、重登 | 按现有恢复路径重新同步，核对活动期次与登录用户。即使错过事件，也要恢复正确的窗口和入口状态 |
| 请求失败、迟到或重复回包 | 请求失败与确认活动关闭分开处理。按请求归属和期次过滤旧结果，防止复活已关闭入口或覆盖新一期数据。解锁、资源清理和服务端已确认奖励按各自生命周期处理 |

入口可沿 `DataMenuBtn` 的可见条件、`ActivityBtnBase.IsShow/RefreshVisible`、`SceneMain/MenuBtnsRoom.cs` 的状态订阅追踪，队列查 `DataWindowQueue` 及场内独立队列。确认实际触发了刷新，红点、计时器、事件订阅和异步回调都能随窗口或入口失效而清理。

## 协议与数据流

- **普通业务请求**。查 `Const/GAppRequestType.cs` 和同类型请求。`NetworkUtils.SocketGameInstance.CreateAppRequest(type, param)` 接收 `List<string>`，参数可能是响应键列表或 `LitJson.JsonData.ToJson()` 的结果。按同协议确认参数位置与类型。看 `SocketGame.cs` 的 `LoadAppDataQuiet`、`SocketRequestApp.cs` 的 `Send` 和 `SendQuiet`，避免重复加载或重复提示。
- **成功响应**。`SocketRequestApp.OnResponseCallback` 在成功且允许更新数据时先调用 `DataManager.SetResponseDict`，再触发业务回调。对常规 `DataBase`，`ResponseKey` 触发替换，`ResponseKey + "_update"` 触发增量合并。检查具体类是否重写分发。回调里避免重复入账或二次合并。同包同时含两个键时核对管理器和对象的两层分发，列表追加、计数和一次性特效需防重复。
- **请求与界面寿命**。`SocketRequestBase.SetResponseCallbackSafe(Go, callback)` 在关联对象已销毁时跳过回调，适合纯 UI 操作。跨窗口共享请求的解锁、状态更新不能只依赖此回调。`SetResponseCallbackUnsafe` 需要在访问窗口前检查 `Go.IsDestroyed()`，复用节点还要确认当前绑定和请求版本。两个接口都用追加委托，避免反复注册。
- **通用活动请求**。确认契约是 `getSingleActive` 或 `drawActiveReward` 后再复用 `RequestData`、`RequestDataQuiet`、`RequestDraw`。检查已有请求在途时直接返回的分支，不能假定每次调用都会回调。`RequestDraw` 可能已经展示奖励并按 `IsShow()` 调用刷新或关闭回调，之后还可能调用成功回调。检查继承、重试和失败时的参数传递，别再发一遍奖弹窗。
- **失败与推送**。按 `isSuccess`、`resultCode` 和现有 `GCode` 分支处理，沿用 `UtilsLang.GetCodeDesc` 及提示层。关注失败、断线、超时、过期、支付返回与窗口关闭的按钮恢复。涉及消耗或领取时依赖服务端结果，重发前核对该操作的恢复与幂等约定。游戏消息另查 `Network/SocketRequestGame.cs`、`SocketGameServerCommand.cs` 和对应插件，避免从活动协议推断包结构。
