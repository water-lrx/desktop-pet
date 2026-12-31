# 桌面宠物

一个能"喂进任何东西"的本地助手：把文字、链接、文件、语音丢给它，它识别成 任务 / 日程 / 想法 / 资料，
按艾森豪威尔矩阵判断重要与紧急，给出象限、理由和下一步行动；信息不足时先提问，不猜。

可在浏览器里使用，也可在 Windows 上以桌宠模式运行。

## 安装

需要 Python 3.9（本机是 3.9.12）。

```bash
pip install -r requirements.txt
```

## Windows 桌宠

双击根目录的 `启动桌宠.vbs`，或运行 `python -m app --desktop`。桌宠使用独立的本地端口。
拖动橘猫可移动，单击可喂食、使用番茄钟或打开完整看板和日历。按 Esc 返回橘猫。
隐藏后可单击托盘图标、右键选择“显示窗口”，或再次双击启动入口。要结束进程，选择“退出应用”。
首次从旧版升级时，请先通过旧版托盘菜单退出，再启动新版。旧版隐藏且托盘不可用时，可保存工作后注销并重新登录 Windows。

## 内置形象

在完整页面或浏览器看板右上角点击“换形象”。小橘随应用提供，雾蓝、桃酥、青团和蜡笔小新可点“下载并使用”。切换后返回桌宠即可看到新形象。已下载的形象点“使用”即可换回。

形象包通过当前应用的本地 HTTP 服务下载，不依赖外网。后端校验 SHA-256、ZIP 文件清单和 CRC 后，原子写入数据库同级的 `skins/` 目录（默认 `data/skins/`），再将选择保存到 SQLite 的 `pet_settings` 表。下载失败可以重试，已选包丢失或损坏时回退到小橘。

在项目根目录运行 `python tools/build_skins.py` 可重新生成 `static/skins/` 下的预览、ZIP 和校验清单。蜡笔小新的挥手、思考和提醒姿势来自 `tools/shinchan/` 下的三张透明 PNG。雾蓝、桃酥和青团由仓库原有 `static/pet/{idle,question,remind}.png` 通过脚本内的配色表派生，逐像素保留原始透明通道。替换形象包后需重启服务读取新清单。

## 浏览器运行

```bash
python -m app
```

然后打开 <http://127.0.0.1:8000>。

`python -m app` 启动时会读项目根目录的 `.env`（没有这个文件就什么都不做），
把里面还没出现在环境里的键补上；已经导出的环境变量优先，不会被 `.env` 覆盖。

可选环境变量：

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `PET_HOST` | `127.0.0.1` | 监听地址 |
| `PET_PORT` | `8000` | 端口 |
| `PET_DB_PATH` | `data/pet.db` | SQLite 文件位置 |

## 怎么用

- **番茄钟**：喂食框下点“开始”专注 25 分钟，可暂停、继续或重置当前阶段。到点后点“开始休息”休息 5 分钟，再点“开始专注”开启下一轮。计时保存在当前浏览器，关页期间到点会在下次打开时显示。橘猫有追问时，完成提示仍在番茄钟里。

- **文字**：在喂食框里写，Enter 发送，Shift+Enter 换行。
- **链接**：粘进去的整段如果是链接，会自动按 link 喂入。
- **文件**：点“选文件”多选，或把多个文件拖进喂食框。可反复追加、逐个移除，同名文件各算一项。
  展开文本文件可编辑正文，二进制文件只登记文件名和大小，可另加说明。单个文件超过 5 MB 请缩小后重选。
  点“喂文件”依次保存，待确认项不会打断其余文件。失败时点该项“重试”，无需重喂成功项。
  上方文字草稿不随文件发送。清除已保存列表只移除回执，列表清空后可提交草稿。刷新前请先处理未保存项和草稿。
- **语音**：浏览器支持 Web Speech API 时会出现"语音输入"按钮（实时听写，不是转写音频文件）；
  喂音频文件时不转写，宠物会直接问"我听不了这段语音，能用一句话说下内容吗"。
- **待确认**：看不出要做什么时，宠物会提问，在卡片里回答即可，回答后连同原文一起重新判定。
- **改象限**：卡片上的下拉框可以手动覆盖象限，覆盖过的条目标"人工调整"。
- **日历**：右上角在 看板 / 日历 之间切换。月视图把有时间点的条目按日期摆出来，
  左边色条是象限、前面的小字是类型，今天高亮，过期未完成的用红框提醒；
  上方一句概览说今天、明天、本周各有什么事。点某天看当天条目，点条目看详情，
  在详情里可以直接完成、归档、改象限或回答澄清问题。没有时间的条目不进日历，留在看板和全部条目里。
  月历离线标注中国大陆 2026、2027 年放假（休）和调休上班（班）。点日期可查完整假期和补班日期，
  不计入个人条目。其他年份仅区分普通周末。更新时在 `static/holidays.js` 按年附上国务院办公厅通知链接并添加安排。

## 判定规则（规则引擎，离线可用）

词表都在 `app/rules.py` 里，是普通列表，想改判断标准直接改那里。

- **类型**
  - 含"可能/也许/随手记/以后再说"这类不确定标记 → 想法
  - 有时间线索且（带具体钟点 或 含会议/面试/答辩等事件词）→ 日程
  - 含动作词（提交/写/改/买/联系…）→ 任务
  - 含"想/考虑" → 想法
  - 含资料类词或来源是链接/文件 → 资料
- **紧急度**：解析时间线索（今天、明天、后天、周X、下周X、X天后、X小时后、MM月DD日、DD日、月底、马上、立刻、尽快、随时…）。
  有明确时间点且在 3 天内 → 紧急；含"马上/立刻" → 紧急；其余（含没有时间线索、只有"截止"没日期、"随时"）→ 不紧急。
- **重要度**：命中重要词表（论文、审稿、投稿、汇报、导师、组会、答辩、基金、报销、缴费、合同、面试、会议、家人、健康…）→ 重要；
  命中不重要词表（闲聊、随手记、可能、以后再说、随便看看…）→ 不重要；两者都没命中 → 不重要（不替你猜）。
  两者同时出现时按重要处理，理由里会注明可以手动改。
- **象限**：Q1 重要且紧急 → 立即做；Q2 重要不紧急 → 排进日程、定时间；Q3 紧急不重要 → 尽量委托或压缩；Q4 不重要不紧急 → 归档或放弃。

**信息不足**：看不出"要做什么"（没有动作、事件、想法、资料类线索）时就提问，status 置 `needs_info`，
象限留空，不编造理由。只缺"什么时候"不算信息不足——按规则视为不紧急。

## 分类引擎：规则 / LLM

默认是规则引擎，不需要任何配置。

可选的 LLM 后端走 OpenAI 兼容接口，三个环境变量齐全才启用：

```bash
export PET_LLM_BASE_URL=https://你的服务地址/v1
export PET_LLM_API_KEY=你的密钥        # 只放在环境变量里，不要写进代码、配置示例或仓库
export PET_LLM_MODEL=模型名
```

启用后先问模型要严格 JSON；解析失败、字段非法或请求出错都会回退到规则引擎，
并在 `reason` 里注明"已回退规则引擎"，`engine` 字段如实写 `rules`。
`GET /api/health` 会告诉你当前是哪个引擎。

这三个变量也可以直接写在项目根目录的 `.env` 里（该文件已被 gitignore，密钥不要提交）。

## 接口

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/health` | 当前分类引擎模式 |
| POST | `/api/entries` | 喂入。body: `{text, source_type, source_ref?, attachment?}`，`source_type` ∈ text/link/file/voice |
| GET | `/api/entries?status=&quadrant=` | 列表 |
| GET | `/api/board` | 四象限聚合 + 待答问题 + 各象限计数 |
| GET | `/api/calendar?month=YYYY-MM` | 日历。`days` 按本地日期分组，只含有 `due_at` 的条目；`overview` 给今天/明天/本周概览 |
| PATCH | `/api/entries/{id}` | 可改 `status`；写 `answer` 触发重新判定；覆盖 `importance`/`urgency`/`quadrant`（置 `manual_override`） |
| DELETE | `/api/entries/{id}` | 删除 |

## 测试

```bash
python -m pytest -q
# 可选浏览器回归（需安装 playwright-core 和 Edge）
node --test tests/feed.test.js tests/pomodoro.test.js tests/holidays.test.js
```

`tests/test_rules.py` 覆盖时间解析、重要/不重要关键词、信息不足、象限映射和 LLM 回退；
`tests/test_api.py` 覆盖 喂入 → 列表 → 回答 → 重新判定 → 完成 的完整流程，以及人工覆盖、删除、参数校验；
`tests/test_envfile.py` 覆盖 `.env` 读取；`tests/test_calendar.py` 覆盖日历分组、本地时区归组和概览。

## 目录

```
app/        后端（rules.py 规则引擎、llm.py LLM 后端、engine.py 调度、db.py 存储、
            calendar_view.py 日历分组、envfile.py .env 读取、main.py 接口）
static/     前端（原生 HTML/CSS/JS，无任何外链资源）
static/pet/ 三态宠物图（idle.png 待机、question.png 疑问、remind.png 提醒）
tests/      pytest
data/       SQLite 数据（已 gitignore）
```

## 已知限制

- 语音只做浏览器实时听写，不转写音频文件。
- 规则引擎是中文关键词表，换语言要重写词表。
- 二进制文件只登记文件名和大小，看不到内容。
- 日历只显示有 `due_at` 的条目；跨月的相邻日期格子不显示别的月份的条目。
- LLM 后端已用真实模型（DeepSeek）跑过任务、日程、想法、资料、有无时间线索和信息不足这几类输入，
  结构都符合 schema；提问尺度对齐规则引擎（只在看不出要做什么时问，链接和文件直接算资料）。
## Windows 便携包

在 Windows 的 Python 3.9+ 环境运行以下命令即可生成无需安装 Python 的便携包。构建会在 `dist/releases` 下生成 `DesktopPet-<版本>-windows-x64` 目录及同名 zip 文件，zip 内包含 `DesktopPet.exe`。

```powershell
python -m pip install -r requirements.txt "pyinstaller>=6.9"
python tools/build_windows.py --version 0.1.2
```

### 从 v0.1.1 首次升级

1. 从托盘退出旧版，备份整个旧目录。把 v0.1.2 解压到新的可写本地目录。
2. 把旧版 `_internal/data` 整个复制到新版 `_internal/data`，包括 SQLite 附属文件和 skins。如有 `_internal/.env`、自定义配置及其他个人文件，也按原相对路径复制。不要覆盖新版程序文件。若需保持快捷方式路径，可先把旧目录改名备份，再把新版目录改成原名。
3. 双击根目录的 `DesktopPet.exe`，确认任务、日程和当前形象。不要直接启动 `runtime/DesktopPetApp.exe`。新版的 `_internal` 专供数据和设置使用，`runtime`、`launcher`、`.pet-update` 由程序管理，请勿在其中存放个人文件。

### 后续更新

打包的 Windows x64 桌面版就绪后异步检查。每个可安装版本仅自动提示一次，选“稍后更新”后可从完整窗口“检查更新”重新打开。保存未发送的输入后点“立即更新”，下载和校验期间可查看进度，失败可重试。安装时窗口会短暂关闭。启动器等待旧进程退出，复制整个 _internal 供新版使用，保留原件直到新版窗口可见、桥接可用、看板数据渲染完成且版本匹配。50 秒内未就绪或新版提前退出会恢复原件并重新打开旧版。若被断电或持续的文件锁中断，先释放占用，保留 .pet-update 并重新双击原启动器。请预留 ZIP、解压内容及一份用户目录副本的空间，避免目录链接、共享写入及只读目录。

默认从 water-lrx/desktop-pet 的 GitHub Releases 检查。环境变量或 `_internal/.env` 中 `UPDATE_GITHUB_REPO=owner/repo` 可覆盖，显式留空可关闭。其他仓库只能手动查询。源码、Web、调试、非回环主机、外部 PET_DB_PATH 不启用安装。检查与下载直连 HTTPS，依赖 GitHub 官方仓库及其 API 的可信度，不提供离线签名或代理配置。

### 发布约定

修改 app/version.py 的 VERSION 后在干净 Windows x64 工作区运行构建。以正式版标签 `vX.Y.Z` 发布原样生成的 `DesktopPet-X.Y.Z-windows-x64.zip`，填写发布说明，确保 GitHub 最新正式版 API 的同名唯一资产含有正确的 size、browser_download_url 和 `digest=sha256:<64 位小写十六进制>`，并与构建生成的 .sha256 核对。缺少 API 摘要时拒绝安装，不能用附件中的校验文件代替。ZIP 最大 512 MiB，解压上限 1 GiB，必须保留单一同名目录、runtime/version.txt、x64 DesktopPetApp.exe 及其资源。后续 runtime 须兼容 v0.1.2 启动器协议（PET_SESSION、退出码 42、就绪文件），启动器自身升级需手动换包。

回归测试运行 `python -m pytest -q`，已安装 playwright-core 和 Edge 的交互桌面可另运行 `node --test tests/update.test.js tests/desktop.test.js tests/skins.test.js`。
