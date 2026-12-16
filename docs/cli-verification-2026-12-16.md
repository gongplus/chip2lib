# CLI 验证记录（2026-12-16）

## 环境

- 旧版：嘉立创EDA(专业版) 3.2.166（D:\lceda-pro，未改动）
- 新版：嘉立创EDA(专业版) 4.1.128（D:\lceda-pro-4.1.128，官网安装包 `lceda-pro-windows-x64-4.1.128.exe`，238,240,936 字节，静默安装）
- 参考工程：官方 `easyeda/using-easyeda-cli-to-design-pcb-with-ai` → `board/rev3-4layer`（prompt-badge 四层板，294 器件），已放至 `references/official-4layer-badge/`

## 验证命令与结果

```powershell
$exe = "D:\lceda-pro-4.1.128\lceda-pro.exe"

# 1) --help 输出（首行）
JLCEDA Pro 4.1.128.eafc08c8
# 命令：open / stop / doctor / session / mode / invoke / functions / doc / format / --mcp

# 2) doctor（无编辑器会话时）
{"ok":true,"value":{"endpoint":"JLCEDAPro07798028","connected":false,...},"durationMs":5}

# 3) 无头打开官方四层参考板
& $exe open --path "C:/Users/18192/Desktop/aipcb/references/official-4layer-badge/prompt-badge-4layer.eprj3" --headless true
{"ok":true,"value":{"sessionId":"ed94e3fb-...","renderId":1,"headless":true},"durationMs":18835}

# 4) invoke 编辑器 API
& $exe invoke --session <sid> --code 'const p = await eda.dmt_Project.getCurrentProjectInfo(); return {ver: eda.sys_Environment.getEditorCurrentVersion(), client: eda.sys_Environment.isClient(), halfOffline: eda.sys_Environment.isHalfOfflineMode()};'
{"ok":true,"value":{"ver":"4.1.128","client":true,"halfOffline":true},"durationMs":5}

# 5) 关闭会话
& $exe session close --session <sid> --destroy
{"ok":true,"value":{"sessionId":"...","status":"closed","headless":true},"durationMs":14}
```

## 备注（实操踩坑）

- **PowerShell 捕获 stdout**：`& lceda-pro --help > out.txt` 会得到空文件；必须用 `| Out-String` 或 `Start-Process -Wait -RedirectStandardOutput`。
- 无头会话 `open` 约 19 秒（首次加载参考板）；`invoke` 毫秒级返回。
- 打开后立刻 `getCurrentProjectInfo()` 可能尚未就绪，应先 `await eda.dmt_Project.waitForReady()`。
- `--mcp stdio` / `--mcp http --port 3030 --token <t>` 可直接当 MCP Server 给 Agent 用。