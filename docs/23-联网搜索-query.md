# 联网搜索 `/query`

> 版本：v0.9.0 增量 ｜ 更新：2026-12-01 ｜ 测试：485 passed ｜ 状态：已部署（2026-12-01 11:34），待群内联调
>
> 群友发 `/query <问题>`，机器人先回一条「接下来查什么」的确认消息，再异步调用
> DeepSeek 联网搜索并汇总成一张图片卡片。一次只允许一个查询，不排队。

## 1. 命令与权限

```
/query 三角洲新赛季有什么改动
```

- 必须带 `/` 或全角 `／`；`query` 不带斜杠不触发。
- 必须同时开启：
  - `LLM_ENABLED=true`（大模型总开关）
  - `QUERY_ENABLED=true`（搜索子开关）
  - 群号在 `QUERY_GROUPS` 中
- `/query` 不带问题会提示用法；问题最多 300 字（`QUERY_MAX_QUESTION_CHARS`）。
- 不在白名单的群不会响应；`/帮助` 不受限制。

## 2. 流程

```text
/query 问题
  → 抢全局锁 + 用户/每日额度（拿不到立即失败，不排队）
  → 计划小调用（120 tokens，12s 超时）
  → 回复「/query 问题 + 接下来查什么」
  → 后台：DeepSeek deepseek_web_search（非流式）
  → 解析标题/摘要/正文/来源
  → 随机背景 + Pillow 处理
  → Jinja2 → Playwright 截图
  → 引用回复图片；失败回退文字
  → finally 释放全局锁
```

- 确认消息只说明下一步做什么（不超过 90 字），不展示思考过程。
- 搜索/总结结果只取正文；`reasoning_content` 永远不展示，正文为空时也不会拿思考内容兜底。
- 计划调用失败或超时使用固定话术，不中断查询。
- 搜索失败、超时、渲染失败、发图失败都会回退文字。

## 3. 并发与额度

| 限制 | 值 | 实现 |
| --- | --- | --- |
| 全局并发 | 1 | `WebQueryService` 同步布尔锁；同一时刻全机器人只跑一个查询 |
| 排队 | 不排队 | 已有查询时直接回复“有人正在查询，请稍后再试” |
| 每用户 | 2 次/小时 | `SlidingWindowLimiter(2, 3600)` |
| 全机器人 | 40 次/天 | 内存计数，按 UTC+8 零点换日 |

- 锁/额度检查在同一个同步函数里完成，避免“检查后等待”的竞态。
- 计划、搜索、渲染、发送整段都在锁内；`finally` 保证释放。
- 每日计数和用户额度都在内存里，**重启会清零**；这是当前接受的限制。
- 失败的查询也会消耗一次额度（已经发生了计划和搜索成本）。

## 4. 搜索与来源

- 模型：沿用 `LLM_MODEL`（生产 `deepseek-flash`）。
- 工具：`{"type": "deepseek_web_search"}`，服务端自动搜索/打开页面；
  非流式；`tool_choice` 不传（服务端工具不接受强制指定）。
- 超时：单次 180s（`QUERY_TIMEOUT`）；查询客户端不重试，避免锁被占用过久。
- 来源：只使用 `message.annotations` 里的 `url_citation`（真实 URL + 标题），
  按 URL 去重；没有引用时退回搜索结果里最靠前的 3 个。
- 卡片最多展示 5 个来源（`QUERY_MAX_SOURCES`），只显示标题 + 域名；
  标题末尾与站名重复的「| 站名」会被去掉。
- 实测一次：`prompt_tokens=14521`、`completion_tokens=897`、9 条引用、
  3 次搜索 + 5 次打开页面；搜索工具本身不单独计费，只计 token。

## 5. 卡片与字体

- 画布：**1000×1300**，JPEG 质量阶梯 88→82→76→70，目标 350 KB，硬上限 700 KB。
- 结构：
  - 顶部标题框：比背景更暗，左侧金色描边；标题 + 时间 + 来源数量；
  - 摘要卡：圆角、阴影、描边、半透明，形成景深；
  - 正文框：半透明深色方框，按内容高度、不铺满整页，底部留出背景；来源在正文下方；
  - 底部：`AI 生成内容仅供参考 · 请核实来源`。
- 字体：
  - 中文：宋体（`AR PL UMing CN` / `Noto Serif CJK SC` / `SimSun` / `Songti SC`）；
  - 英文/数字：黑体（`Arial` / `Liberation Sans`）。
- 正文：
  - 普通段落首行缩进 `2em`，行高 1.92，两端对齐；
  - 以「·」开头的是要点，不缩进。
- 内容上限：标题 40 字、摘要 150 字、正文最多 800 字；超出按句号截断。
- 图片位：模板已支持 `image_url` / `image_caption`，当前服务不生成图片；
  等第二套原型/图表数据源确定后再接。

## 6. 背景图

- 目录：`assets/items/backgrounds/query背景图集/`，启动时扫描，
  每次查询随机抽 1 张；增删图需要重启。
- 处理（Pillow）：
  - 1000×1300 cover 裁切，偏向画面较亮的上部（centering 0.18）；
  - 亮度 0.64、饱和度 0.86、对比度 1.05；
  - 高斯模糊 1.8；
  - 叠加 `rgba(6, 8, 12, 34)` 暗色遮罩。
- 处理结果缓存到 `data/query_backgrounds/`，按源文件 mtime + 尺寸 + 参数哈希；
  第一次查询约多 1 秒，之后命中缓存。
- 图集缺失/处理失败时使用深色渐变背景，不影响查询。
- 背景图不入 Git，换机/重装需要重新上传。
- 卡片面板为半透明深色玻璃效果；背景图需要铺满整张卡片（模板 body 已设为 `position: relative`）。

## 7. 配置

```dotenv
LLM_ENABLED=true
QUERY_ENABLED=true
QUERY_GROUPS=1071781482,1130331921,1020302259

QUERY_TIMEOUT=180
QUERY_PLAN_TIMEOUT=12
QUERY_PLAN_MAX_TOKENS=120
QUERY_MAX_ANSWER_TOKENS=2000
QUERY_MAX_QUESTION_CHARS=300
QUERY_USER_LIMIT=2
QUERY_USER_WINDOW=3600
QUERY_DAILY_LIMIT=40
QUERY_IMAGE_MAX_KB=350
QUERY_MAX_SOURCES=5
QUERY_BACKGROUND_DIR=assets/items/backgrounds/query背景图集
```

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `LLM_ENABLED` | `false` | 大模型总开关；聊天与搜索都受它控制 |
| `QUERY_ENABLED` | `false` | 搜索子模块开关 |
| `QUERY_GROUPS` | 空 | 搜索群白名单；为空=关闭 |
| `QUERY_TIMEOUT` | `180` | 单次搜索+总结总超时 |
| `QUERY_PLAN_TIMEOUT` | `12` | 确认消息前的计划小调用超时 |
| `QUERY_PLAN_MAX_TOKENS` | `120` | 计划输出上限 |
| `QUERY_MAX_ANSWER_TOKENS` | `2000` | 搜索总结输出上限 |
| `QUERY_MAX_QUESTION_CHARS` | `300` | 问题长度上限 |
| `QUERY_USER_LIMIT` | `2` | 每用户每小时次数 |
| `QUERY_USER_WINDOW` | `3600` | 用户额度窗口（秒） |
| `QUERY_DAILY_LIMIT` | `40` | 全机器人每日次数 |
| `QUERY_IMAGE_MAX_KB` | `350` | 卡片 JPEG 目标体积 |
| `QUERY_MAX_SOURCES` | `5` | 卡片最多来源数 |
| `QUERY_BACKGROUND_DIR` | `assets/items/backgrounds/query背景图集` | 随机背景目录 |

## 8. 部署

1. 服务器安装宋体/明体（否则中文会落回文泉驿黑体）：

```bash
apt-get update && apt-get install -y fonts-arphic-uming
fc-cache -f
fc-list | grep -i "AR PL UMing"
```

2. 上传背景图集（首次）：

```powershell
scp -r .\assets\items\backgrounds\query背景图集 root@39.106.135.148:/opt/deltaforce-qqbot/assets/items/backgrounds/
```

3. 服务器 `.env` 增加 `LLM_ENABLED=true`、`QUERY_ENABLED=true`、`QUERY_GROUPS=...`。

4. 部署代码（背景已上传时可跳过 assets；没有新增 Python 依赖）：

```powershell
.\.venv\Scripts\python.exe .\scripts\deploy_server.py --host 39.106.135.148 --user root `
  --skip-assets --skip-deps
```

2026-12-01 11:34 已完成线上部署，11:48 更新背景可见性（背景铺满整卡、面板半透明）：
`deltaforce-bot`/`napcat` active，Bot 3877496716 connected；
线上 `QUERY_GROUPS=1071781482,1130331921,1020302259`；`fonts-arphic-uming` 已安装；
背景图集 5 张已上传；服务器预览卡片 142 KB。

5. 启动日志确认：

```
大模型模块：总开关开启；聊天子模块 关闭，搜索子模块（/query）开启
搜索子模块（/query）已启用：模型 deepseek-flash，群 ...，每人 2 次/3600 秒，每日 40 次，背景 5 张
```

## 9. 测试与预览

```bash
.venv/Scripts/python.exe -m pytest tests/test_web_query_service.py `
  tests/test_web_query_render.py tests/test_web_query_plugin.py `
  tests/test_chat_client.py -q
.venv/Scripts/python.exe -m pytest -q      # 485 passed
```

预览：

```bash
.venv/Scripts/python.exe scripts/render_query_preview.py
# 指定背景（按文件名关键字）
.venv/Scripts/python.exe scripts/render_query_preview.py --background 夏日晴空 `
  --name query_preview_bright.jpg
```

产物在 `assets/_preview/`。

## 10. 已知限制

- 全局单飞：一个人查询时，其他人会直接失败；不排队。
- 每人 2 次/小时、每日 40 次都在内存中，重启清零；多进程部署不共享。
- 机器人重启会丢失进行中的查询（没有任务恢复）。
- 只展示模型实际引用的来源；模型没有引用时退回搜索结果前 3 个。
- 不生成图片/图表；模板图片位已预留。
- 背景图集启动时扫描，增删图需要重启。
- 服务器缺宋体时中文会落回黑体；部署时务必安装 `fonts-arphic-uming`。
- 搜索工具依赖 DeepSeek 官方 API；如果未来接口变更，需要同步调整 `LLMClient`。

## 11. 验收

1. 在 `QUERY_GROUPS` 群发 `/query 三角洲新赛季有什么改动` → 先收到确认消息，
   随后收到一张卡片；卡片有标题、摘要、正文、来源。
2. 同一时刻另一个人再发 → 立即收到“有人正在查询”，不排队。
3. 同一用户一小时内第 3 次 → 提示每小时 2 次。
4. 第 41 次（全机器人当天）→ 提示今日额度用完。
5. 中文应为宋体、英文/数字为黑体；正文普通段落首行缩进两格，要点不缩进。
6. 换几次查询，背景图应随机变化；亮背景处理后文字仍清晰。
7. 渲染/发图失败时应收到文字摘要，不是无响应。
8. 后台日志能看到耗时、来源数量、token；不应出现 `reasoning_content` 内容。
