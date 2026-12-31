---
name: unity-prefab-parser-mcp
description: Use the local Unity Prefab Parser MCP to browse Unity projects and analyze .prefab, .unity, and .asset files.
---

# Unity Prefab Parser MCP

Use the `unity-prefab-parser` MCP tools. The configured server runs `D:\Nodejs\node.exe` with `D:\WorkSpace\unity-prefab-parser-mcp\dist\index.js`.

Find the Unity project root containing `Assets` and `ProjectSettings`. Call `init_unity_project` with `projectPath` when its cache is absent or stale; each project stores its own `.unity-mcp-cache.json`. Use `force: true` for a requested rescan or substantial asset changes.

Use `browse_unity_project` with `projectPath`, `list_unity_assets` with an absolute `directory`, then `parse_unity_file` with an absolute `filePath`. For concise analysis pass `config: {"preset":"compact"}`; choose `standard` when reference details matter or `minimal` for structure only. `parse_unity_prefab` is a deprecated alias.

Parser output omits some defaults and null references. Read the serialized source when exact raw values matter.
