# boss-greet

BOSS 直聘自动打招呼 CLI。本地跑、限速、可审计，默认**只发招呼语，不发简历附件**。

> ⚠️ **先说清楚**：这工具会代替你点击「立即沟通」并发送消息。这违反 BOSS 直聘用户协议，
> 账号有被限流或封禁的风险。发送出去的消息不可撤回。请只用自己的账号、低频使用，
> 并自行承担后果。完整条款见 [DISCLAIMER.md](DISCLAIMER.md)。

## 它解决什么问题

找工作时真正耗时的不是投递，而是**筛选**：同一个方向在六个城市能搜出七八百个岗位，
其中混着外包、匿名猎头、日薪实习、要求硕士的岗位。人肉点开几百个 JD 再复制粘贴招呼语，
一天就没了，而且真正的目标岗位会被淹没。

`boss-greet` 把这件事拆成三步，每步都能停下来看：

```bash
boss-greet crawl -p "大模型应用开发" -c 江浙沪 -n 15   # 1. 抓岗位到本地 CSV
boss-greet list --for-fresh --intern                  # 2. 按规则过滤，出候选清单
boss-greet send --only 1,2,3 --yes                    # 3. 逐条打招呼（带校验）
```

它的定位是**筛选用眼睛，发送用手腕**：不做简历优化，不生成你的经历，不替你跟 HR 聊天。

## 特性

- **独立实现**，只依赖 DrissionPage 与 Chrome，不绑定任何第三方 skill
- **过滤规则全透明**：每条被剔除的岗位都能说出理由（`list --explain`）
- **零编造**：招呼语模板里只有岗位名这类可核实变量，不生成你的经历或技能
- **发送有校验**：消息没出现在聊天记录里就报 `partial`，绝不假装成功
- **防重复**：同一个链接发过一次就不再发（`state.json`）
- **双配额**：单次上限 + 单日上限，默认 10 / 20 条
- **人类化节奏**：岗位之间 3-8 秒随机；遇到验证码直接停，不硬闯
- **全明文落盘**：CSV / JSON / JSONL，出问题能直接打开看

## 安装

需要 **Python 3.10+** 和 Chrome（或 Edge）。

```bash
pip install git+https://gitee.com/Natsu_yue/boss-greet.git
# 或克隆后：
git clone https://gitee.com/Natsu_yue/boss-greet.git && cd boss-greet
pip install -e .

# 想跑测试/lint（可选）
pip install -e ".[dev]"
```

### 装不上时先看这两条

**1. 卡在下载依赖 → 换国内镜像**

国内直连 pypi.org 经常超时，报错长这样：

```
ERROR: Could not find a version that satisfies the requirement DrissionPage>=4.1,<5
ERROR: No matching distribution found for DrissionPage>=4.1,<5
```

这不是包不存在，是连不上源。加镜像即可：

```bash
pip install -e . -i https://pypi.tuna.tsinghua.edu.cn/simple
# 永久生效：
pip config set global.index-url https://pypi.tuna.tsinghua.edu.cn/simple
```

**2. 报 `File "setup.py" or "setup.cfg" not found` → Python 版本太老**

这个报错**和 setup.py 无关**。真实原因是 Python 低于 3.10 时，自带的旧版 pip 读不懂
`pyproject.toml` 里的现代元数据，于是把错误报到了别处。先确认版本：

```bash
python --version    # 需要 3.10 / 3.11 / 3.12
```

Windows 上装了多个版本时，用 `py -3.11 -m pip install -e .` 指定解释器。

### 版本支持

CI 会在 Ubuntu 与 Windows 上跑 Python 3.10 / 3.11 / 3.12 三套组合，全部通过才算合格。
依赖里对开发工具锁了上限（`ruff<1.0`、`pytest<10`），避免工具升级把构建弄红。


## 快速开始

```bash
boss-greet init          # 建数据目录 ~/.boss-greet，生成 config.toml 样例
boss-greet login         # 打开浏览器扫码登录（登录态存在本地 Chrome 用户目录）
boss-greet crawl -p "大模型应用开发,AI产品经理" -c "上海,杭州" -n 15
boss-greet list --for-fresh --intern --limit 30
boss-greet send --only 1,2,3 --yes
```

第一次用建议先不加 `--yes` 看一眼预览：

```bash
boss-greet send --only 1,2,3          # 只打印，不碰浏览器
```

## 命令

| 命令 | 作用 |
|---|---|
| `boss-greet init` | 初始化数据目录与配置样例 |
| `boss-greet login` | 扫码登录，登录态持久化在 `chrome-profile/` |
| `boss-greet cities` | 列出支持的城市（也可传「江浙沪」「珠三角」这类大区） |
| `boss-greet crawl -p 词 -c 城市 -n 15` | 抓岗位，写 `jobs/crawl-时间.tsv`（CSV） |
| `boss-greet list [--intern] [--for-fresh] [--min-salary 15] [--degree 本科]` | 过滤并生成候选清单（默认跳过已打过招呼的岗位与公司） |
| `boss-greet list --explain` | 同时打印被剔除岗位的原因，方便调规则 |
| `boss-greet list --include-sent` | 把已投过的岗位也列出来 |
| `boss-greet list --allow-same-company` | 允许投同一家公司的其他岗位（默认公司打过招呼就跳过） |
| `boss-greet send --only 1,3,5 [--yes]` | 打招呼；不带 `--yes` 只预览 |
| `boss-greet send --only 1-60 --target 50` | 一直发到成功 50 条为止（自动跨批） |
| `boss-greet send --only 1,3,5 --rehearse` | 演练：打字但不发送，用于验证选择器 |
| `boss-greet send --only 1,3,5 --retry-failed` | 允许重试失败过的岗位（已关闭的仍然跳过） |
| `boss-greet send --only 1,3,5 --allow-same-company` | 允许给已打过招呼的公司发它的其他岗位 |
| `boss-greet run -p 词 -c 城市 --target 50 [--yes]` | 一条命令跑完：抓取→筛选→校验→读 JD→发送 |
| `boss-greet check [--only 1,3,5]` | 逐个校验候选链接是否还开着（已关闭的直接删掉，`--no-prune` 保留） |
| `boss-greet scan [--only 1,3,5] [--limit N]` | 一次打开同时判关闭 + 读 JD 门槛（已关闭的直接删掉） |
| `boss-greet send --only 1,3,5 --skip-mismatch` | 跳过 scan 判定为门槛不符的岗位 |
| `boss-greet export [--since 2026-12-01] [--format md]` | 导出投递记录成表格（`--out` 写文件） |
| `boss-greet status` | 今日配额与最近发送记录 |

### 先演练，再发送

站点改版或第一次用时，用 `--rehearse` 跑一遍：它会打开详情页、点「立即沟通」、
把招呼语打进输入框、确认文字真的落下，然后清空——**一个字都不会发出去**。

```bash
boss-greet send --only 1 --rehearse
```

输出 `rehearsed` 说明抓取、点击、输入这条链路是好的；输出 `error` 并说明原因时，
先照着 `docs/architecture.md` 的选择器表排查，再考虑真的发送。

### 一个必须知道的行为

点「立即沟通」时，**BOSS 会用它自己的模板先发一条默认招呼语**（内容大致是
"我是 XX 学校 XX 专业的本科生，有信心胜任 XX 职位，希望您能看看我的资料"）。
这是平台行为，不是本工具发的。随后本工具发送的那条会紧接着出现，所以一个 HR
会看到两条开头相似的消息。发布前请想清楚这是否是你想要的。

全局参数：`--data-dir <路径>` 可以把数据放到别处（比如跟着仓库走）。

## 过滤规则

`list` 会按顺序检查，任何一条不通过就剔除，并记下原因：

| 规则 | 正式岗（默认） | `--intern`（找实习） |
|---|---|---|
| 标题含「实习/助理/标注」 | 剔除 | 保留 |
| 日薪/时薪（`元/天`、`元/时`） | 剔除 | 保留 |
| 销售/兼职/猎头/合伙人 | 剔除 | 剔除 |
| 匿名雇主（公司名含「某」） | 剔除 | 剔除 |
| 学历要求高于你（卡片字段） | 剔除 | 剔除 |
| 标题/标签含学位词（研究生/硕士/博士/硕博/MBA） | 剔除 | 剔除 |
| `--for-fresh` 时经验要求高于应届 | 剔除 | 剔除 |
| 标题/标签不命中任何方向 | 剔除（`--all` 关闭） | 同左 |
| 明确排除的方向（机器人/具身/硬件/单片机/平面设计） | 剔除 | 剔除 |
| 内容制作类（制作/剪辑/文案/短剧…） | 剔除（`allow_content_jobs` 放开） | 同左 |
| 不像正经实习（众包/实训/讲师/招生/直播…） | 剔除 | 剔除 |
| 没有 AI 相关词（纯全栈/后端） | **保留**；`--require-ai` 才剔除 | 同左 |

方向词表和三类排除词都在 `src/boss_greet/filters.py`，但**日常调整用配置就行**：

```toml
[filter]
require_ai_signal = false      # true = 只留有 AI 相关词的岗位
allow_content_jobs = false     # true = 保留 AIGC 制作/剪辑/文案
extra_ai_terms = ["具身智能"]   # 追加 AI 信号词（并进内置词表）
extra_exclude_terms = ["保险"]  # 追加排除方向
```

排序按 HR 活跃度（在线 > 刚刚 > 今日）再按薪资下限，因为**先发会回你的人**比先发高分的人更划算。

## 安全设计

这个工具的每一步都在防"手滑"和"翻车"：

1. **`--yes` 才发送**。不带它只打印预览。
2. **双配额**：`max_per_batch` 默认 10，`daily_cap` 默认 20，到顶就停。
3. **不重复**：`state.json` 记录已发链接与已打扰的公司，重跑会跳过。公司名会做归一化
   （去括号、空白、`有限公司/科技/集团` 等后缀），所以「森域星禾」和「森域星禾科技」算同一家。
4. **验证码即停**：页面出现滑块/限流提示时抛 `RiskControlError`，整批中止，不重试。
5. **发送后回读校验**：读聊天记录里有没有这段文字，没有就标 `partial` 并在日志里留证据。
6. **节奏随机**：岗位间 3-8 秒抖动，避免固定间隔这种明显的机器特征。
7. **死岗不硬发**：点之前先看岗位有没有沟通按钮，已关闭的直接跳过并记进 `state.json`；
   同一岗位失败 `max_attempts`（默认 2）次后不再重试。
8. **发之前可预检**：`boss-greet check --prune` 会逐个打开候选链接，把失效的删掉。
9. **JD 门槛只标记不拦截**：`boss-greet scan` 读 JD 正文，标出学历/专业/经验/证书门槛；
   默认保留全部岗位，需要过滤时显式加 `send --skip-mismatch`。

**为什么 JD 门槛默认不自动拦**：JD 文案千奇百怪，"计算机相关专业"和"仅限计算机专业"字面
只差几个字，规则判断一定会有误杀。所以默认把判断结果摆给你看，拦截权留给你。

即便如此，**你仍然应该只发你愿意亲自跟进的那几个岗位**。批量撒网既浪费 HR 时间，也更容易被封。

## 已知限制

- 依赖 BOSS 直聘的页面结构。站点改版后 `crawler.py` 的 `EXTRACT_JS` 和 `sender.py` 的选择器
  可能需要同步更新——这是这类工具的天生成本，代码里已经把它们集中放在文件顶部。
- **未登录时薪资字段是空的**：BOSS 对未登录访客隐藏薪资（渲染成 `.zp-hide-salary`）。
  先 `boss-greet login` 再抓才有薪资，`--min-salary` 才有意义。
- **岗位会过期**：BOSS 上的实习岗下线很快，隔天的候选清单里经常有一批「职位已关闭」。
  建议每次发送前先跑 `boss-greet check --prune`，否则会把配额浪费在死岗上
  （这类岗位扣掉配额、要等十几秒、还会被误计为失败）。
- 只抓列表页能看到的字段（标题/公司/薪资/经验/学历/标签），**不抓 JD 正文**——
  那需要逐条开详情页，代价是十倍的请求量和更高的风控概率。
- 不发送简历附件。要发简历请自己在聊天窗口里发。
- 没有 LLM。热门开源竞品里"AI 匹配""AI 打招呼"那类功能这里刻意不做：
  它们需要你额外配模型 key，而且生成内容容易编造你并不具备的经历。

## 受限环境（容器 / CI / 沙箱）

`browser.launch()` 用 `subprocess.Popen` 起 Chrome。如果父进程被装在带 Job 对象的容器里
（部分 CI、某些安全软件、浏览器沙箱），Chrome 会在启动后立刻退出，表现为：

```
RuntimeError: Chrome 启动了但 20s 内没打开调试端口 9222
```

这时手工起一个浏览器，再让 CLI 连上去即可（端口已监听时它不会自己启动）：

```bash
chrome --remote-debugging-port=9222 --user-data-dir=/tmp/boss-profile about:blank
boss-greet --data-dir ./data crawl -p "后端" -c 上海 -n 10
```

## 项目结构

```
src/boss_greet/
  cli.py        # 命令行与流程编排
  crawler.py    # 抓列表页 → Job
  filters.py    # 过滤与排序（规则都在这）
  greeting.py   # 模板渲染与自检
  sender.py     # 点「立即沟通」+ 发送 + 回读校验
  storage.py    # CSV / 清单 / 状态 / 日志
  browser.py    # Chrome 定位、启动、CDP 会话
  cities.py     # 城市名 → 编码
  config.py     # 配置与目录
tests/          # 纯函数单测，不碰网络
```

## 贡献

欢迎 PR，尤其是**选择器适配**（站点改版后最有用）和**过滤规则**。
提交前跑 `pytest` 和 `ruff check .`，详见 [CONTRIBUTING.md](CONTRIBUTING.md)。

## License

[MIT](LICENSE)

---

## English

`boss-greet` is a local, rate-limited CLI that crawls BOSS Zhipin job listings, filters
them with transparent rules, and sends a greeting message to selected recruiters over CDP.

It is **greeting-only** — no resume attachments, no LLM, no fabricated claims. Every send
is verified by reading back the chat history, and the tool refuses to run without `--yes`.

**This violates the platform's Terms of Service and may get your account restricted.**
Use it on your own account, at low volume, at your own risk. See [DISCLAIMER.md](DISCLAIMER.md).
