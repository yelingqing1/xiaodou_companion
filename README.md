# 小豆 MCP 后端

小豆提供知乎热榜、知乎直答和知乎社区搜索。默认使用离线 Mock。配置知乎 Access Secret 后，可将 `ZHIHU_MODE` 切换为 `live`。

三项知乎 CLI 能力均已通过真实响应解析。阶段三默认使用已通过小智语音验证的直答快速档，加入了分段耗时、账号每日额度保护和 Windows 一键启动。阶段二调用记录和脱敏样本见[阶段二实测记录](docs/zhihu-live.md#2026-11-27-实测记录)。

## 本机测试

在项目目录的 PowerShell 中运行离线套件和依赖检查。

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\start.ps1 -Test
```

测试使用本地样例、模拟 CLI 子进程结果和环回 WebSocket，业务接口用量为零。原有用例继续覆盖 Mock 行为、MCP stdio 和官方桥接。

新机器可用 Python 3.12 和 Git 复建环境。桥接使用已核对的官方版本及本地管道清理补丁。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
git clone https://github.com/78/mcp-calculator.git vendor/mcp-calculator
git -C vendor/mcp-calculator checkout --detach c537f71d61fd73b47d6c8955b5df6d3721acf4e4
git -C vendor/mcp-calculator apply ../../vendor/mcp-calculator-cleanup.patch
```

## 配置与启动

1. 在小智控制台打开小豆的 **配置 → 扩展能力 → MCP 接入点**，复制完整的 `wss://` 地址。
2. 在本机项目目录创建或编辑 `.env`，设置 `MCP_ENDPOINT`。知乎凭证按[阶段二开发文档](docs/zhihu-live.md#本机授权)配置。

   ```powershell
   if (-not (Test-Path -LiteralPath '.env')) { Copy-Item -LiteralPath '.env.example' -Destination '.env' }
   notepad .env
   ```

3. 把 `ZHIHU_MODE` 设为需要的模式后运行一键启动。脚本检查或创建虚拟环境，检查所需依赖与官方桥接，Live 模式额外检查本地 CLI 版本和授权状态。添加 `-Check` 只做本机检查。进程环境中的 `MCP_ENDPOINT`、`ZHIHU_MODE` 和 `ZHIHU_ANSWER_MODEL` 优先于 `.env`。知乎凭证由系统凭证库或进程环境提供。

   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File .\start.ps1
   ```

4. 看到 `Successfully connected to WebSocket server` 后，刷新控制台同一智能体的 MCP 工具列表。按 Ctrl+C 停止桥接。连接中断由官方退避循环恢复，HTTP 401 或 403 时检查小智接入点后重启。

## 额度、缓存与耗时

- Live 缓存未命中时才检查并预留该接口的每日免费额度。额度查询按北京时间自然日更新，进程内每五分钟刷新一次。知乎未报告该项剩余额度时暂停对应业务调用。知乎限流后对该能力短暂停止请求。
- `.local/xiaodou/quota.sqlite3` 保存近期每天各接口的本地 CLI 尝试数。超时或断线时也保留预留计数。账号侧实际扣减以开放平台统计为准。
- 热榜缓存五分钟，直答和搜索十分钟，查询缓存各最多 128 条。Live 按模型隔离直答缓存。刷新失败时，同一请求可使用获取后 30 分钟内的 Live 历史，返回 `status: stale`、获取和过期时间，以及非实时说明。缓存随 MCP 子进程重启清空。
- stderr 的 `zhihu_tool` 行记录工具状态、`cache` 以及毫秒单位的 `total_ms`、`cli_ms`、`parse_ms`、`quota_ms`。缓存命中或共享结果的这次调用不会再次启动 CLI。需要实测时先停止 Live 桥接，再运行以下命令。默认每项最多一次业务尝试，成功后测一次本地缓存。附加 `--compare-models` 会在同一题上分别测三档直答，总计最多五次业务尝试。

```powershell
.\.venv\Scripts\python.exe -X utf8 probe_zhihu.py all --measure
```

赛事公示每日免费次数为热榜 100、知乎搜索 5,000、直答 100。小豆按当前账号额度查询结果执行保护。 [赛事能力说明](https://hackathon-s3.event.zhihu.com/) · [账号额度查询](https://developer.zhihu.com/docs?key=quota) · [北京时间重置规则](https://developer.zhihu.com/docs?key=billing_price)

## 小智控制台验收

| 工具 | live 模式对话示例 |
| --- | --- |
| `get_zhihu_hot` | 调用知乎热榜工具，聊聊现在大家在关注的一件事。 |
| `ask_zhihu_zhida` | 调用知乎直答，学生可以怎样用 AI 获得作文反馈？ |
| `search_zhihu` | 搜索知乎上关于 AI 写作业的讨论，分别说说支持有限使用和主张限制的理由。 |

逐条检查对话记录中的工具名、`mode: live`、`success`、`data_source` 和对应资料。热榜应展示最多五条带来源的议题，直答核对 `model: zhida-fast-1p5`、答案及实际提供的链接，搜索核对作者、原文链接与摘要。短时间内重复同一请求应出现 `cached: true`、`realtime: false` 和缓存时间，同时 stderr 不新增 `zhihu_attempt`。若搜索只找到一侧观点，可以说明缺少另一侧资料。恢复一次网络连接后，刷新列表并复测任一工具。

在控制台现有人设下试听输出，确认语音在 80 字以内、3 到 4 句、自然口语，并尽量以追问结尾。MCP 保留资料和依据供模型组织语言。

切回 `mock` 并重启后，用「AI 写作业」复验直答和搜索，本地样例应有 `mode: mock` 和模拟提示。其他 Mock 查询会提示无匹配。

关于官方 CLI 命令、接口契约、错误、缓存和实测样本，请见[阶段二开发文档](docs/zhihu-live.md)。[小智 MCP 接入文档](https://docs.xiaozhi.me/zh/mcp/quickstart.html) · [官方桥接版本](https://github.com/78/mcp-calculator/tree/c537f71d61fd73b47d6c8955b5df6d3721acf4e4)
