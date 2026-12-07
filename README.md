# 小豆（XIAODOU）—— 桌面思辨语音伴侣

> **知乎黑客松 S3 ｜ 赛道二：AI × 陪伴与交互（软硬一体）**  
> **不是又一个套壳桌宠，而是帮书桌专注者 3 分钟离屏思辨的知乎物理入口。**

- **产品计划书（V5.0）**：[在线预览 PDF](docs/xiaodou-product-plan-v5.0.pdf) · [PPTX 源文件](docs/xiaodou-product-plan-v5.0.pptx)（13 页完整架构、实测与商业账本 · [知乎黑客松作品广场](https://www.zhihu.com/hackathon/project/60151)）
- **真机 Demo 视频**：[Bilibili 一镜到底装壳真机实拍（BV1kvC3zcEFn）](https://www.bilibili.com/video/BV1kvC3zcEFn/)
- **11-28 裸板五组验收 & 12-06 装壳复测报告**：[docs/acceptance-2026-11-28.md](docs/acceptance-2026-11-28.md) · [12-06 装壳脱敏日志](docs/logs/2026-12-06-assembled-live.txt)
- **知乎接入与阶段三压测日志**：[docs/zhihu-live.md](docs/zhihu-live.md)
- **实装外壳与 3D 打印包**：[结构说明](hardware/shell-v0.4.1/README.md) · [V0.4.2 后盖与圆尾装配说明](docs/shell-v0.4.2.md) · [V0.4.2 两件补打包](https://github.com/yelingqing1/xiaodou_companion/releases/tag/v0.4.2) · [V0.4.1 基础打印包（3MF / STL / 试片 / GLB）](https://github.com/yelingqing1/xiaodou_companion/releases/tag/v0.4.1)
- **小豆系统人设与语音约束**：[prompts/xiaodou_prompt.md](prompts/xiaodou_prompt.md)
- **核心开放能力**：`zhihu-cli 0.6.3`（热榜 `get_zhihu_hot` / 搜索 `search_zhihu` / 快速直答 `ask_zhihu_zhida`） · DeepSeek V4 · 刘看山非商用共创 3D 外壳

![小豆装壳成品桌面实拍图](docs/images/xiaodou_assembled_desk.jpg)

*(上图为装壳成品桌面实拍，样机使用 V0.4.1 主体搭配 V0.4.2 平背后盖：**已完成深圳大学图书馆 3D 打印、主板装壳、声学复测与 12-06 装壳真机实拍**，装壳后正面全无屏、零屏幕光污染。)*

---

## 产品定位与两大核心场景

项目灵感源于平时跨财新、南方周末、晚点、三联等主流媒体用 AI 筛选要闻与提炼观点的日常习惯——相比分散的单一媒体，知乎自带**“真实热议分歧 + 社区多方观点 + 结构化直答”**闭环。在书桌专注学习、编码或阅读间隙，解锁手机刷 3 分钟知乎极易被红点与推荐流劫持半小时；同时大量 AI 硬件踩中“一次性卖断硬件、云端 API 无限扣费”的亏损陷阱。因此我们将知乎三件套装进百元无屏桌面实体硬件：

1. **热榜思辨（晨间 / 课间 3 分钟）**：支持「小豆小豆」近场语音唤醒连续多轮对话，并配 3 根长杆推杆传导物理侧键一键唤醒与随时打断——速报 2～3 个知乎争议热榜 → 用户选话题表态 → 小豆记住立场并拉取反对派视角温和“抬杠”追问，聊完静置自动休眠，不与手机 App 抢时长。
2. **随时直答（编码 / 读论文卡壳）**：对话中随时打断追问陌生专业词（如实测触发的“霸王条款”“边际效应递减”）→ 调用知乎快速直答输出“直白结论 + 生活类比”，不切屏即可听懂。
3. **无屏亦可溯源、可回访**：MVP 阶段通过**听觉署名**（工具 `notice` 提醒口语自然带出知乎信源锚点，绝不拿 AIGC 冒充真人）+ **本地 MCP 桥接同步记录原帖标题与安全 `https://` 直达 URL**（`.local/xiaodou/session_links.md`）实现双向回流；中期接入知乎 OAuth 2.0 推送站内回访卡片并沉淀“想法”草稿。

**语音播报与资料铁律**：
- **纯自然口语**：严禁输出 Markdown 符号（`**`、`#`、`-`、序号）、网址、工具字段名及括号动作描写，防止 TTS 误读。
- **听觉署名与分层控长**：调用热榜/搜索/直答时自然点出知乎来源；**日常快路交锋严控 ≤80 字纯自然口语（12-06 装壳实拍 R2 实测 72 字），深度直答按需展开核心结论与反问**（兼顾清晰度与压低 TTS 账单）；工具给定收口话术或 `speech` 原话直出时说完即停。
- **先结论后类比**：解释陌生概念时先给直白结论，再用生活类比讲透，结尾抛短反问自然牵引多轮思辨。
- **真实时效与熔断兜底**：明确区分实时（`realtime`）、缓存（`cached`）与历史兜底（`stale`）；15 s 超时或报错按约定口语圆场，本轮不重试、不换工具，严禁编造出处。

---

## 四层「快慢双系统」架构与交付边界

![小豆快慢双系统四层架构图](docs/images/architecture_4layer.png)

| 层级 | 模块 | 职责分工（LLM 语义 vs. 确定性代码兜底） |
| :--- | :--- | :--- |
| **L1 桌面终端** | ESP32-S3-N16R8 免焊接成品板 + V0.4.1 主体与 V0.4.2 平背后盖 | **物理与语音双门控**：16MB Flash + 8MB PSRAM，集成数字麦/功放/独立腔体喇叭/调试 OLED 与微动开关；装壳为 **180 mm 立姿一体无屏交互**，**支持「小豆小豆」近场语音唤醒连续多轮对话，并配 3 根长杆推杆传导物理侧键一键唤醒与随时打断**（交稿前不重刷固件破坏原厂引脚映射），连接 2.4 GHz WPA2 Wi-Fi（免网页二次认证，推荐手机热点）。 |
| **L2 云端快系统** | 小智云端（`xiaozhi.me`） | **LLM 边界**：主力模型定版 **DeepSeek V4**（较 Qwen 3.6 口语自然度与思辨追问更稳），普通话「天才童声」，人设精简至 911 / 2000 tokens；承接 **55% 上下文交锋与常识轮次（3–5 s）** 与日常快路 ≤80 字口语改写，兼顾节奏与算力降本。 |
| **L3 MCP 桥接层** | 本地 Python 3.12 FastMCP 服务 | **确定性代码兜底**：`run_xiaozhi.py` + `zhihu_mcp.py` 收敛暴露 `get_zhihu_hot`、`ask_zhihu_zhida`、`search_zhihu`；内置 15 s 总预算熔断、**100 次/天 SQLite 配额门控**、进程内 TTL 与 30 分钟 `stale` 缓存、`<0.5 ms` 摘要清洗，以及异常隔离的**本机原帖留链**（`.local/xiaodou/session_links.md`，不阻塞语音主链路）。 |
| **L4 知乎慢系统** | 看山工作台 / `zhihu-cli 0.6.3` | 已切至 `ZHIHU_MODE=live` 真实知乎数据模式，固化快速直答档 `zhida-fast-1p5`。 |

### 真实交付状态矩阵（Real vs. 规划）
- **Real 已实测（装壳成品闭环）**：已完成 **ESP32-S3 裸板 5 组 20 轮 `live` 全链路验收**、**深圳大学图书馆 免费 3D 打印（V0.4.1 原包为 5 份切片、7 个正式件）**、**主板装壳与近场声学复测**，以及 **2026-12-06 装壳成品真机实拍四轮全链路复测**（11-28 与 12-06 脱敏日志全量开源）。
- **Planned 赛后 1–3 月**：赛后 1 个月将 FastMCP 上云彻底脱离 PC 并上架**知乎 AI Works 广场**；接入知乎 OAuth 2.0 推送站内回访卡片与“想法”草稿；固件升级端侧 VAD 静音过滤与直答过渡提示音。

---

## V0.4.1 外壳硬件交互、裸板接线与五态无屏反馈

V0.4.1 结构采用 **180 mm 立姿外壳**，USB-C 供电线从脚底后引防绊线；**支持「小豆小豆」近场语音唤醒连续多轮对话，并配 3 根长杆推杆传导物理侧键一键唤醒与随时打断**（正对人物正面视角：右侧上方=复位、右侧下方=唤醒/打断、左侧下方=音量下键），两侧按键下方各布置 6 个近场拾音孔（共 12 孔，推荐 30–50 cm 对向拾音）。详细分件参数、8 项辅料、装配步骤与几何/切片预检报告见 [hardware/shell-v0.4.1/README.md](hardware/shell-v0.4.1/README.md)，V0.4.1 基础打印包 `xiaodou-shell-v0.4.1.zip` 请前往 [GitHub Release v0.4.1](https://github.com/yelingqing1/xiaodou_companion/releases/tag/v0.4.1) 下载。复打现用样机时，选用基础包的主体、支架、底盖和三根推杆，后盖与独立圆尾取自 [V0.4.2 补打包](https://github.com/yelingqing1/xiaodou_companion/releases/tag/v0.4.2)。

| 交互状态 | 装壳无屏态（成品实态） | 裸板调试 OLED | 声学与防呆机制 |
| :--- | :--- | :--- | :--- |
| **待机休眠** | 正面全无屏、无灯珠光污染 | 聊完静置自动休眠，OLED 息屏省电 | 静置休眠 + 物理侧键/语音词双唤醒 |
| **唤醒倾听** | 说出「小豆小豆」近场唤醒或短按右下唤醒键即开聊，播报中再按立即可打断 | OLED 显示圆脸表情 +「聆听中…」 | 长杆推杆外帽设硬止挡，防误触且保护微动开关 |
| **检索知乎** | 热榜/搜索 `<1 s` 接话；直答后端均值 `5.35–6.48 s` | 显示工具请求交互状态 | 15 s 语音工具总预算熔断，快速档压缩等待 |
| **播报回答** | 背盖腔体喇叭「天才童声」口语输出 | 同步滚动字幕 | 日常快路 ≤80 字（实测 72 字），深度直答按需展开核心结论与反问 |
| **超时断网** | 15 s 熔断，播固定圆场“这题暂时没查到……” | 提示收口话术 | 单轮不重试防卡死；刷新失败可降级 30 分钟 `stale` 缓存 |

**裸板通电接线留证与 V0.4.1 外壳结构预览**：

![小豆硬件裸板通电接线留证](docs/images/hardware_demo.jpg)
![刘看山原型 5 件套 3D 切片总览](docs/images/shell_5parts_preview.png)

*(注：上图 01 号卡片原标注“坐姿”为笔误，实为 **180 mm 立姿外壳**，仅切片摆盘时为控制悬垂支撑向后倾 60°；V0.4.1 原包共 7 个正式件，参考切片合计约 199.2 g PLA / 8h 22m，**已完成深圳大学图书馆免费 3D 打印、主板装壳、声学复测与 12-06 装壳真机实拍**。左右侧立体外观如下：)*

![V0.4.1 左侧视图（左下：音量下键 + 6 孔阵）](docs/images/shell_v041_left.png)
![V0.4.1 右侧视图（右上：复位，右下：唤醒/打断 + 6 孔阵）](docs/images/shell_v041_right.png)

---

## 三维度 Evals 与真机实测验收

### 1. 排障突破：定位 30s 超时墙，默认直答切换 `zhida-fast-1p5`

接入真实知乎 `live` 接口初期，默认 Agent 档直答耗时 26.1–30.2 s，导致硬件端出现**“OLED 有字无声”**或触发 `network_error`（退出码 5）。通过补齐毫秒级分段日志并对比三档直答模型，最终固化快速档 `zhida-fast-1p5` 为默认直答模型，并设定 15 s 语音工具总预算。

![优化前：默认 Agent 档逼近 30s 超时墙](docs/images/log_before_29s.jpg)
![优化后：切换 zhida-fast-1p5 压至 7s](docs/images/log_after_7s.jpg)

### 2. 2026-11-28 五组 × 四轮（共 20 轮）裸板 `live` 验收汇总

在 `ESP32-S3-N16R8 裸板 + DeepSeek V4 + zhihu-cli 0.6.3 (live) + zhida-fast-1p5` 环境下，按 **稳定性 / 事实溯源 / 运行 SLO** 三维度完成 5 组标准四轮对话（发现热榜 → 表态抬杠 → 概念拆解 → 回到生活）：

| 评测维度 / 工具 | 样本量 | 成功率 / 退出码 | 实测耗时与表现 | 工程结论与归因 |
| :--- | :---: | :---: | :--- | :--- |
| **知乎热榜** (`get_zhihu_hot`) | 5 次 | **100%** (5/5) / `0` | 0.67–0.93 s（均值 **0.78 s**） | 稳定亚秒级响应（含每会话首次额度查询约 0.30–0.46 s） |
| **社区搜索** (`search_zhihu`) | 1 次 | **100%** (1/1) / `0` | **0.76 s** | 亚秒级拉取多方反对派真实讨论 |
| **知乎快速直答** (`zhida-fast-1p5`) | 3 次 | **100%** (3/3) / `0` | **3.38–8.42 s**（均值 **5.35 s** / 中位 4.26 s） | 较默认 Agent 档（均 28.4 s）**平均提速 81.2%**，全量低于 15 s 预算 |
| **Evals · 事实溯源率** | 9 次调用 | **9/9 (100%)** | 均基于上游真实返回改写 | **0 次捏造答主或链接**；未查到直说不伪造 |
| **快路拦截降本增效** | 11/20 轮 | **55% 轮次走快路** | 端到端 **3–5 s**（中位 **4 s**） | 高频闲聊与常识免调重型工具，兼顾对话节奏、算力控费与防限流 |
| **100 次/天稀缺额度治理** | 测后快照 | **零限流熔断** | SQLite 测后余 **83 / 91 / 4989** | 热榜/直答仅 100 次/天（搜索 5,000 次/天）；热榜 5 m / 查询 10 m TTL + 30 m `stale` 兜底 |
| **整机体验与诚实边界** | 20 轮 | **19/20 (95%)** 顺畅 | 4/5 组零异常；热榜 5–6 s；测 1 直答首 14 s / 实 17 s | 检出 1 次 L2 云端流式抖动（测 4 R2：`search` 0.76 s 返回后停顿约 10 s 后自恢复，后端零报错）；属小样本定位瓶颈，不表述为长期 SLA |

![20 轮真机实测与直答提速对比](docs/images/benchmark_20rounds.png)

*注：阶段三单点压测（含 `zhida-thinking-1p5` 12.25 s 及进程内亚毫秒级缓存命中 0.064–0.089 ms）与完整脱敏日志详见 [docs/zhihu-live.md](docs/zhihu-live.md#2026-11-27-阶段三后端实测) 与 [验收报告](docs/acceptance-2026-11-28.md)。*

### 3. 2026-12-06 装壳成品真机实拍复测

采用 V0.4.1 主体搭配 V0.4.2 平背后盖的样机完成深圳大学图书馆 3D 打印、主板装壳与近场声学复测后，于 **2026-12-06 16:09–16:14** 在装壳成品形态下完成一镜到底全链路真机复测（一镜到底演示视频：[Bilibili（BV1kvC3zcEFn）](https://www.bilibili.com/video/BV1kvC3zcEFn/)，对应知乎原帖：[https://www.zhihu.com/question/2111981931000274495](https://www.zhihu.com/question/2111981931000274495)，完整脱敏终端日志见 [docs/logs/2026-12-06-assembled-live.txt](docs/logs/2026-12-06-assembled-live.txt)）：

| 轮次 | 路由与工具调用 | 后端耗时与状态（日志实测） | 端到端语音体感（估算） |
| :---: | :--- | :--- | :--- |
| **R1** | `get_zhihu_hot`（热榜唤醒） | `total_ms=922.063`（`cli_ms=405.665`、`parse_ms=0.269`、`quota_ms=515.761`、`cache=miss`、`status=ok`、退出码 `0`；`quota` 0.5 s 余 `99 / 100 / 5000`） | 约 **6.5 s**（以终版视频音轨波形为准） |
| **R2** | DeepSeek V4 快路拦截 | 工具调用 **0 ms**，72 字真机温和抬杠 | 约 **2.5 s**（以终版视频音轨波形为准） |
| **R3** | `ask_zhihu_zhida`（`zhida-fast-1p5`） | `total_ms=6476.552`（`cli_ms=6456.350`、`parse_ms=0.410`、`quota_ms=19.384`、`cache=miss`、`status=ok`、退出码 `0`） | 约 **10.0 s**（以终版视频音轨波形为准） |
| **R4** | DeepSeek V4 快路收束 | 工具调用 **0 ms**，专业落地收束并语音道别休眠；后续每 60 s `PingRequest` 心跳稳定零断连（`16:11:15`–`16:14:15`） | 约 **2.5 s**（以终版视频音轨波形为准） |

**12-06 装壳真机播报逐字实录**：
- **R2 快路抬杠（72 字 · 端到端约 2.5 s）**：“你这么看啊？那我问你，自动锁敌在复杂战场环境里，比如有平民混在一起的时候，误判的风险怎么控制？还有这种智能枪械的成本，能不能大规模装备到普通部队？”
- **R3 知乎直答听觉署名（后端 6.48 s · 端到端约 10.0 s）**：“刚从知乎查到，控制误判主要靠限定使用场景，比如先用于阵地防御、反无人机这些目标比较明确的任务……人要留在决策回路里，开火还是人来决定。成本方面国外同类系统一套要几千到上万美元，短期内更可能先在小范围试用。你觉得这样分阶段推进合理吗？”

---

## 单台硬件原型 BOM 与商业单位经济压测

| 序号 | 物料名称 | 规格说明 | 数量 | 实付（元） | 备注 |
| :---: | :--- | :--- | :---: | :---: | :--- |
| 1 | ESP32-S3 成品开发板套装 | N16R8 成品板（含数字麦/功放/喇叭/调试 OLED/微动键）+ Type-C 供电线 | 1 套 | 113.50 | 已采购，整套实付价，免焊接可运行 |
| 2 | 5 件套定制 3D 打印外壳 | 刘看山 V0.4.1 立姿三侧键版（主体/声学后盖/主板托架/底盖/按键柱×3，原包共 7 件，参考切片约 199.2 g PLA） | 1 套 | 0.00 | 深圳大学图书馆免费打印；8h 22m 为 V0.4.1 原包切片估时 |
| 3 | 结构装配辅料 | 胶水、M3/M2.5/M2 螺丝钉、硅胶防脱环、泡棉回弹垫、密封垫等（8 项规格见结构说明） | 1 批 | 16.07 | 实际花费 |
| **合计** | **单台参赛原型实付总计** | — | — | **129.57** | 开发板 113.50 + 3D 打印 0.00 + 辅料 16.07 |

*注：以上仅统计单台原型一次性硬件物料实际支出（**¥129.57**），不含云端大模型 Token 与接口调用费；裸板本身即完整可运行形态。已同步至 [《产品计划书 V5.0》](docs/xiaodou-product-plan-v5.0.pdf) P8（¥129.57 装壳实付口径），P13 所列 **¥75.0/台** 为 1,000 台小批量量产 BOM 估算口径。*

![12 个月云端算力账本压测图](docs/images/commercial_ledger_chart_v49.png)

> **1,000 台小批量商业账本压测（详拆见 [《产品计划书 V5.0》](docs/xiaodou-product-plan-v5.0.pdf) P13）**：按 1,000 台 MOQ 工程估算（BOM 及组装约 ¥75.0，零售价 ¥199，扣 15% 渠道与物流后单台可支配硬件净利 ¥94.2，表面毛利率 62.3%）。在 **3× 极端重度压测（日均语音 30 分钟）**下，未优化直连 API 约 2.1 个月烧穿毛利；通过 **① 端侧 VAD 砍 50% 无效上传 + ② 实测 55% 快路拦截与分层控长口语缓存路由（压低 75% API 账单至 ¥11.3/月）+ ③ 分层商业化（轻度免费版锁在硬件净利内防亏，重度用户以 ¥19/月或盐选联名覆盖算力，单客年净赚 ¥92）** 跑通正 LTV（商业化量产以知乎官方刘看山 IP 授权联名为前提）。

---

## 项目目录结构

```text
xiaodou_companion/
├── run_xiaozhi.py                   # MCP 桥接启动器（校验 wss://、管理子进程与实例锁）
├── zhihu_mcp.py                     # FastMCP 服务（热榜/直答/搜索、缓存、15s 熔断、本机原帖留链）
├── zhihu_client.py                  # zhihu-cli 0.6.3 子进程调用、契约校验与 HTTPS 链接提取
├── zhihu_quota.py                   # 北京时间自然日 SQLite 每日额度门控与冷却保护
├── probe_zhihu.py                   # 知乎 live 结构探测与三档耗时压测脚本
├── instance_lock.py                 # Windows/POSIX 跨进程文件锁
├── request_metrics.py               # 单次工具调用耗时上下文统计
├── start.ps1                        # Windows PowerShell 一键检查、测试与启动脚本
├── requirements.txt                 # Python 3.12 依赖声明
├── .env.example                     # 环境变量模板（含 ZHIHU_MODE / 模型档位 / 预算说明）
├── LICENSE                          # MIT 开源协议
├── prompts/
│   └── xiaodou_prompt.md            # 小豆 911 tokens 系统人设与语音播报约束
├── hardware/
│   └── shell-v0.4.1/                # V0.4.1 立姿三侧键外壳装配指南、8 项辅料与预检 JSON
├── docs/
│   ├── xiaodou-product-plan-v5.0.pdf  # 《小豆 · 桌面思辨语音伴侣》产品计划书 V5.0（在线预览版，13 页）
│   ├── xiaodou-product-plan-v5.0.pptx # 《小豆 · 桌面思辨语音伴侣》产品计划书 V5.0（PPTX 源文件）
│   ├── acceptance-2026-11-28.md     # 11-28 五组 20 轮裸板验收 & 12-06 装壳成品真机复测报告
│   ├── zhihu-live.md                # 知乎授权、CLI 契约、缓存状态与阶段三压测记录
│   ├── images/                      # 装壳桌面实拍、架构图、实测对比图、商业账本图与 3D 预览图
│   └── logs/
│       ├── 2026-11-28-live-5runs/   # 11-28 五组裸板真机实测原始脱敏终端日志
│       └── 2026-12-06-assembled-live.txt # 12-06 装壳成品真机实拍四轮脱敏终端日志
├── tests/                           # 离线单元测试套件与脱敏结构 fixtures（零业务额度消耗）
│   ├── test_session_links.py        # 本机原帖留链与听觉署名单元测试
│   ├── test_zhihu_live.py           # Live 契约解析、缓存与错误隔离测试
│   ├── test_zhihu_mcp.py            # Mock 模式与 MCP stdio 集成测试
│   ├── test_stage3.py               # 配额门控、并发共享与 15s 预算熔断测试
│   └── test_bridge.py               # 启动器安全校验与 WebSocket 桥接回环测试
└── vendor/
    └── mcp-calculator-cleanup.patch # 官方 mcp_pipe.py 本地进程清理与异常脱敏补丁
```

---

## 本地部署、复现与运行指引（评审复现）

### 运行环境要求
- **硬件端**：ESP32-S3-N16R8 成品开发板（刷入小智 AI 固件并已绑定至 `xiaozhi.me`）、USB 5V 电源供电、可用的 **2.4 GHz WPA2 Wi-Fi**（无需网页二次认证，推荐手机个人热点）。
- **桥接端**：Windows（PowerShell 5.1+）+ Python 3.12 + Git + `zhihu-cli 0.6.3`（已配置小智 `MCP_ENDPOINT` 与知乎授权）。书桌学习/编码场景本就开着电脑，MVP 借 PC 零成本跑通本地桥接与原帖留链，架构上已与硬件解耦，赛后可将 FastMCP 迁至轻量云端实现脱离 PC 运行。

### 1. 环境初始化（Python 3.12 与官方 MCP 桥接）

在仓库根目录执行以下命令复建虚拟环境与已锁定的官方桥接补丁：

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
git clone https://github.com/78/mcp-calculator.git vendor/mcp-calculator
git -C vendor/mcp-calculator checkout --detach c537f71d61fd73b47d6c8955b5df6d3721acf4e4
git -C vendor/mcp-calculator apply ../../vendor/mcp-calculator-cleanup.patch
```

随后复制 `.env.example` 为 `.env`，在小智控制台打开小豆的 **配置 → 扩展能力 → MCP 接入点** 复制完整的 `wss://` 地址填入 `MCP_ENDPOINT`：

```powershell
if (-not (Test-Path -LiteralPath '.env')) { Copy-Item -LiteralPath '.env.example' -Destination '.env' }
notepad .env
```

如需开启 `ZHIHU_MODE=live`，请将官方 `zhihu-cli.exe`（0.6.3）放置于 `.local\zhihu-cli\versions\0.6.3\zhihu-cli.exe`，并按 [本机授权文档](docs/zhihu-live.md#本机授权) 将知乎开放平台 Access Secret 写入本机凭证库或当前进程环境（`mock` 离线演示模式无需知乎凭证）。

### 2. 离线测试与本地自检（零业务额度消耗）

```powershell
# 运行全量离线单元测试（基于本地 fixtures、模拟 CLI 与环回 WebSocket，不消耗任何知乎额度）
powershell -NoProfile -ExecutionPolicy Bypass -File .\start.ps1 -Test

# 仅检查虚拟环境、依赖、MCP_ENDPOINT、官方桥接及 live CLI 授权状态
powershell -NoProfile -ExecutionPolicy Bypass -File .\start.ps1 -Check
```

如需在已授权本机对知乎 live 接口做结构探测或耗时复测，请先停止正在运行的桥接服务，再运行：

```powershell
.\.venv\Scripts\python.exe -X utf8 probe_zhihu.py all --measure
```

### 3. 3 步真机体验流程

1. **通电连网与起桥**：在电脑仓库根目录运行以下启动命令，确认终端显示 `Successfully connected to WebSocket server`；再给开发板插上 Type-C 供电，等待设备连入 2.4 GHz Wi-Fi 进入待机状态（装壳成品正面全无屏，裸板调试态可见 OLED 屏就绪提示）：
   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File .\start.ps1
   ```
2. **双模式唤醒开聊**：在 30–50 cm 近场范围内说出 **「小豆小豆」** 进行近场语音唤醒连续多轮对话，或短按右侧下方物理 **「唤醒/打断」** 侧键一键唤醒并随时打断当前播报，自然提问（例如：“小豆，今天知乎热榜上有什么吵得最凶的事？”）。
3. **四轮思辨闭环**：按「听热榜分歧 → 选一题表态听温和抬杠 → 遇陌生词说“帮我查一下 XX 是什么意思”触发知乎直答 → 追问对日常/学习的影响」完成一轮 3 分钟书桌思辨，聊完静置自动休眠；Live 模式下调用过的原帖标题与安全直达 URL 会同步留存在本地 `.local/xiaodou/session_links.md`。

### 小智控制台验收

| 工具 | `live` 模式对话示例 |
| :--- | :--- |
| `get_zhihu_hot` | 调用知乎热榜工具，聊聊现在大家在关注的一件事。 |
| `ask_zhihu_zhida` | 调用知乎直答，学生可以怎样用 AI 获得作文反馈？ |
| `search_zhihu` | 搜索知乎上关于 AI 写作业的讨论，分别说说支持有限使用和主张限制的理由。 |

逐条检查对话记录中的工具名、`mode: live`、`success`、`data_source` 与对应资料，确认日常快路回复在 80 字以内纯口语、深度直答清晰展开核心结论与反问，并自然带出知乎信源。短时间内重复同一请求应命中缓存（`cached: true`、`realtime: false`），且终端不新增 `zhihu_attempt` 日志；切回 `ZHIHU_MODE=mock` 并重启后，可用「AI 写作业」复验离线演示模式。

![小智控制台 911 tokens 人设实配](docs/images/xiaozhi_prompt_console.png)

---

## 开源复用、原创边界与团队分工

| 类别 | 具体模块 | 说明 |
| :--- | :--- | :--- |
| **合规复用底座** | ESP32-S3-N16R8 成品开发板、开源小智固件 | 现成开源硬件与端云语音链路底座，主动砍掉舵机、摄像头与自研 PCB，聚焦交互闭环。 |
| **合规复用底座** | 上游桥接 [`78/mcp-calculator`](https://github.com/78/mcp-calculator/tree/c537f71d61fd73b47d6c8955b5df6d3721acf4e4)（`mcp_pipe.py`） | 锁定官方提交版本并附加本地清理补丁，用于建立 WebSocket MCP 通道。 |
| **团队独立自研** | `zhihu-cli` 的 FastMCP 封装、配额门控与清洗层 | 工具契约解析、`<0.5 ms` 摘要清洗、100 次/天 SQLite 配额保护、多级缓存、30 分钟 `stale` 兜底与原帖 URL 本地留链。 |
| **团队独立自研** | 延迟压测、快慢路由调优与 3D 无屏结构适配 | 破 30 s 超时墙固化 `zhida-fast-1p5` 提速 81.2%；911 tokens 听觉署名与思辨路由调优；V0.4.1 刘看山立姿三侧键 5 件套内胆与传导结构适配，完成深圳大学图书馆 3D 打印、装壳与声学复测。 |

*原创与 AI 辅助声明：样板脚本与文档排版借助 AI 工具提效；核心 20% 差异化逻辑（快慢路由、100 次/天配额保护、15 s 熔断清洗、3D 内胆工程适配与整机装壳验证）均由团队自主架构与真机验证。*

- **角色 A · 产品定义、硬件联调与端云体验（[@yelingqing1](https://github.com/yelingqing1)）**：负责书桌思辨场景与 4 轮闭环定义；完成 ESP32-S3 选型配网与端云联调；负责 DeepSeek V4 定版与 911 tokens 听觉署名/路由调优；统筹 11-28 五组 20 轮裸板验收、深圳大学图书馆 3D 打印、主板装壳声学复测、12-06 装壳成品真机实拍、《产品计划书》与商业压测。
- **角色 B · 工具链、MCP 后端与 3D 结构工程（[@damihc66](https://github.com/damihc66)）**：负责 Python 3.12 FastMCP 服务封装、`zhihu-cli 0.6.3` 接入、摘要清洗与原帖留链；实现 100 次/天 SQLite 配额保护、15 s 预算熔断、缓存、Windows 启动脚本（`start.ps1`）及阶段三压测；负责基于刘看山原型的 V0.4.1 三侧键 5 件套结构建模与切片，组装。

---

## 开源协议

本项目基于 [MIT License](LICENSE) 开源（`Copyright (c) 2026 yelingqing1`）；原型外壳造型基于知乎官方吉祥物「刘看山」进行黑客松非商用共创结构适配。
