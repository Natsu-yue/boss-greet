# 贡献指南

## 环境

```bash
python -m venv .venv
. .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
pytest
ruff check .
```

测试全部是纯函数测试（过滤规则、模板渲染、存储、配置、城市映射），**不访问网络、
不启动浏览器**，所以可以在 CI 里随便跑。

## 最有价值的贡献

### 1. 选择器适配

BOSS 直聘改版后，最可能坏的是两处，都集中在文件顶部：

- `src/boss_greet/crawler.py` 的 `EXTRACT_JS`（列表页卡片字段）
- `src/boss_greet/sender.py` 的 `CHAT_INPUT_SELECTORS` / `SEND_BUTTON_SELECTORS`

改的时候请顺手更新 `docs/architecture.md` 里的「选择器清单」，并在 PR 描述里说明
你验证时的页面形态。

### 2. 过滤规则

`src/boss_greet/filters.py` 的 `DIRECTIONS` 与 `FORMAL_BAD_TITLE` 是留给用户定制的，
但如果你发现某类岗位被**系统性**误杀（或漏放），提 PR 时请附上两条真实岗位标题作为例子。

规则要保持"能解释"：任何新规则都应该能用一句人话说清楚为什么剔除。

### 3. 平台/浏览器兼容

Windows / macOS / Linux 的 Chrome 定位、Edge 回退、非默认安装路径都值得补。
`browser.py` 的 `find_chrome()` 是唯一入口。

## 不接受的方向

- 指纹伪装、验证码自动识别、代理池、多账号轮换等**规避风控**的功能
- 自动回复 HR、自动投递简历附件、自动发起语音/视频沟通
- 任何需要上传你的简历或账号凭据到第三方服务器的改动

这个项目的边界是"帮你少点几次鼠标"，不是"替你找工作"。

## 提交

- 一次 PR 一件事，描述里写清楚**改了什么、怎么验证的**
- 新增逻辑请带测试；Bug 修复请带能复现的最小用例
- 提交信息用英文祈使句（`fix: ...`、`feat: ...`、`docs: ...`）

## 行为准则

对事不对人。这里讨论的是代码和规则，不是谁该找到什么工作。
