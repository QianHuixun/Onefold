# Onefold · 归一

把多个来源里「同一件事」的报道合并成一个事件，每个事件配一句话摘要，再用这几家报道写一篇能直接读完的 AI 长文。

> Manifold reports, onefold story.

## 状态

前后端已在本地跑通，部署目标服务器待定（原先部署在公司机器上，已撤下）。

v0.3 · 事件详情默认是「AI 长文」，可切「事件进展」「来源对照」「追问」；长文可以逐句核查，追问的答案带原文引用。首页顶部有每日简报。
产品需求见 [docs/PRD.md](docs/PRD.md)（Word 版：[docs/PRD.docx](docs/PRD.docx)）。

## 技术栈

| 层 | 选择 |
| --- | --- |
| 后端 | Python 3.12+ · FastAPI · SQLModel |
| 数据库 | SQLite（WAL）+ FTS5，中文 jieba 预分词 |
| 前端 | React 19 · TypeScript · Vite |
| 部署 | Nginx 静态托管 + uvicorn，单机 |

## 本地运行

```bash
# 后端
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m app.cli seed --force      # 建表 + 灌示例数据
.venv/bin/uvicorn app.main:app --port 8000    # 接口文档 /docs

# 前端（另开一个终端）
cd web
npm install
npm run dev                                    # http://127.0.0.1:5173
```

抓取真实 RSS，再跑数据管道：

```bash
.venv/bin/python -m app.cli fetch --limit 10      # 抓
.venv/bin/python -m app.cli pipeline              # 抽取 → 去重 → 聚类 → 摘要
.venv/bin/python -m pytest tests -q               # 管道测试
```

摘要走 DeepSeek，配置写进 `.env`（模板见 `.env.example`）：

```bash
cp .env.example .env      # 填 ONEFOLD_LLM_API_KEY
.venv/bin/python -m app.cli summarize --force
```

### AI 长文与每日简报

一句话摘要之外，每个事件还能有一篇 500–1100 字的长文：由同一事件的多家报道写成，文末标明来源，读完不用再跳原文。写作规则放在 `app/prompts/story_system.md`（一套固定的中文写作规范，禁翻案腔、禁破折号、只许写材料里的事实），改这个文件就能调文风，不用动代码。

```bash
.venv/bin/python -m app.cli story --limit 10          # 给最近 10 个还没有长文的事件补写
.venv/bin/python -m app.cli story --force --limit 3   # 重写 3 篇
.venv/bin/python -m app.cli digest --day 2026-11-11   # 生成某天的首页简报
```

访客打开一个还没有长文的事件时，前端会 `POST` 一次按需生成，后端在后台写、页面轮询等正文出现。三道闸在 `.env` 里：`ONEFOLD_STORY_ONDEMAND` 总开关、`ONEFOLD_STORY_DAILY_LIMIT` 每天最多写多少篇、同一事件在写时不会重复调用。

### 事件追踪、追问与核查

同一事件又并进新报道时记一条更新，详情页的「事件进展」按时间倒序列出新增了什么。创建 6 小时后仍有新报道的事件标成「进行中」，7 天没有新报道自动结束。长文不会每次重写，只标记 `story_stale`，由每日任务或读者点「更新长文」触发。

「追问」只读本事件的原文，答案带 `[S1]` 角标，点开回原文。材料里没有的会直说，不接通用聊天。公开接口按 IP 与全局两层限流；问题和回答落 `AskLog` 用于成本统计与评测，IP 只存哈希。

长文工具栏的「核查这篇」会逐句对回原文，分「有直接依据 / 部分依据 / 没找到依据」三档；证据句子由后端按编号从原文取，模型不写引文，避免编造。长文重写后旧核查自动失效。

```bash
.venv/bin/python -m app.cli tracking-backfill       # 用历史文章补更新记录
.venv/bin/python -m app.cli tracking-close          # 结束长期没更新的进行中事件
.venv/bin/python -m app.cli claims --limit 5        # 给已有长文做句级核查
.venv/bin/python -m app.cli story --stale --limit 5 # 重写有新报道的 stale 长文
```

分句、句库、召回、引文校验都在 `app/evidence.py`，三个功能共用。

管道细节、阈值与已知局限见 [docs/pipeline.md](docs/pipeline.md)。

每天 00:00 自动跑整条链路：

```bash
./scripts/install_cron.sh       # 写入 crontab
.venv/bin/python -m app.cli report   # 看每个源最近一次抓取
```

定时方案、systemd timer、日志与补跑见 [docs/scheduling.md](docs/scheduling.md)。

发布到服务器：`./scripts/deploy.sh` + `scripts/provision.sh`，见 [docs/deploy.md](docs/deploy.md)。

静态托管（GitHub Pages）：

```bash
.venv/bin/python -m app.cli export --out web/public/data   # 导出快照
cd web && npm run build:static                              # 产出 web/dist
```

静态模式下前端只读 JSON，管理页与实验台不可用，搜索降级为前端子串匹配；事件进展与句级核查读快照，追问不可用。

Vite 已把 `/api` 代理到 `127.0.0.1:8000`，前端不需要处理跨域。

## 目录

```
app/        后端：models / api / cli / db / evidence（证据层）/ prompts（写作规则）
web/        前端：React + Vite
docs/       PRD（Markdown 为准，docx 为交付版）+ 管道说明
tests/      管道测试（pytest）
design/     视觉规范与四个页面的 HTML 原型（暗色）
scripts/    探针与文档生成脚本
data/       SQLite 与快照（不进版本库）
```

## 接口

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/events` | 事件列表，支持 `topic` / `limit` / `offset` |
| GET | `/api/events/{id}` | 事件详情，含多源文章、相似度、AI 长文、追踪字段 |
| GET | `/api/events?scope=ongoing` | 只看进行中的事件 |
| GET | `/api/events/{id}/updates` | 事件更新记录 |
| POST | `/api/events/{id}/story` | 按需生成这篇长文（后台任务，前端轮询详情） |
| GET | `/api/events/{id}/claims` | 读取句级核查结果 |
| POST | `/api/events/{id}/claims` | 后台生成句级核查 |
| POST | `/api/events/{id}/ask` | 就这件事追问，返回答案与引用 |
| GET | `/api/digest` | 最新一期每日简报，没有则返回 `null` |
| GET | `/api/topics` | 主题列表 |
| GET | `/api/stats` | 事件数、来源数、最后更新时间 |
| GET | `/api/search?q=` | 事件与文章检索（FTS5 + jieba 预分词） |
| GET | `/api/sources` | 公开的来源列表（不含 feed 地址） |

管理接口（需 `X-Admin-Token` 请求头，值取自 `.env` 的 `ONEFOLD_ADMIN_TOKEN`）：

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/admin/sources` | 数据源列表 |
| POST | `/api/admin/sources` | 新增源 |
| PATCH | `/api/admin/sources/{id}` | 改名 / 换主题 / 启停 |
| DELETE | `/api/admin/sources/{id}` | 删除（有文章时拒绝，改用停用） |
| POST | `/api/admin/fetch` | 后台触发一次抓取 |
| GET | `/api/admin/fetch-log` | 最近抓取记录 |
| POST | `/api/admin/events/{id}/articles/{aid}/detach` | 拆出文章，单独成事件 |
| POST | `/api/admin/events/{id}/articles/{aid}/move` | 把文章移到别的事件 |
| POST | `/api/admin/events/{id}/merge` | 整个事件并入另一个 |
| GET | `/api/admin/eval/pairs` | 待标注的文章对 |
| POST | `/api/admin/eval/pairs/{id}` | 提交标注 |
| GET | `/api/admin/eval/metrics` | 阈值扫描与 P/R/F1 |
| POST | `/api/admin/story` | 后台批量补写长文（`limit` / `force`） |
| POST | `/api/admin/events/{id}/story` | 后台重写单个事件的长文 |
| POST | `/api/admin/digest` | 后台生成某天简报（默认最近有事件的一天） |
| POST | `/api/admin/claims` | 后台批量核查 |
| POST | `/api/admin/tracking/backfill` | 回填事件更新记录 |
| POST | `/api/admin/tracking/close` | 结束长期没更新的进行中事件 |
| POST | `/api/admin/events/{id}/close` | 手动结束事件追踪 |
| POST | `/api/admin/events/{id}/reopen` | 重新打开事件追踪 |

## 路由

| 路径 | 页面 |
| --- | --- |
| `/` | 今日事件 |
| `/topic/:slug` | 按主题过滤（`ai` / `tech`） |
| `/e/:id` | 事件详情，可分享、可刷新 |
| `/search?q=` | 搜索结果 |
| `/about` | 关于：定位、流程、数据来源、免责 |
| `/admin` | 数据源管理 |
| `/admin/eval` | 阈值实验台 |

前端用 react-router，服务端要配 SPA 回退（nginx `try_files $uri $uri/ /index.html`，`provision.sh` 里已经带上）。

实验台用法与口径见 [docs/eval.md](docs/eval.md)，中文检索方案见 [docs/search.md](docs/search.md)。

## 快捷键

| 键 | 作用 |
| --- | --- |
| ⌘K / Ctrl+K | 打开搜索面板 |
| ↑ ↓ | 在结果间移动 |
| ↵ | 打开选中项（事件进详情，文章开原文） |
| Esc | 关闭面板 / 详情 |

## 收藏与已读

无账号，状态存在浏览器 `localStorage`（PRD 4.1 的有意取舍）：

| key | 内容 |
| --- | --- |
| `onefold_read` | 已读事件 id 数组 |
| `onefold_starred` | 收藏事件 id 数组 |
| `onefold_admin_token` | 管理令牌 |

列表上方有「全部 / 未读 / 收藏」筛选，收藏不为空时出现「导出」，把收藏导出成 JSON（F16）。换设备不同步，清缓存会丢——这是零注册的代价。

## 约定

- 品牌名统一写作 `Onefold`（首字母大写，连写），中文名「归一」
- 只做桌面端，`min-width: 1200px`，不写响应式
- 提交信息用中文或英文均可，一句话说清做了什么
