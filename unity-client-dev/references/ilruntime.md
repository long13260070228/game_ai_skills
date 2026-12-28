# ILRuntime 热更绑定预检

在设计选型、写热更代码或提供代码片段之前执行，交付前按实际 diff 再核对一次。适用于使用 ILRuntime 的目标工程。始终以将要运行本次热更 DLL 的客户端主包为准，兼容多个主包时取它们共同支持的实现。

## 先决定能否使用

1. 列出新增或改变的跨域调用，包含隐式转换、扩展方法、属性读写、泛型实参、委托、事件、继承和接口实现。沿热更封装向下找到第一次进入 Unity、系统库、插件或主工程的调用。仅在热更程序集内部流转且没有新增跨域依赖的逻辑无需额外注册。
2. 优先复用当前工程已验证的同签名封装或实现。核对声明类型、成员、参数顺序和类型、返回类型、泛型实参及实际执行路径。现有调用点、同名方法、相邻重载、其他项目的注册或单独一个生成文件都不能证明当前调用可用。
3. **确认支持**后才采用该调用。证据可以是生效的精确注册链、目标运行时对该用法的内置支持，或已验证且不引入新跨域签名的既有实现。若确认缺少必要注册，或经核查仍无法确认，**不要写入或推荐该依赖**。改用语义等价且已确认的重载、现有封装或热更层普通逻辑。核对替代实现的默认参数、顺序、异常和回调语义。
4. 无等价方案时，暂停依赖该能力的实现，列明调用点、完整签名、已查证据、受影响主包和可选方案。新增注册、改绑定或适配器属于 ILRuntime 调整，按 [审核与手动授权](design-review.md) 先出两图、经审核人员通过并取得明确手动授权。不得擅自运行绑定生成器、编辑生成文件、修改运行模式或依靠吞异常绕过检查。主包新增的绑定需随相应主包生效，不能假定仅更新业务 DLL 就能让旧包获得注册。

## 查注册链

三个 GameEx 工程的参考路径如下，分支变化时跟随真实调用。

- 从 `Assets/Scripts/GameLauncher.cs` 的 `StartILRuntime` 和 `Assets/ILR/Scripts/ILRCore/ILRManager.cs` 的 `InitGameProgram` 确认目标模式、加载程序集和 `ILRRegister.Register(ILRDomain)`。核对发布平台、编译宏、分支、主包版本。源码能证明当前分支的候选，不能独自证明线上旧包。
- 以下路径相对 `Assets/ILR/Scripts`。`ILRCore/ILRRegister.cs` 注册委托、转换器、值类型绑定和跨域适配器，也有手写 `CLRMethodRedirection` 与 LitJson 重定向。它通过反射调用 `ILRuntime.Runtime.Generated.CLRBindings.Initialize`，不要只看被注释的直接调用。
- 追 `ILRBinding/CLRBindings.cs` 的 `Initialize` → 对应 `…_Binding.Register(app)` → 注册函数中的反射目标、参数及实际重定向。排除注释、未执行分支和未加入初始化清单的文件。检查手写注册时同时确认注册函数被调用。
- 没查到生成绑定只能说明这条证据不足。三仓当前包 `com.ourpalm.ilruntime@2.1.0` 可只读查看 `Library/PackageCache` 对应包的 `Runtime/Enviorment/AppDomain.cs` 和 `Runtime/Intepreter/ILIntepreter.cs`，其中存在未绑定 CLR 调用的处理路径。不要据此承诺目标平台能执行，也不要把每一处未命中都报成必现崩溃。

## 按调用形态检查

| 场景 | 要核对的内容 |
| --- | --- |
| CLR 方法、构造、属性、运算符、字段 | 按实际声明类型查 `GetMethod`、`GetConstructor`、`GetField` 与对应注册。区分 `get_`、`set_`、`op_`、静态与实例、数组和 `ref/out`。字段读写及值类型回写需单独核实 |
| 闭合泛型、扩展方法、集合和 LINQ | 同时看容器类型、泛型参数、`MatchGenericParameters`、`MakeGenericMethod` 和委托参数。区分 `GameObject` 与 `Component` 声明的重载。热更类型可能映射为 `ILTypeInstance`，须查真实映射。比较器、排序、过滤或新组合未确认时，考虑现有方法或简单循环 |
| 事件、lambda、方法组和异步回调 | 核对传入 CLR 的精确签名。无返回值查 `RegisterMethodDelegate`，有返回值查 `RegisterFunctionDelegate`，最后的类型为返回值。`UnityAction<T>`、`Predicate<T>`、`Comparison<T>` 和其他专用委托还需核对 `RegisterDelegateConvertor` 或内置转换路径。订阅、回调执行和解绑都要检查。换成具名方法不会改变所需委托类型 |
| 继承、实现主工程接口、协程与异步状态机 | 查 `RegisterCrossBindingAdaptor`，打开 `ILRAdapter` 中对应适配器，核实 `BaseCLRType`、实际转发方法及返回值。已有 `CanvasWindowAdapter` 不代表所有新基类或接口均受支持 |
| 值类型、序列化和反射 | 查 `RegisterValueTypeBinder`、具体方法和写回行为。`Vector3Binder` 不能证明任意 Vector3 方法已注册。LitJson、反射及动态类型创建另查重定向、实际类型和目标平台的裁剪情况 |

## 只读查询工具

V2.0.3 起，--define 可逐项传入**已核实的完整目标主包宏集**。仅明确无宏时可用 --no-defines。省略时未知分支两侧都不算生效证据，条件边界按表达式汇总。支持嵌套 if、elif、else、符号定义、布尔常量、逻辑和相等运算。审计成功只表示已解析范围内未定位异常。检查目标调用时同时核对未覆盖的宏分支。不要使用热更编译宏代替主包宏。

在工程根运行 [ilr_probe.py](../scripts/ilr_probe.py)，或用 `--root` 指向目标工程或其子目录。按当前工程生成器的完整类型名填写 `--member`。`--registration` 用注册源码的拼写，忽略空白，保留 `bool` 与 `System.Boolean` 等别名差异。可叠加多项。

```powershell
$probe = Join-Path $HOME '.codex/skills/unity-client-dev/scripts/ilr_probe.py'
python -X utf8 $probe --member 'UnityEngine.Transform::Translate(UnityEngine.Vector3,UnityEngine.Space)'
python -X utf8 $probe --member 'UnityEngine.Component::GetComponent<UnityEngine.UI.Toggle>()'
python -X utf8 $probe --member 'UnityEngine.Component::GetComponentsInChildren<UnityEngine.UI.Image>(System.Boolean)'
python -X utf8 $probe --registration 'RegisterMethodDelegate<bool>' --registration 'RegisterDelegateConvertor<UnityEngine.Events.UnityAction<bool>>'
python -X utf8 $probe --registration 'RegisterCrossBindingAdaptor(new CanvasWindowAdapter())'
python -B -X utf8 $probe --audit
python -B -X utf8 $probe --member 'System.Collections.Generic.Dictionary<System.Int32,System.Int32>::TryGetValue(System.Int32,System.Int32&)'
python -B -X utf8 $probe --member 'UnityEngine.Vector2::op_Implicit(UnityEngine.Vector2)->UnityEngine.Vector3'
```

- V1.1 按生成命名空间及真实类声明反查初始化清单，支持类名与文件名不一致。仅存在文件而未被初始化调用时不作为证据。`--audit` 检查直接注册的类、重复或缺失声明和可识别的生成方法参数。退出 1 表示发现定位或解析异常，未接入的孤立声明仅提示。查询单个签名时只以请求项是否命中判定，另看打印的解析限制。
- 参数末尾的 `&` 表示 ByRef，区分 ref 与 out 需查原始方法声明。生成器按返回类型筛选转换运算符时加 `->返回类型`。其他方法仍使用原签名。不同生成器、复杂条件编译或未解析语法需手查，类定位成功不代表其全部成员均已解析。

- 工具只检索指定签名，返回路径和行号。`0` 表示全部找到静态候选，`1` 表示部分或全部未确认，`2` 表示参数、路径或注册结构不支持。它不推导 C# 重载解析，不自动覆盖整个 diff，不评估编译宏、手写方法重定向、字段、裁剪或线上主包。未覆盖时直接核对源码和目标环境。
- 例如本次三仓的生成清单可查到 `Transform.Translate(Vector3, Space)`，不能由此推断 `Translate(Vector3)` 也已注册。若需显式传参，先确认目标坐标空间。`RegisterMethodDelegate<bool>` 和 `UnityAction<bool>` 转换器的命中也不能替代对目标事件方法的核查。
- 本次采样中，`Component.GetComponentsInChildren<Image>(bool)` 仅在 god2d_client 的生成注册路径找到精确候选。其他两仓需另查支持依据，不能直接照搬。分支更新后重新查询。此例只覆盖声明类型 `UnityEngine.Component`，换成 `UnityEngine.GameObject` 要单独核查。

## 交付复核

已有目标包和热更 DLL 时，按 [主包兼容与业务回归](release.md) 核对产物身份、宏、构建证据和程序集使用位置。增量没有新增签名也须复核委托转换、适配器、裁剪和动态路径。

按实际新增调用给出简明结论，包含调用位置、签名、注册或替代依据、验证范围和未确认项。核对目标 ILRuntime 模式下的实际加载、首次调用、回调触发、窗口重开及解绑，必要时核对目标平台和旧主包。检查相关日志，如 `Cannot find Delegate Adapter`、`is not bound!` 或 `ILRuntime not generated binding scripts.`。未能运行时明确标注“仅静态核对”，不要把 C# 编译、Mono 模式运行或脚本命中写成 ILRuntime 实测通过。
