# 扫描数据契约

脚本需要 Node 20+，复用指定 MCP server 的 @modelcontextprotocol/sdk 和 yaml 依赖，不联网安装包。脚本默认在 `<project>/Output/ugui-static-performance/<目标名>-<UTC时间>-<随机标识>/` 新建运行目录，自动创建父目录，拒绝覆盖已有运行目录。`--out` 可选，显式传入时保持原有自定义路径行为。HTML、report.json、raw 和其他证据均保存在该运行目录内。
服务器初始化可能创建/刷新项目 .unity-mcp-cache.json，应按实际执行权限处理。

产物：
- raw/*.mcp.txt：完整 MCP standard 输出，不截断；
- nodes.json：直接序列化节点、组件、父级、顺序、所属 Canvas、源 fileID、引用；
- dependencies.json：GUID 身份、路径、材质/字体关键字段及图集候选；
- findings.json：程序规则发现，不代表已确定的性能故障；
- manifest.json：输入、SHA256、错误与覆盖缺口；
- analysis-input.md：模型事实输入及逐节点清单。

nodes.json 中每个节点 id 为项目相对 prefab 路径 + fileID，evidence 为 E00001 等。activeInHierarchy 为布尔或 null；null 表示祖先/实例未解析。组件脚本通过项目及 Library/PackageCache 的 .meta 解析。脚本数量不等于绘制数量。
nested prefab 递归扫描为独立资产，实例覆盖仍列为 gap。统计限定直接序列化数据；存在缺口时不输出最终实例批次数。
图集引用扫描包含文件夹 packable；packed cache 只能作为候选证据，构建页未验证。字体及材质摘要只保留关键字段和依赖 GUID。

report.json：
{
  "measuredDrawCalls": null,
  "summary": "总体判断",
  "findings": [{
    "id": "R001",
    "evidenceIds": ["E00001"],
    "nodeIds": ["Assets/...prefab:123"],
    "category": "batching",
    "confidence": "confirmed",
    "finding": "具体事实",
    "recommendation": "动作与理由",
    "artImpact": {
      "evidenceLevel": "unverified",
      "evidence": "仅核对序列化属性，未查看最终画面",
      "preserve": "保留奖励品质辨识和文字可读性",
      "tradeoff": "若统一描边会改变外观，需美术确认"
    },
    "implementationSteps": ["列出具体节点或材质的修改步骤"],
    "rollback": "若品质难以辨识，恢复原材质引用",
    "conditions": [],
    "validation": ["资源复查步骤"]
  }],
  "targets": [{
    "name": "可选条件性目标",
    "value": 6,
    "metric": "materialTextureGroups",
    "formula": "1 + 2 + 3",
    "conditions": ["单纹理页等"],
    "evidenceIds": ["E00001"]
  }]
}
category：batching/cpu/gc/overdraw/memory/data-quality。
confidence：confirmed/conditional/unknown。
目标字段可以为空数组，禁止为凑数字补值。验证脚本检查引用、类型和静态范围；事实推理是否正确仍须人工/模型复核。

## report.json v2

新报告顶层增加 schemaVersion: 2，扫描结构不变；无版本或版本 1 兼容旧报告。
每个 finding 增加以下字段：

- layoutChange：status、reason；适用时另有 before、after，写完整路径及修改前后结构。
- codeChange：status、reason、evidenceLevel、sources；适用时另有 proposal，说明职责、数据流、触发和释放。
- risks：至少一个对象，含 trigger、impact、mitigation、validation、rollbackTrigger。

status 为 proposed/conditional/not-applicable，reason 必须非空。
非 not-applicable 时 before/after 或 proposal 必填。
evidenceLevel 为 scan-only/source-inspected，sources 为数组。
source-inspected 至少含一项 {path, line, sha256, observation}，line 为正整数，
sha256 为文件内容 SHA256。校验只检查结构，证据真实性仍须核对。
scan-only 不得写成已确认代码缺陷。data-quality 可描述缺口导致误改的风险。
