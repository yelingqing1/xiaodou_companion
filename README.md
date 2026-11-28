# 小豆（XIAODOU）—— 桌面思辨语音伴侣

> 知乎黑客松 S3 ｜ 赛道二：AI × 陪伴与交互（软硬结合方向）

「小豆」是一只住在书桌上的原创北极狐桌面语音伴侣（独立原创形象，刻意区别于知乎官方吉祥物“刘看山”，规避 IP 授权风险）。它不做端水客服或纯闲聊摆件，而是接入真实知乎热榜与知乎直答能力的**桌面思辨搭子**——能记住你的立场、温和“抬杠”追问，并在聊到陌生概念时用大白话加生活类比当场讲透。

- **真机 Demo 视频**：待补充（装壳封装后上传一镜到底实拍）
- **开发日志与实测记录**：[知乎接入与阶段三实测记录](docs/zhihu-live.md)
- **小豆系统人设与语音约束**：[prompts/xiaodou_prompt.md](prompts/xiaodou_prompt.md)

---

## 核心交互与两大场景

1. **热榜思辨**：语音速报 2～3 个知乎争议热榜 → 用户选话题表态 → 小豆记住立场并抛出反方视角温和“抬杠”追问。
2. **随时直答**：对话中随时打断追问陌生关键词 → 调用知乎直答输出大白话结论与生活类比 → 结合大学生日常场景延展现实影响。

**语音播报四条硬约束**：
- **纯自然口语**：严禁输出 Markdown 符号（`**`、`#`、`-`、序号）及括号动作描写，防止 TTS 误读。
- **严格控长**：单次回复控制在 3～4 句、80 字以内。
- **先结论后类比**：解释陌生概念时先给大白话结论，再用生活类比讲透。
- **结尾抛短反问**：每轮末尾带一个简短反问，自然牵引多轮思辨。

---

## 四层「快慢双系统」架构

| 层级 | 模块 | 核心职责与关键约束 |
| :--- | :--- | :--- |
| **L1 桌面终端** | ESP32-S3-N16R8 免焊接成品板 | 16MB Flash + 8MB PSRAM，板载数字麦、功放、独立腔体喇叭、OLED 屏与侧边物理唤醒键；采用**轻按侧边物理键唤醒**（防宿舍环境误触，交稿前不重刷固件破坏原厂引脚映射），需连接 2.4 GHz WPA2 个人热点。 |
| **L2 云端快系统** | 小智云端（`xiaozhi.me`） | 主力模型 Qwen 3.6（备选 DeepSeek V4，待盲听对比定版），普通话「天才童声」，人设精简至 911 / 2000 tokens，负责低延迟意图识别、工具路由、立场记忆与口语改写。 |
| **L3 MCP 桥接层** | 本地 Python FastMCP 服务 | `run_xiaozhi.py` + `zhihu_mcp.py` 通过开源桥接连接云端；收敛暴露 `get_zhihu_hot`、`ask_zhihu_zhida`、`search_zhihu` 三个工具，内置摘要截断清洗、SQLite 每日额度保护、进程内缓存与超时降级。 |
| **L4 知乎慢系统** | 看山工作台 / `zhihu-cli` | 已切至 `ZHIHU_MODE=live` 真实知乎数据模式，默认使用快速直答档 `zhida-fast-1p5`。 |

---

## 开源复用与团队自研边界披露

项目遵循知乎黑客松合规复用与如实披露原则，组件边界划分如下：

| 类别 | 具体模块 | 说明 |
| :--- | :--- | :--- |
| **合规复用底座** | ESP32-S3-N16R8 成品开发板、开源小智固件 | 现成开源硬件与端云语音链路底座，主动砍掉舵机、摄像头与自研 PCB，聚焦交互闭环。 |
| **合规复用底座** | 上游桥接 [`78/mcp-calculator`](https://github.com/78/mcp-calculator/tree/c537f71d61fd73b47d6c8955b5df6d3721acf4e4)（`mcp_pipe.py`） | 锁定官方提交版本并附加本地清理补丁，用于建立 WebSocket MCP 通道。 |
| **团队独立自研** | `zhihu-cli` 的 Python FastMCP 封装与清洗层 | 工具契约解析、摘要字数收敛、本地 SQLite 每日额度保护、进程内缓存及 30 分钟历史兜底（`status: stale`）。 |
| **团队独立自研** | 实时语音延迟压测与模型档位权衡 | 真机排障定位 30s 超时墙与“有字无声”问题，完成三档直答毫秒级对比并固化 `zhida-fast-1p5` 默认档。 |
| **团队独立自研** | 「小豆」思辨交互设计与实体外壳改造 | 482 tokens 思辨人设与四条语音约束 Prompt 调优、硬件物理唤醒交互定义及桌面外观封装改造。 |

---

## 关键工程突破：三档延迟实测与缓存优化

接入真实知乎 `live` 接口后，我们在真机上遇到默认 Agent 档直答卡在 26～30 秒导致**“OLED 有字无声”**或直接触发 `network_error`（退出码 5）的问题。通过补齐毫秒级耗时日志并对比三档直答模型，最终将默认直答切换为快速档 `zhida-fast-1p5`，把耗时压降超 70%，恢复稳定语音播报。

| 测试能力 / 直答档位 | 阶段三后端总耗时 | 缓存命中耗时 | 硬件端实测表现 | 当前结论 |
| :--- | :---: | :---: | :--- | :--- |
| 知乎热榜（`get_zhihu_hot`） | 808.8 ms | 0.089 ms | 0.5s～1.1s 响应，屏显与播报流畅 | 保留作高频热榜入口 |
| 社区搜索（`search_zhihu`） | 889.8 ms | 0.064 ms | 0.7s 响应，链路稳定 | 保留作快速检索通道 |
| 知乎直答 · 快速档（`zhida-fast-1p5`） | 8.55 s | 0.065 ms | **7.0s / 7.7s 稳定完整播报**（退出码 0） | **设为「小豆」默认直答模型** |
| 知乎直答 · 深度思考档（`zhida-thinking-1p5`） | 12.25 s | 0.071 ms | 偏慢，留作按需切换备选 | 环境变量可选切换 |
| 知乎直答 · Agent 档（`zhida-agent`） | 30.20 s（网络错误） | — | 26.1s / 29.0s“有字无声”；30.2s 报错退出码 5 | 撞实时语音 30s 超时墙，弃作默认 |

**硬件通电实拍**：

![小豆硬件通电实拍图](docs/images/hardware_demo.jpg)

**优化前（默认 Agent 档逼近 30s 超时墙）**：

![优化前：默认 Agent 档逼近 30s 超时墙](docs/images/log_before_29s.jpg)

**优化后（切换 `zhida-fast-1p5` 压至 7s）**：

![优化后：切换 zhida-fast-1p5 压至 7s](docs/images/log_after_7s.jpg)

> 完整分段耗时、CLI 契约与脱敏样本见 [docs/zhihu-live.md](docs/zhihu-live.md#2026-11-27-阶段三后端实测)。

---

## 单台硬件原型 BOM 表

| 序号 | 物料名称 | 规格说明 | 数量 | 单价（元） | 备注 |
| :---: | :--- | :--- | :---: | :---: | :--- |
| 1 | ESP32-S3 成品开发板套装 | N16R8 成品板（含麦/功放/喇叭/OLED/物理键）+ Type-C 供电线 | 1 套 | 113.50 | 已采购，整套实付价 |
| 2 | 外观封装件 | 北极狐玩偶 / 极简桌面小盒（二选一） | 1 个 | 待定 | 采购装壳后补齐 |
| 3 | 结构辅助耗材 | 主板绝缘硬卡片、固定胶水/魔术贴等 | 1 批 | 待定 | 采购装壳后补齐 |

*注：以上仅统计单台原型一次性硬件物料成本，不含云端大模型 Token 与接口调用费。*

---

## 团队分工（2 人 Fast-MVP）

- **角色 A（终端体验负责人）**：硬件采购、配网与设备绑定、小智控制台人设与口语约束调优、实体外观封装、真机实测与 Demo 拍摄、《产品计划书》撰写。
- **角色 B（上游工具链负责人）**：Python FastMCP 服务开发、`zhihu-cli` 真实接口接入与清洗、额度保护/缓存与一键启动脚本、自动化测试与后端耗时压测。

---
## 后端部署与联调说明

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
