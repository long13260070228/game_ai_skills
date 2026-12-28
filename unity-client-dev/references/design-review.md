# 设计、审核与手动授权

先只读分析当前需求、目标分支、既有代码、接口和已批准材料。分别判断下表两列。任务名称为“修 Bug”或“优化”也要看实际改动。

| 实际范围 | 两图经审核人员通过 | 另需手动授权 |
| --- | --- | --- |
| 热更业务内局部修复、等价重构或小优化，未改变需求范围、框架和公共实现 | 无需 | 无需 |
| 仅在热更工程开发新功能，或大幅调整原有需求 | 需要 | 无需 |
| 调整热更框架、增加或修改公共组件或公共库，包括优化或修复其内部实现 | 需要 | 涉及主工程、ILRuntime 或 MotionFramework 时需要 |
| Unity 主工程局部调整，未涉及新功能、重大变更、框架或公共组件库 | 无需 | 需要 |
| 调整 ILRuntime、MotionFramework，或在 Unity 主工程实施需设计审核的变更 | 需要 | 需要 |

- **判断变更范围**。流程、主要状态转换、模块职责、数据契约或跨模块交互发生显著变化，按重大变更处理。只调用未修改的现有公共 API，或按既有机制登记业务窗口和活动数据，不等于改变框架。若修改通用分发、生命周期、基类行为或公共库实现，须审核。难以判断时列明实际影响，先向需求方确认范围。
- **判断手动授权**。核心逻辑放在 `Game/Scripts`。须调整主工程、ILRuntime 或 MotionFramework 时，先说明现有接口为何不足、可行的热更替代方案、目标文件与接口、调用方、兼容与回退影响、验证方式。明确询问是否允许实施这些变更。生成绑定、脚本批量改写、构建覆盖主工程文件同样受限。只读查看定义和在热更层调用现有接口无需额外授权。
- **确认两项结果**。审核人员须明确通过本次需求对应的两图及方案，受限修改须有用户或授权人对具体范围的明确手动许可。可在一次回复中分别确认。已有明确且范围一致的确认可沿用。需求描述、自动检查成功、AI 自审、OpenSpec 已建档或沉默均不能替代人工确认。设计通过不自动授权主工程或框架修改。
- **待审核时停止实施**。先交付两图、影响范围、备选方案和验证计划，说明待确认项。不要先写实现、代码骨架、改工程文件、生成绑定或改预制体再送审。收到修改意见后更新设计，获批后按图实施。若设计或授权范围发生实质变化，暂停相关实现并补齐相应审核或授权。

## 两张图的交付内容

涉及 ILRuntime 热更时先完成 [绑定预检](ilruntime.md)。在图中标明热更与主包的调用边界，说明已有注册证据、缺失签名、可复用替代方案以及旧主包兼容范围。若必须更改注册或生成绑定，须同时满足两图审核和手动授权。

优先更新当前需求已有的设计文档，保留需求与设计版本对应关系。可在会话直接提供 Mermaid 或采用团队指定格式。首次提交标明“待审核”。设计材料应能让审核人员判断以下内容。

1. **设计框架结构图**。画出入口、窗口管理、数据归属、请求与回包、事件与生命周期、公共组件及主工程与热更边界。标注复用、新增、调整项和需要手动授权的部分。活动场景标明跨天继续、活动结束和失败恢复路径。
2. **设计类图**。画出关键类、接口、职责、主要方法、继承、依赖与持有关系。区分现有类型和拟新增类型，解释对调用方和旧行为的影响。
3. **审阅说明**。附需求范围、关键变更、受影响文件或模块、复用方案、未决事项和验收条件。已有证据时引用审核意见和授权范围，避免虚构人员、日期或结论。

## 示例 · 签到跨天处理方案

以下用 god2d_client 的现有类演示两图的粒度。跨天处理为拟议设计，未获批准。实际提交必须根据本次需求和目标分支重新绘制。ff3d_client 的签到使用另一套数据链路，不能套用本例。

### 设计框架结构图

```mermaid
flowchart TD
    subgraph Hot["GameEx 热更工程"]
        Entry["调整 SignBtn"] -->|用户点击且仍开放| Open["复用 UI.ShowSignWin 与 UtilsWindow"]
        Win["调整 UISignWin"]
        Day["复用 DataManager 跨天调度"] --> Status["复用 DataActivityStatus.LoadStatus"]
        Day --> Event["NextDay 通知"]
        Event --> Pending["待刷新，合并重复请求"]
        Status -->|状态请求完成| State{"本期活动状态"}
        Pending -.等待本期结果.-> State
        State -->|继续开放| Data["同步 DataManager.dataSign 与红点"]
        Data -->|仅刷新已开窗口| Win
        Data -->|重新判断可见性| Entry
        State -->|本期关闭| Close["关闭窗口，隐藏入口，清理红点和排队项"]
        State -->|请求失败| Retry["按现有策略恢复和重试"]
    end
    Open --> Bridge["主工程 MotionFramework.Window.WindowManager，仅调用"]
    Bridge -->|框架开窗| Win
```

### 设计类图

```mermaid
classDiagram
    WindowBase <|-- WindowActivityBase
    WindowActivityBase <|-- UISignWin
    DataActivityBase <|-- DataSign
    DataManager *-- DataSign : dataSign
    DataManager *-- DataActivityStatus : dataActivityStatus
    SignBtn ..> UI : ShowSignWin
    UI ..> UtilsWindow : OpenWindow
    UtilsWindow ..> WindowManager : OpenWindow
    WindowManager ..> UISignWin : opens
    UISignWin --> DataSign : reads
    SignBtn ..> DataSign : IsShow
    class DataManager {
        +StartNextDayCountDown()
    }
    class DataActivityStatus {
        +LoadStatus()
    }
    class UISignWin {
        +OnCreate()
        #RefreshView()
        +OnDestroy()
    }
    class SignBtn {
        +RefreshVisible()
    }
```

图中 `WindowActivityBase` 的实际类型参数为 `DataSign`。拟调整 `UISignWin` 与 `SignBtn` 的跨天响应，其余类型复用。验收时要分别观察跨天仍可签到、跨天关闭、旧回包晚到、断线恢复。设计若需修改公共基类或主工程接口，应标出新增影响并按表确认。
