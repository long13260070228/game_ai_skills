# 工程差异及范例

以下来自三个本地工作树，作为查找入口。路径简写相对 `Game/Scripts`。工程可能被重命名，按文件和签名识别。三者采样时都是 Unity 2021.3.23f1，GameEx_Project 面向 .NET Framework 4.7.1。分支更新时重新读取工程文件。历史实现仅用于识别现有契约，新活动按统一窗口与活动数据规范设计。已运行的特殊实现如需迁移，先评估协议兼容和设计审核范围。

## 同名功能的实际区别

| 目标 | newproject_client | ff3d_client | god2d_client |
| --- | --- | --- | --- |
| 签到窗口 `Window/Windows/UISignWin.cs` | `WindowActivityBase<DataSign>` | `WindowBase` | `WindowActivityBase<DataSign>` |
| 签到数据和请求 | `Data/Activity/DataSign.cs`，`sign`，`getSingleActive` | `Data/DataUserSign.cs`，`userSign`，`loadUserData`，领取查 `sign`、`signTotal` | 同 newproject 的活动数据路线，领取查 `drawActiveReward` |
| `UtilsUI.BindBtn` | Transform 或 Button 加回调 | 同左 | 另有可选 `playClickSound` |
| `DataActivityBase` | `RequestData` 的第三参为字符串，`RequestDraw` 五参 | 另有 `List<string>` 重载，`RequestDraw` 末尾还有 `callbackGameObject` | 同 newproject 的参数形态 |
| 邮件入口 | `UI.ShowMailWin` 先拉 `userMailList` | `SceneMain/MainTopNode.cs` 追 `UIMailWin`，附件和删除请求分开 | `UI.ShowMailWin` 先拉 `userMailList` |
| 玩法扩展 | `Plugins/FishGame`、`Plugins/SlotGame/PluginSlot.cs`、`Fleet` | `Plugins/FishGame`、`Fleet`，按 `Plugins/PluginManager.cs` 查插件 | `Plugins/SlotGame/Common/PluginSlot.cs`、`Plugins/SlotGame/GodSlot`、`Plugins/FishGame` |

移植时保留目标项目的数据和生命周期约定。先对照入口、协议、开关、资源路径和构建设置，按差异重接。举例，ff3d 的 `NewWeekCard` 与 `WeeklyCard` 并存，搜索时区分 `NewWeekCard`、`newWeeklyCard` 与 `NEW_WEEKLY_CARD`。

排查跨天时分别验证数据刷新、按钮红点、已开窗口重绘。以 ff3d 签到为例，查 `DataManager` 的跨天请求和 `NextDay` 广播，再查 `SignBtn` 的订阅，确认是否已经重复拉取。跟进 `DataUserSign` 的 `SetRemind` 和按钮的 `UtilsRedPoint.SetRedPoint`，最后检查 `UISignWin` 自己是否收到刷新信号。入口更新不能证明打开中的窗口也会重绘。

## 查一条相似业务链

- **newproject_client 周卡**。查 `Behaviour/MenuBtn/WeeklyCardBtn.cs` → `Utils/UI.cs` 的 `ShowWeeklyCardWin` → `Window/Windows/WeeklyCard/UIWeeklyCardWin.cs` → `Data/Activity/DataWeeklyCard.cs`。数据键 `weeklyCard`。再按需查 `DataManager`、`DataWindow`、`DataMenuBtn`、`DataWindowQueue`、`FeatureSwitcher.IsWeeklyCardOpen` 和 `Controller/ActivityRequestManager.cs`。入口用带 `.prefab` 的文件名。
- **ff3d_client 新周卡**。从 `Behaviour/MenuBtn/NewWeekCardBtn.cs`、`Data/DataMenuBtn.cs` 的 `NewWeekCardBtn` 追 `UI.ShowNewWeekCard`、`Window/Windows/UINewWeekCard/UINewWeekCardWin.cs`、`Data/Activity/DataNewWeekCard.cs`。`DrawReward` 在领取成功后再拉数据，`PayWithVoucher` 使用该活动的 module。先检查基类已做的奖励展示。多阶段活动可查 `DataWestTrials` 和 `UIWestTrialsWin`。
- **god2d_client 凌霄阁**。查 `Plugins/FishGame/Behaviour/Game/TableUI/LingxiaoPavilionBoardEntry.cs` → `UI.ShowLingxiaoPavilionWin` → `Window/Windows/UILingxiaoPavilionWin.cs`，预制体在 `Assets/PackageRes/LingwuWorld/lingxiaoPavilion/`。`Data/Activity/DataLingxiaoPavilion.cs` 的 `ActivityKey` 与 `ServerKey` 含义不同。检查资源可用性、活动结束、失败回调、`OnUpdate` 订阅和计时器。场内入口不必照搬大厅菜单。
- **god2d_client 灵宝阵**。按 `SceneMain/MainEntranceNode.cs`、`PluginSlot`、`Plugins/FishGame/Behaviour/Scene/SceneGame.cs`、`Plugins/SlotGame/GodSlot/` 追 `GodSlotData`、`GodSlotRoundFlow`、`GodSlotMain`。从实际房间标识、同步时点和状态推进判断改动归属。房间协议与大厅活动请求分别核对。

## 构建差异

检查当前 `Game/GameEx_Project.csproj` 末尾的导入、构建事件及目标。newproject 和 god2d 通过 `CopyHotFixGameData` 写入 DLL/PDB 对应的 bytes，可用 `HotFixGameDataOutputDir` 重定向。ff3d 的 `PostBuildEvent` 直接复制到 Assets，单独改输出目录不足以阻止复制。仅做验证时参照 [复核与验证](review.md) 隔离产物。
