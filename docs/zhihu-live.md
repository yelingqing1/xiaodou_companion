# 知乎接入与实测记录

## 本机授权

这三项公共内容能力使用开放平台 **Access Secret**。官方 CLI 处理 Bearer 鉴权和时间戳。赛事 OAuth 用于接入知乎登录和授权用户数据，凭证体系与公共内容调用分开。这里核对的是项目本地 **CLI 0.6.3** 和 **官方 Skill 0.7.5** 的 `references/cli.md`、`http-api.md`、`open-platform.md` 与 `hackathon.md`。赛事飞书手册的在线正文未能读取，赛事部分依据随包参考。 [开放平台个人中心](https://developer.zhihu.com/profile) · [官方 CLI Skill](https://developer-cdn.zhihu.com/zhihu-cli/releases/stable/skill/zhihu-cli-skill.zip) · [S3 赛事开发者手册](https://pcnsiq9mmnww.feishu.cn/wiki/W1DVwHiJSigXq1k6ys7cHTuOnBe)

1. 在开放平台个人中心登录知乎，选择「申请新 Access Secret」。
2. 在项目根目录打开 Windows PowerShell 5.1 或 PowerShell 7，运行下面的命令（基于当前目录定位本地 CLI）。把密钥填入遮挡式提示，CLI 通过标准输入接收并在验证成功后写入系统凭证库。项目文件和聊天中只记录配置结果。

   ```powershell
   $zhihuCliPath = Join-Path $PWD '.local\zhihu-cli\versions\0.6.3\zhihu-cli.exe'
   if (-not (Test-Path -LiteralPath $zhihuCliPath)) { throw '找不到知乎 CLI，请核对项目目录。' }
   $zhihuSecureInput = Read-Host '知乎 Access Secret' -AsSecureString
   $zhihuPreviousEncoding = $OutputEncoding
   try {
       $OutputEncoding = [System.Text.UTF8Encoding]::new($false)
       [System.Net.NetworkCredential]::new('', $zhihuSecureInput).Password |
           & $zhihuCliPath auth set --secret-stdin 2>$null | Out-Null
       if ($LASTEXITCODE -ne 0) { throw "知乎 CLI 授权失败，退出码 $LASTEXITCODE" }
       Write-Host '知乎 CLI 授权成功。'
   } finally {
       $OutputEncoding = $zhihuPreviousEncoding
       $zhihuSecureInput.Dispose()
       Remove-Variable zhihuSecureInput
   }
   ```

3. 若终端还显示 `>>`，在最后一个右花括号后按 Enter 执行。确认输出「知乎 CLI 授权成功」。这一步会尝试 **1 次**本人内容接口来验证密钥，可将这次验证与三个业务接口分别记账。普通 `& $zhihuCliPath auth status` 只读本机状态。使用 `--verify` 会再发一次请求，平时无需加这个选项。

环境变量 `ZHIHU_ACCESS_SECRET` 优先于密钥链。若当前进程变量覆盖了密钥链，可用 `Remove-Item Env:ZHIHU_ACCESS_SECRET -ErrorAction SilentlyContinue` 清除当前终端的覆盖。若 CLI 退出码为 7 或本机状态显示凭证库不可用，可在当前终端以遮挡输入临时注入。后续探测和桥接启动都在同一终端运行，结束后关闭终端或清除该变量。

```powershell
$zhihuSecureInput = Read-Host '知乎 Access Secret' -AsSecureString
try {
    $env:ZHIHU_ACCESS_SECRET = [System.Net.NetworkCredential]::new('', $zhihuSecureInput).Password
} finally {
    $zhihuSecureInput.Dispose()
    Remove-Variable zhihuSecureInput
}
```

项目 `.env` 用于小智接入点、数据模式和直答档位。启动器从进程环境或本地凭证库接入知乎。Mock 子进程移除知乎凭证和小智接入点，live 下只有知乎调用所需的认证来源会交给 CLI。

## CLI 契约与额度

| 能力 | v0.6.3 命令 | 文档中的成功形状 | 额度项 |
| --- | --- | --- | --- |
| 热榜 | `hot --limit 5 --timeout 10s` | `Code=0 → Data.Items`，读取 `Title`、`Summary`、`Url` 和榜单顺序。文档未列热度数值字段。 | `hot_list` |
| 直答 | `answer --model zhida-fast-1p5 --output json --query=… --timeout 25s` | 非流式 `choices[0].message.content`，提取开头结论摘录、正文和回答中实际提供的链接。 | `zhida_openai` |
| 社区搜索 | `search zhihu --count 5 --query=… --timeout 10s` | `Code=0 → Data.Items`，保留 `Title`、`ContentText`、`ContentType`、`ContentID`、`AuthorName`、`Url`；空列表可带 `EmptyReason`。 | `zhihu_search` |

自然日额度以当前账号用量统计为准。同一账号的密钥共享余额。必要时通过个人中心查看，或运行下方命令。额度查询本身不占用业务额度。

```powershell
& $zhihuCliPath quota --api-id hot_list --api-id zhida_openai --api-id zhihu_search
```

各能力的 CLI 等待上限按上表设置，Python 子进程上限再加 3 秒。工具处理 CLI 退出码、业务状态码和 JSON 结构异常。失败时返回固定中文错误和内部错误码。桥接终端显示时间、能力名、CLI 耗时、退出码及错误类别，CLI stderr 原文会丢弃。缓存未命中且额度允许时，每次请求最多启动一次业务 CLI。实际扣减以开放平台用量统计为准。

直答失败时，可用 `zhihu_tool` 行的 `model`、`error` 和分段耗时定位。CLI 报告未完成的网络请求或返回通用退出码 5 时显示 `network_error`，CLI 或 Python 明确超时时显示 `timeout`。小智的 `PingRequest` 只验证小智桥接仍能收到消息。

默认使用 `zhida-fast-1p5`。可通过 `ZHIHU_ANSWER_MODEL` 切换为 `zhida-thinking-1p5` 或 `zhida-agent`，重启桥接后生效。这两档的常规 CLI 等待上限为 90 秒。每次直答工具调用只请求所选模型，三档共用直答额度。

经 MCP 接入的 Live 直答共用一个工具等待预算，覆盖缓存查询、额度检查、CLI 调用和解析。默认设为 15 秒（已通过 [2026-11-28 五组裸板验收与 2026-12-06 装壳成品复测](acceptance-2026-11-28.md)校准，全量调用均未触顶），在 `.env` 或进程环境中设置 `ZHIHU_VOICE_ANSWER_TIMEOUT` 并重启可调整，进程环境优先。两个 CLI 子进程按调用时的剩余时间缩短等待。到时工具返回 `error.code: timeout` 和 `speech`，由小智依照[口播规则](../prompts/xiaodou_prompt.md)播报并结束本轮查询。独立探测命令继续使用各档原有超时。语音首声时间除工具预算外，还包含小智云端组织和播报回答的耗时。

## 缓存与结果状态

- Mock 和 live 使用各自的进程内缓存。热榜有效期 5 分钟，直答和搜索有效期 10 分钟，后两类各最多 128 条。Mock 保留原有查询大小写与空白归一化规则，live 仅去掉首尾空白，保留原问题措辞。
- live 在有效期内返回缓存，并附上 UTC 的 `fetched_at`、`expires_at`、`cached_at` 和 `realtime: false`。`realtime: true` 表示此调用刚从知乎取得响应。
- live 刷新失败时，可使用同一条目自获取起 30 分钟内的历史数据，返回 `status: stale`、`success: false`、`realtime: false`、历史时间和本次错误。历史不可用时返回 `status: error` 和空数据。
- live 成功但列表为空时返回 `status: no_match`、`success: true`。每条热榜摘要最多 140 字符，社区搜索保留最多五条相关结果，每条摘要最多 420 字符，带作者和来源。直答正文最多 2,400 字符，另保留回答中最多八条链接。播报长度由小智现有人设决定。
- **无屏溯源与本地原帖留链**：live 模式下单次非缓存调用返回 `status: ok` 时，`zhihu_mcp.py` 会将去重并校验安全的 `https://` 原帖标题与直达 URL 追加写入 `.local/xiaodou/session_links.md`（与配额库同处 `.local/` 隔离目录，不入库；写入具备线程锁与异常隔离，绝不阻塞或影响语音主链路）；同时各工具 `notice` 提醒口语自然带出知乎信源（听觉署名），不念网址。

## 最小实测与 fixtures

在本机授权完成并停止 Live 桥接后，从项目根目录运行探测。它先检查额度，按热榜、搜索、直答各探测一次，保存保留已知字段名和数据类型的脱敏结构样本到 `.local/zhihu-live-fixtures/`。遇到共享鉴权或 CLI 启动失败时提前停止。样本替换正文、链接和标识值。该目录已由 `.gitignore` 排除。

```powershell
.\.venv\Scripts\python.exe -X utf8 probe_zhihu.py all
```

只需复测某一项时，把 `all` 换成 `hot`、`answer` 或 `search`。检查实测响应是否匹配上述结构，尤其关注热榜是否返回额外热度字段、直答是否返回独立引用。探测样本只保留官方已知字段，如需调查新增字段，在已授权本机检查 CLI 响应并先脱敏再分享。可确认来源后，将审查过的样本加入 `tests/fixtures/`，按实测契约更新解析和回归断言。

`tests/fixtures/documented_*.json` 按官方文档编写。`tests/fixtures/observed_2026-11-27/` 来自本机实测，正文、作者、标识和链接均为脱敏占位，非结构性数值已清零。直答样本用占位链接复现成功响应中观察到的一条回答内链接。

### 2026-11-27 实测记录

| 能力 | 业务请求尝试 | 结果 |
| --- | ---: | --- |
| 热榜 | 1 | 成功。返回 5 条，`Data.Items` 中包含标题、链接、缩略图和摘要，未返回独立热度数值。 |
| 直答 Agent | 2 | 首次返回网络错误。经确认后补测一次，在约 7 秒内成功。响应通过 `choices[0].message.content` 提供正文，其中有 1 条链接，未返回独立引用字段。 |
| 社区搜索 | 1 | 成功。返回 5 条，保留标题、作者、摘要和来源链接。 |

另发起 1 次额度查询，发生在直答补测之前。凭证初始化时的本人内容验证由本机授权流程单独执行。实测成功响应均通过现有解析器校验。控制台对话验证与完整硬件复现流程见[项目 README](../README.md#小智控制台验收)与[2026-11-28 真机 Live 验收报告](acceptance-2026-11-28.md)。

### 小智设备直答对照

同一道作文问题在小智设备上用两档直答对照。Agent 档的一轮耗时 29.0 秒、CLI 退出码为 0，OLED 显示答案，用户未听到播报。同一晚另一次 Agent 请求在 30.2 秒报 `network_error`。快速档 `zhida-fast-1p5` 的对照用时 7.0 秒、CLI 退出码为 0，用户确认 OLED 显示答案且正常播报。快速档通过本轮设备验证。Agent 档中断位置及此前无声原因仍未确认。

### 2026-11-27 阶段三后端实测

三档直答使用同一道题。各条均为一次真实未命中样本。成功后用相同参数调用一次，检查缓存耗时和业务计数。工具耗时涵盖本地额度检查、CLI 和解析。热榜是本轮首个工具，包含首次额度查询耗时。下表单位为毫秒。

| 能力 | 首次状态 | 工具总耗时 | CLI | 解析 | 额度检查 | 缓存命中总耗时 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 热榜 | 成功 | 808.800 | 477.483 | 0.348 | 330.471 | 0.089 |
| 社区搜索 | 成功 | 889.831 | 869.110 | 0.618 | 19.672 | 0.064 |
| 直答快速档 | 成功 | 8549.998 | 8529.064 | 0.858 | 19.648 | 0.065 |
| 直答深度思考档 | 成功 | 12251.978 | 12232.219 | 0.315 | 19.047 | 0.071 |
| 直答 Agent 档 | 网络错误 | 30203.853 | 30184.173 | 0.056 | 19.147 | — |

发起 5 次真实业务尝试，热榜 1 次、搜索 1 次、直答 3 次。4 次成功返回，Agent 档 CLI 退出码为 5，平台是否计费未核对。4 次缓存命中均未启动 CLI。额度查询成功 1 次，另有 1 次受本机沙箱网络限制的额度查询失败尝试，两者均不占业务额度。

本轮账号查询返回的每日总额为热榜 100、知乎搜索 5,000、直答 100，测前剩余额度分别为 94、4,996、87。测试套件另行运行，只有离线样本和本机环回连接。

> **阶段衔接说明**：截至 2026-11-27 阶段三结束时，端到端多轮播报与真实资料正反方对话尚待整机核验；上述两项已于 2026-11-28 通过 5 组 20 轮裸板真机实测完整闭环，并于 2026-12-06 完成深圳大学图书馆 3D 打印、主板装壳、声学复测与装壳成品四轮实拍复测，详见[11-28 裸板验收与 12-06 装壳复测报告](acceptance-2026-11-28.md)、[12-06 装壳复测（V0.4.1 主体与 V0.4.2 后盖）](acceptance-2026-11-28.md#六2026-12-06-v041-装壳成品真机实拍复测)及 [12-06 脱敏日志](logs/2026-12-06-assembled-live.txt)。Agent 档底层中断位置因已切换快速档不再阻塞主链路，保留为上游边界记录。
