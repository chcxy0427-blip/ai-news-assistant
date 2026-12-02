# 知更 AI 新闻助手：项目说明与 GitHub 上传指南

更新日期：2026 年 12 月 2 日。代码基线：v0.3.0，提交 a2aa820。本文记录已经实现的内容、实现方式、验证结果及后续计划；文档更新会形成单独的 Git 提交。

## 1. 项目现在在哪里

当前继续开发和运行的项目根目录是：

```text
C:\Users\cxy\Documents\Codex\2026-12-01\xian\outputs\ai-brief-v3
```

这个目录里有源码、README、启动脚本和隐藏的 .git 目录。后续修改代码和执行 Git 命令，都应在这个目录进行，不要在外层 xian 目录操作，也不要误改 ai-brief-v1 或 ai-brief-v2。

双击根目录下的 start.cmd 启动。程序会打开本机浏览器，默认地址为 http://127.0.0.1:8000；如果端口被占用，会在 8001–8009 中选择可用端口，以终端显示的地址为准。保持运行窗口打开，关闭服务后每日任务也会停止。

当前没有 GitHub 项目网址：核对时 git remote 没有任何远程配置。本地有 Git 提交，不等于已经上传到 GitHub。上传代码也不等于部署网站；这个 Python 后端仍需在本机或服务器上运行。

交付文件放在同级 outputs 目录：知更-AI简报源码-v3.zip、第三版-真实简报与调用记录.html，以及本说明的浏览器版。源码包包含 .git 历史，不含本地 .env、个人数据和虚拟环境。

## 2. 到目前为止做了什么

第一版建立了可运行的基本应用：Python 后端、订阅偏好页面、示例简报、历史记录、模型工具调用循环，以及依赖和数据库建表文件。

第二版接入真实千问模型与新闻源，增加来源与正文校验、真实运行日志、邮件发送入口及发送状态。手动生成与发邮件分开处理，避免点击生成就直接发信。

第三版围绕“条数不足、来源可信度和运行稳定性”进行了修改：

- 条数改成目标值。先查最近 24 小时；按已选择的策略，不足时补最近 7 天，并显示原始发布时间与“近7天补充”标记。
- 优先官方机构和直接发布者，区分研究预印本、技术社区及媒体来源。来源标签由程序按域名归类，不由模型自己宣称。
- 不足时要求继续检索，并记录目标条数、实际条数、缺口和不足原因，避免拿到一条就无说明地结束。
- 改正历史去重：已生成但没有发送的预览允许重新整理；已发送、发送中或投递结果不确定的链接会被排除。
- 增加摘要审稿、原文依据提取、正文缓存、空聚合页面处理和模型工具参数错误恢复。
- 增加真实工具阶段、失败任务重试、生成时偏好快照，以及按日期、话题、发送状态筛选历史。
- 启动脚本自动准备环境、复用已安装依赖、等待服务就绪后打开浏览器；同一数据目录限制重复启动。
- 调度支持重启后处理当天任务、失败后等待再重试，并限制每天的尝试次数。

## 3. 系统是怎么实现的

技术组合是 Python、FastAPI、SQLite、原生 HTML/CSS/JavaScript；模型使用阿里云百炼的千问兼容接口，邮件使用 QQ 邮箱 SMTP。没有引入 LangChain 或 LangGraph。

页面负责收集偏好和展示结果；FastAPI 接口负责创建任务、读写数据库和发送邮件；后台线程执行 Agent 或定时检查。SQLite 保存 settings、runs、digests、schedule_days 四类记录，启动时执行 schema.sql，并为旧数据库补充第三版所需字段。

### 模型如何决定下一步

agent.py 实现了手写的 Function Calling 循环：每轮把用户偏好、工具说明和此前的工具结果交给模型；模型返回要调用的工具及参数；程序执行后，把结果或错误再交给模型。模型根据新信息决定下一步，直到保存简报并结束。

手写循环的作用是把请求、执行、错误回传和日志留在项目自身代码里，方便观察和修改。它不是把“搜索一次、读三篇、直接发邮件”写死的固定顺序。程序设置的是数量、来源、预算和保存条件等边界；实际工具顺序与次数由模型决定。

目前提供 10 个工具：

- 文件操作：list_dir、read_file、search_content、write_file。
- 受限命令：bash，仅允许 python --version 和 git --version。
- 新闻获取：fetch_feeds、search_news、search_research、fetch_article。
- 结果保存：save_digest。

一次任务最多 28 轮；在轮次之间检查约 360 秒的软预算；单次模型请求超时为 45 秒。聚合搜索最多 4 次，避免反复更换近义词消耗全部轮数。在途请求可能使实际耗时超过软预算。

### 新闻如何筛选和校验

sources.py 解析 RSS/Atom、读取文章正文并过滤发布时间。直接来源包括 OpenAI、Google、MIT、Microsoft Research、NVIDIA，以及 Hugging Face、arXiv、量子位和 IT之家。Google News 用于发现线索；只有聚合标题、没有正文的条目不能直接生成摘要。

程序清理链接跟踪参数、检查重复链接和近似标题，并保留已读取的正文，防止追加 RSS 检索时用较短摘要覆盖它。RSS/搜索缓存约 10 分钟，正文缓存约 6 小时。

保存前校验来源、话题、排除词、重复内容和原文依据。模型给出的摘录不可用时，程序从实际读取的来源中提取辅助依据，不能把模型编出的引文作为证据。随后另做一次不带数量指标的模型审稿，核对摘要和相关性，改写不受原文支持的表述或拒绝条目。模型审稿仍可能误判，不等于独立人工事实认证。

如果实际条数少于目标，程序要求已经进行至少三次不同检索、检查官方来源、检查综合或媒体来源，以及在允许时扩展到 7 天，并提供不足原因。它不能保证任意细分订阅每天都有足够内容。

### 邮件和每日任务如何运行

手动生成只保存简报；历史页面点击发送并确认收件邮箱后，才调用 SMTP。开启每日订阅后，后台每 30 秒检查一次北京时间和当天任务记录，执行生成与发送。生成失败会在满足至少 5 分钟间隔后重试，当天最多尝试 3 次。

发送前通过数据库占位防止重复点击。sent 表示 SMTP 服务接受邮件，不代表收件箱已确认收到；unknown 表示提交过程结果不确定，不会直接自动重发。本轮验收没有实际发送邮件。

## 4. 主要文件与配置

- app.py：HTTP 接口、偏好、数据库、任务线程、定时检查、邮件发送。
- agent.py：模型调用循环、工具执行、摘要审稿及保存校验。
- sources.py：新闻源、正文提取、时间窗口、缓存及来源类型。
- dist/：网页、样式和前端交互。
- bootstrap.py、launch.py、start.cmd、start.sh：环境准备与启动。
- instance.py：防止同一数据目录重复运行的进程锁。
- schema.sql：基础建表；tests/：测试；examples/：真实验收样例。
- README.md、VERIFICATION.md：运行说明与验收记录。
- .env：只放在本地的模型与 SMTP 配置；.env.example 是可提交的配置模板。
- data/：个人偏好、数据库、任务结果和缓存；.venv/：本地 Python 环境。

你的本地配置已保留。文档不记录百炼 API Key、QQ SMTP 授权码或个人收件地址。.env、data/、.venv/ 已被 .gitignore 忽略；核对时 .env 未被 Git 跟踪。不要用 git add -f 强制加入这些文件。

## 5. 已验证什么，哪些还没有解决

第三版验收记录为 45 项自动化测试通过；JavaScript 语法检查通过；Chrome 在桌面和 390px 手机宽度下检查通过；不含个人配置的源码包解压后启动和数据库初始化检查通过。这些是第三版已记录的验收结果，本次写文档没有额外发邮件或重新消耗模型调用。

测试覆盖数量不足时继续检索、时间窗、来源、原文依据、模型参数格式恢复、缓存、未发送预览重生成、失败重试、进程锁，以及邮件状态与防重复发送。

重要限制：你当前“开发者／大模型／交通／目标3条”的最后一次实测，扩展到 7 天后实际仍为 1 条，官方来源 1 条。第三版没有达到“稳定选3就给3”。已经实现的是补充检索与不足解释机制；仍需改善来源覆盖、候选召回和相关性判断。

其他边界：这是本地单用户应用，没有账号系统、多租户和独立常驻任务服务；部分来源不可读取；来源等级不是内容真实性保证；尚未交付正式演示录屏。

## 6. Git 已经做到了哪一步

Git 是本机的版本记录工具；GitHub 是存放远程代码仓库的平台。目前分支为 main，第三版标签为 v0.3.0。第三版目录中的 .git 保留了此前版本的提交历史，不需要把三个版本目录分别上传成三个仓库。

主要提交记录：

- d6320c4：初始化项目。
- cf145fa：可运行的基本版本、模型循环与演示界面。
- 4a111c9：来源校验和便携运行修复。
- d8480cb：第二版真实千问简报校验与明确的邮件发送流程。
- fac5e45：第三版目标条数、官方来源和七天补充。
- bf62d60：摘要核对、工具错误恢复。
- a2aa820：第三版实际验收与不足记录，对应 v0.3.0。

保存文件只改变工作区；git commit 把改动记入本地历史；git push 才把已经提交的内容同步到远程。第一次推送 main 会带上这条分支可达的既有历史，不必重建仓库。

## 7. 第一次上传到 GitHub

先登录 GitHub，创建一个空仓库，例如 ai-news-assistant。可先设为 Private；不要勾选初始化 README、.gitignore 或 License，以免与现有本地历史产生额外合并步骤。操作依据：[GitHub 官方导入指南](https://docs.github.com/en/migrations/importing-source-code/using-the-command-line-to-import-source-code/adding-locally-hosted-code-to-github?platform=windows)。

在 PowerShell 中进入项目目录，确认位置和已有历史：

```powershell
Set-Location 'C:\Users\cxy\Documents\Codex\2026-12-01\xian\outputs\ai-brief-v3'
git status
git log --oneline -8
git remote -v
```

把下面的 YOUR_USERNAME 换成你的 GitHub 用户名；如果创建了不同的仓库名，也要一起替换。只有当前还没有 origin 时才执行 remote add：

```powershell
git remote add origin https://github.com/YOUR_USERNAME/ai-news-assistant.git
git push -u origin main
git push origin v0.3.0
```

main 推送代码和提交历史；最后一条单独推送第三版标签。标签推送规则参见 [GitHub 推送说明](https://docs.github.com/en/get-started/using-git/pushing-commits-to-a-remote-repository)。推送成功后，打开刚创建的仓库页面，检查文件、提交历史和 v0.3.0 标签。

首次认证可按 Git Credential Manager 的提示在浏览器登录。若 HTTPS 命令行直接要求密码，应使用 GitHub 个人访问令牌，而不是 GitHub 登录密码；也可以配置 SSH。不要把令牌放进仓库 URL、文档或 .env.example。参见 [GitHub 认证说明](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/about-authentication-to-github)。

如果提示 origin already exists，先查看 git remote -v；确认地址错误后再用 git remote set-url origin 新地址。遇到 non-fast-forward，应先了解远程新增内容再合并，不要直接强制覆盖。本次只提供上传步骤，没有替你创建或推送 GitHub 仓库。

## 8. 以后需要实时上传吗

不需要实时上传，也不需要每保存一次文件就推送。建议完成一个独立修改、检查通过后做一次本地提交，再在功能完成或一天结束时推送。这样既有清晰记录，也能备份到远程。重要进展及时推送，不必等整个项目全部做完。

以后的一般操作如下；先确认改动范围，再暂存和查看差异：

```powershell
git status
git add .
git diff --cached
git commit -m "fix: improve relevant news retrieval"
git push
```

提交说明应改为本次实际做的事情。没有改动就无需提交；第一次已用 -u 设置好跟踪分支后，通常直接 git push 即可。不要为每次保存文件配置自动 commit 或自动 push，也不要把密钥、个人数据库和缓存当成代码备份。

第四版建议先增加中文权威来源和最近 7 天候选索引，再改进关键词语义匹配与原始来源追溯，减少漏选和无效重复搜索。优先解决内容覆盖和条数不足，再扩展后台常驻运行等能力。
