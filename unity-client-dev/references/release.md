# V2.0.3 主包兼容与业务回归

适用于 GameEx。先按 [ILRuntime 预检](ilruntime.md) 在写代码前确认可用能力，再按 [编译验证](verification.md) 和 [架构复核](architecture.md) 核对变更。Roslyn 查源代码调用关系，Cecil 查特定构建中实际保留的 IL。两者都不能替代目标包实测，均不改变授权与设计审核要求。

## 1. 固定基线与比较范围

在项目根运行。只使用受信的本机工具链。使用工程外的独立目录保存每个版本的原始 DLL、主包、证据与报告。读取时会复核原路径和哈希，正式基线应先归档原件，避免 Output 或 GameData.bytes 被覆盖。这里用本地调试构建举例，渠道与版本应从构建记录核实。

~~~powershell
$s = "$HOME/.codex/skills/unity-client-dev/scripts"
$r = "$HOME/.codex/reports/unity-client-dev/$([guid]::NewGuid())"
$probe = "$s/release_probe.py"
python -B -X utf8 $probe index --dll Assets/ILR/GameData/GameData.bytes --out "$r/hotfix.json"
foreach ($channel in 'guanwang','myjq') {
    $apk = "Output/proj.android_studio/officialLauncher/build/outputs/apk/$channel/debug/officialLauncher-$channel-debug.apk"
    $metadata = Get-Content -Raw -Encoding UTF8 (Join-Path (Split-Path $apk) 'output-metadata.json') | ConvertFrom-Json
    $entry = @($metadata.elements | Where-Object outputFile -eq (Split-Path $apk -Leaf))
    if ($entry.Count -ne 1 -or $metadata.variantName -ne "${channel}Debug") { throw "核对渠道与构建记录" }
    $version = "$($entry[0].versionName)+$($entry[0].versionCode)"
    python -B -c "import sys,zipfile; z=zipfile.ZipFile(sys.argv[1]); sys.exit(int('lib/arm64-v8a/libil2cpp.so' not in z.namelist()))" $apk
    if ($LASTEXITCODE -ne 0) { throw "请核对主包架构与后端" }
    python -B -X utf8 $probe package --artifact $apk --platform Android-arm64-IL2CPP --version $version --channel "$channel-debug" --out "$r/$channel.json"
}
$targets = @('--current', "$r/hotfix.json", '--package', "$r/guanwang.json", '--package', "$r/myjq.json")
python -B -X utf8 $probe compare @targets --out "$r/full.json"
python -B -X utf8 "$s/regression_probe.py" @targets --isolated --out "$r/cases.json"
~~~

- [release_probe.py](../scripts/release_probe.py) 的 --root 放在子命令前。index 支持 --csi、--cecil 指向已安装 VS Roslyn 和对应 Unity.Cecil.dll。只读元数据和方法体，不加载游戏。当前源码不可用时加 --no-source。
- 有前一版热更时，先对其独立 index，再给 compare 加 --previous 旧索引。分别输出全量和增量。addedUses 保留旧签名按调用方法增加的次数，忽略 IL 偏移漂移，同一方法内等次数的实参和顺序变化需自行复核。不能凭增量为空推断存量兼容。
- rows 的完整键用于匹配。成员、字段操作、类型操作、委托候选、外部基类或接口候选、动态调用分别标记。sites 为调用点或派生类。localSource.registrations 按手写重定向、委托、转换器、适配器、值类型分列。candidates 仅是当前生成绑定同形线索。不能静态穷举字符串反射、隐式转换路径、外部回调、裁剪、宏分支、所有元数据及运行参数。复核手写注册、泛型实参和实际入口。
- 读写失败或无效输入返回 2。输出仅允许工程外全新 JSON。compare 默认同步核对全量，任何目标明确不支持、缺少原件、来源未确认、新使用位置或新增元数据均返回 1。即使 delta 为空也查 fullReview。0 只表示原件与声明一致且所选检查未触发关注项。compare 加 --compat 可保留旧版只看所选范围与声明的退出码，不改变报告，不能用于发布判断。

## 2. 导入目标主包能力

查看 fullReview.dynamicSites 区分类型句柄、反射访问、间接调用和其他元数据候选。先看新增反射访问和间接调用，再核实类型与元数据。分类不减免任何主包核对。

另查索引的 references、metadataTypes 及增量报告 metadataChanges。这两组覆盖程序集引用和 TypeRef 表，包含只出现在声明或特性中的外部类型。新增项需复核，增量命令也会返回 1。这些元数据项不计入调用点能力统计。

package 默认 defines 为 null，表示未知。按目标构建记录逐个加 --define UNITY_ANDROID 等参数，只有明确无宏的样本才能用 --no-defines。先生成目标记录，把其 target 原样复制到证据文件，再用相同参数加 --proof 证据文件生成新记录。不能从版本号、当前工程、APK 文件名或相邻渠道推断能力。

~~~json
{
  "schema": 1, "kind": "capability-evidence",
  "target": {"sha256": "主包实际哈希", "version": "1.0.0+10000", "platform": "Android-arm64-IL2CPP", "channel": "guanwang-debug", "defines": ["UNITY_ANDROID"]},
  "claims": {
    "member|替换为完整依赖键": {"state": "supported", "basis": "registration", "location": "归档构建清单路径及行号"}
  }
}
~~~

人工检查来源后填 supported 或明确的 unsupported。basis 取 registration、builtin、runtime。运行证据另填 hotfix_sha256，动态调用只接受 runtime，支持声明还要逐项列出实际覆盖的 sites。未提供、热更哈希不符或动态位置覆盖不足保留 unknown。记录中的证据按 targets 数组顺序对应。common 表示全部明确支持，partial 表示同时出现支持和不支持，blocked 表示有明确不支持且没有支持。判定仅新包支持时逐包核对 states。

脚本复核文件哈希和声明关联，不能认证提供者或判定外部材料是否真实、完整。APK 采用 IL2CPP 时需另取匹配的构建清单和运行证据。不要把空白清单解释为缺少绑定。

## 3. 回归与复测

**核对原件**　能力声明中可增加 source 对象，含与下方 log 相同的 path、size、sha256 三个字段。其指向独立的构建导出 JSON，schema 为 1，kind 为 capability-source，target 与声明相同，claims 含对应签名及一致的证据条目。原件必须来自实际构建或运行归档。只有 location 的记录仍可查询，标为 declared_only。source_matched 仅证明导出记录匹配，不能证明外部记录真实或替代审核。原件变化、跨工程记录会被拒绝。旧索引或包记录缺 project 时请在原工程重新生成。主包和热更原路径的哈希会再次核对。

[regression_probe.py](../scripts/regression_probe.py) 默认只整理 [九个场景与协议片段](../assets/regression-cases.json)，不启动 Unity、不向服务器发送请求。样例为脱敏最小字段，场景断言是待验证的业务期望。按每个场景重置账号、时钟、请求计数和 UI，以模拟通信按 steps 驱动。奖励内容由测试替身处理。禁止接入真实领奖、支付或扣费。现有工程缺少可控测试入口时保留未运行，按项目审批流程另行处理接入。

--isolated 仅对受信的 god2d_client 执行。使用 VS csc、匹配 Unity 的 Mono、Library 下 Editor ILRuntime 和 com.ourpalm.ilruntime@2.1.0，在临时目录编译 [固定样本](../scripts/offline_cases.cs.in) 与 [宿主](../scripts/offline_host.cs)。仅验证当前签到进度、累计资格表达式和动作映射，使用最小替身，不加载目标游戏 DLL。源码片段变化或环境不支持时报告 unavailable，复核后再更新样本。不能据此断言源码与待发 DLL 一致。

在可控 Play Mode 或指定主包的 ILRuntime 环境运行对应场景，记录真实观测和独立日志。给命令追加 --evidence 运行记录路径，可重复，输出用新路径。以下各占位值均需换成实测数据。suite_sha256 取首次报告中 suite.sha256。目标包用 ilruntime，platform 必须和目标一致。编辑器用 playmode 并省略 package_sha256。build 填实际构建号或提交标识。

~~~json
{
  "schema": 1, "kind": "runtime-run", "mode": "ilruntime",
  "hotfix_sha256": "热更哈希", "package_sha256": "主包哈希", "suite_sha256": "样例文件哈希",
  "environment": {"unity": "2021.3.23f1", "platform": "Android-arm64-IL2CPP", "device": "测试设备编号", "build": "构建标识", "transport": "mock"},
  "log": {"path": "C:\\reports\\run.log", "size": 123, "sha256": "原始日志哈希"},
  "cases": {"reward.day": {"tab": "signDay", "requests": 2, "mergedBeforeCallback": true, "popups": 1}}
}
~~~

示例中的两次请求应判失败。缺字段、未知观测键、异常或交易计数不符合要求均失败，未提交用例为 not_run。仅提交旧格式观测和文本日志的匹配项标记 reported_only，必须人工核对。默认有失败、仅填报、未执行或来源不明时返回 1。--compat 仅兼容旧填报与缺失工程标记的退出语义，仍拒绝混用证据。兼容性与业务结果分开报告。

### 运行批次和结构化日志

实测导入在 runtime-run 增加非空字符串 batch_id。log 指向独立的结构化原件，含相同的 schema、batch_id、mode、hotfix_sha256、suite_sha256、environment 和对应的 package_sha256，kind 为 runtime-log。原件的 cases 按场景标识分组。下例仅说明一个场景记录的结构。

~~~json
{
  "reward.day": {
    "start": 1, "end": 12, "request_ids": ["mock-001"],
    "exceptions": 0, "network_requests": 0, "transactions": 0,
    "observed": {"tab": "signDay", "requests": 1, "mergedBeforeCallback": true, "popups": 1}
  }
}
~~~

start 和 end 为同一日志中的起止事件序号，区间不可重叠。request_ids 仅记本场景断言统计的模拟请求。领奖按 requests、跨天按 detailRequests、重连按 paidRequests 校验 ID 个数。三个独立计数分别代表未处理异常、真实网络请求和真实交易，必须为整数 0。observed 与填报值必须完全一致。相同目标允许同批次、同构建、同环境的不同场景分片导入。不同目标不能共享日志。跨环境应独立出报告。该工具只校验已有记录，不会创建运行证据或推导授权。
