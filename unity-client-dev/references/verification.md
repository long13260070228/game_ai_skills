# GameEx 任务起点、范围与隔离编译

在目标工程根执行。以下命令使用同一个 PowerShell 会话。跨会话保留起点文件的绝对路径和计划文件清单。脚本路径相对本 Skill，示例使用用户默认安装位置。

## 实施前

通过 [OpenSpec](openspec.md) 实施时，计划范围包含本次确实会更新的任务文档与代码路径。范围检查把 openspec/changes 和 openspec/specs 下的 Markdown 识别为文档，计划外变动与起点已有改动仍分别提示。按真实实现独立核对授权与设计审核。

按任务意图和准确文件名调整示例。只做范围评估时可单独运行 [change_scope.py](../scripts/change_scope.py)。开始实际实施前先用 [client_probe.py](../scripts/client_probe.py) 记录起点。

```powershell
$toolsDir = Join-Path $HOME '.codex/skills/unity-client-dev/scripts'
$plan = @('Game/Scripts/Window/Windows/UISignWin.cs')
$intent = 'fix'
$start = @(python -B -X utf8 "$toolsDir/client_probe.py" --snapshot)
if ($LASTEXITCODE -ne 0) { throw '无法记录起点，需确认替代对比基准' }
$start
$baseline = $start[-1]
python -B -X utf8 "$toolsDir/change_scope.py" --intent $intent --plan @plan
```

- 按实际职责选 fix（局部修复、等价重构或小优化）、feature（新功能）、major（重大变更）、shared（公共能力）、framework（框架）、registration（仅按既有机制登记）、unknown（待核实）。混合任务分别核实，不能用 registration 覆盖通用行为变更。
- 范围工具退出 0 表示未识别出需关注项，1 表示需核对授权、审核、范围或归属，2 表示输入或环境不支持。任何结果都需按 [审核判断表](design-review.md) 看真实职责。路径和词干引用是线索，需核对声明、调用方、基类和外部契约。不能把同名引用数当成正式调用方数。授权和审核分开记下实际确认内容。
- 起点文件由 [worktree.py](../scripts/worktree.py) 在系统临时目录创建，保存根目录、分支、HEAD、Git 非干净文件名、状态、索引信息、内容指纹与编译问题，不保存源码。它无法恢复文件。任务完成后可清理该次临时文件。Git 忽略项、未落盘编辑和起点前已提交的变更另查。工程根和 Git 根须一致。
- 在已修改文件继续工作前另读已有 diff。起点与结束同一路径发生变化时需人工界定归属。切换 HEAD、分支或工程后不能沿用快照。无快照先核实比较基准，不能在完成后补拍并据此声称无变化。

## 交付前

```powershell
python -B -X utf8 "$toolsDir/client_probe.py" --compare $baseline
python -B -X utf8 "$toolsDir/change_scope.py" --intent $intent --plan @plan --compare $baseline
```

- 计划路径均为工程根相对文件名，移动项同时填写旧、新路径。对比模式按实际变化重新分类，列出超出计划的文件。漏传计划时无法证明计划内。范围工具不会阻止编辑器写入或记录批准。实施中如有实质扩围，先暂停相关实现，补齐审核或授权。
- 编译对比退出 1 表示新增显式编译清单差异，0 表示未见新增差异，2 表示检查无法完成。核对触及的历史项、已消失项及同名类型候选。候选使用声明文本，需复查宏、嵌套、命名空间和 partial。没有自动补入或移除文件的操作。全量检查仍用 `--check`。

## 隔离编译

```powershell
python -B -X utf8 "$toolsDir/build_verify.py" --dry-run
if ($LASTEXITCODE -eq 0) { python -B -X utf8 "$toolsDir/build_verify.py" }
```

[build_verify.py](../scripts/build_verify.py) 适用于可信的传统 GameEx 工程和 Windows MSBuild。支持 `--msbuild` 指定可执行文件，`--configuration Debug` 或 `Release` 单独验证配置。默认两种均跑。预检核对显式输入和已知部署形式，不检测编译器能否实际编译。遇到自定义导入、未知目标、动态输入或缺引用时先查明原因，不回退为直接构建原工程。

脚本只将已识别的配置、引用和编译源加入临时工程，保留源文件位置，跳过 CopyHotFixGameData、已知 PostBuildEvent 和发布。每个配置分别检查 DLL、PDB，退出后清理临时产物。比较 Assets/ILR/GameData 与 Game/Output 直属文件哈希，变化时先查并发构建，不自动还原。退出 0 表示所选操作通过，1 表示编译或产物失败，2 表示流程无法完成。隔离编译不覆盖自定义构建、资源导入、打包发布、目标主包运行或真机行为。

## 工具维护

V2.0.1 起，范围检查默认用 Debug 的 Roslyn 声明解析已有热更文件，可用 `--configuration Release` 复核另一配置。列出 partial 各部分与当前文件成员的调用位置，单个成员最多展示 5 处。嵌套 Utils、Utility、UI、Common、Shared、Components 按共享目录判断。解析不完整须人工核实，缺失文件另查旧版本。文件名命中数不能代替真实引用。按实际职责核实第 6 项，不得从该脚本推断已获授权。

清单检查拒绝 Exclude、条件、动态及带额外元数据的 Compile。仅修改无关工程项不会将全部存量问题标为触及。在 Windows 唯一对应的大小写差异单独提示，真正的重命名仍需检查旧、新两端。

修改脚本后运行 `python -B -X utf8 -m unittest discover -s "$toolsDir/../tests" -v`。测试使用临时目录与独立 Git 仓库。另在目标工程复查绑定正反例、增量检查与两种编译配置。
