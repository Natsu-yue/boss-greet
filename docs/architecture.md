# 架构

两份文件决定了这个工具的寿命：`crawler.py` 里的 `EXTRACT_JS`，和 `sender.py` 里的选择器。
其余部分是纯逻辑，站点改版也不受影响。

## 数据流

```
关键词+城市
   │
   ▼
crawler.fetch_keyword()  ── 打开搜索结果页，滚动加载，跑 EXTRACT_JS
   │                        → Job(link, title, company, salary, city, experience, degree, tags)
   ▼
jobs/crawl-<时间>.csv    ── 全明文，可手工编辑；load_all_jobs() 跨文件按 link 去重
   │
   ▼
filters.rejection_reason() ── 逐条判断，返回 None 或原因
   │                          → rank() 按 HR 活跃度 + 薪资排序
   ▼
shortlist.json           ── 带 index，send --only 就按它取
   │
   ▼
sender.send_one()        ── 打开详情页 → 点「立即沟通」→ 输入 → 发送 → 回读校验
   │
   ▼
logs/apply-<日期>.jsonl  ── 一行一条结果；state.json 记录已发 link 与当日计数
```

## 为什么先起浏览器再 attach

`browser.launch()` 用 `subprocess.Popen` 启动 Chrome 并等调试端口就绪，然后
DrissionPage 通过 `ChromiumOptions.set_local_port()` 连上去。

反过来做（让 DrissionPage 自己启动）在受限环境里会踩坑：父进程若是带 Job 对象的容器
（CI、某些沙箱、部分安全软件），Chrome 子进程会被立刻回收，表现为
`BrowserConnectError 127.0.0.1:9222`，而错误信息完全看不出真正原因。

拆开之后，失败点变得明确：端口起不来就是启动失败，端口起得来但连不上才是 DrissionPage 的问题。

## 发送校验为什么用"回读整页文本"

`display: none` 的元素、富文本渲染、气泡内的换行与空格，都会让逐元素比对失效。
直接把 `document.body.innerText` 拉出来、去掉空白、看前 14 个字在不在，是对渲染差异
最不敏感的判据。

注意输入框是 `<textarea>`，它的内容**不会**出现在 `innerText` 里，所以"文字在页面上"
不会把"其实没发出去"误判成成功。

## 选择器清单（改版时主要看这里）

BOSS 在 2026 年改过一版列表页结构（`li.job-card-wrapper` → `li.job-card-box`），
所以选择器都是「新版优先、旧版兜底」，两套同时保留一段时间。

| 用途 | 选择器 | 文件 |
|---|---|---|
| 岗位卡片容器 | `li.job-card-box` → `.job-card-box` → `li.job-card-wrapper` → `.job-card-wrapper` | crawler.py |
| 岗位名 + 详情链接 | `a.job-name` → `.job-name` | crawler.py |
| 区域 | `.company-location` → `.job-area` | crawler.py |
| 薪资 | `.job-salary` | crawler.py |
| 公司名 | `.boss-name` → `.company-name` | crawler.py |
| 技能/经验/学历标签 | `.tag-list li` | crawler.py |
| 立即沟通/继续沟通 | `a.btn-startchat` → 文本含「立即沟通」的 `a`/`button` | sender.py |
| 聊天输入框 | `#chat-input` → `.chat-input` → `textarea.input-area`（是 `contenteditable` 的 div，**没有 `value`**） | sender.py |
| 发送 | 回车（CDP `Input.dispatchKeyEvent`，需先 `click()` 聚焦）→ 按钮 `button.btn-send` 作退路 | sender.py |
| 发送按钮 | `.btn-send` → `.send-message` → `.chat-op .btn-send` | sender.py |
| 关闭弹窗 | `.dialog-container .close` 等 | sender.py |

多候选是刻意的：站点在 A/B 测试里会换 class，按顺序试成本很低。

**未登录时薪资会被隐藏**（页面渲染成 `span.job-salary` 空值 + `.zp-hide-salary` 提示），
所以 `crawl` 出来的 `salary` 可能为空——先 `boss-greet login` 再抓。

## 已知的取舍

- **不抓 JD 正文**：每多开一个详情页，请求量翻十倍，风控概率也翻十倍。列表页的
  标题+技能标签足够做第一轮筛选。
- **不做 LLM 匹配**：需要用户额外配 key，且生成内容容易编造经历。规则能解释、能 debug。
- **不做并发**：串行是慢，但并发是这类工具被封的头号原因。
- **不自动回复 HR**：那会把"打招呼"变成"替你聊天"，责任边界就模糊了。
