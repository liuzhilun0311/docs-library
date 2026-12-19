# Docs Library

Orca 与 T3 Code 的非官方中文文档归档，提供可离线阅读的中英双语 HTML，以及中英文浅色 PDF。

[在线阅读与下载](https://liuzhilun0311.github.io/docs-library/)

## 阅读与下载

| 教程 | 完整 HTML | 中文 PDF | English PDF |
| --- | --- | --- | --- |
| Orca | [在线阅读 / 离线文件](orca-docs-zh/orca-tutorial.html) | [下载](orca-docs-zh/orca-tutorial-zh-CN.pdf) | [Download](orca-docs-zh/orca-tutorial-en.pdf) |
| T3 Code | [在线阅读 / 离线文件](t3-docs-zh/t3-code-tutorial.html) | [下载](t3-docs-zh/t3-code-tutorial-zh-CN.pdf) | [Download](t3-docs-zh/t3-code-tutorial-en.pdf) |

每套 HTML 包含全部章节和图片，默认中文、浅色，可切换英文与深色。章节链接在文件内部跳转。
PDF 包含章节目录、书签、代码示例和页码。动态视频保留可用的海报图片。

原文来源：

- Orca：https://orca.dev/docs
- T3 Code：https://t3.codes/docs

具体章节数量、生成时间和源站检查时间记录在 [catalog.json](catalog.json)。
这是非官方译本，中文初始译文包含机器翻译和人工修订；产品名与专业术语仍可能需要校对。
源站内容、图片和商标的权利归相应权利人，仓库中的生成器代码许可不替代原文许可。

## 本地更新

需要 Python 3.10+ 和 Chromium 浏览器。Windows 优先使用已安装的 Microsoft Edge。

```powershell
git clone https://github.com/liuzhilun0311/docs-library.git
cd docs-library
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

.\.venv\Scripts\python.exe skills/docs-to-offline/scripts/docs_to_offline.py doctor
.\.venv\Scripts\python.exe skills/docs-to-offline/scripts/docs_to_offline.py check
.\.venv\Scripts\python.exe skills/docs-to-offline/scripts/docs_to_offline.py update
```

浏览器不可用时运行 `python -m playwright install chromium`。
Linux 生成中文 PDF 时还需要安装 Noto Sans CJK 等中文字体。

默认更新模式复用翻译缓存，**不会调用翻译 API**。若有新文本，脚本保存候选版本并输出待翻译文件；
由 AI 助手或人工完成翻译后，导入并继续构建，无需再次抓取：

```powershell
.\.venv\Scripts\python.exe skills/docs-to-offline/scripts/docs_to_offline.py --site orca translations --import-file .cache/orca/pending-translations.json
.\.venv\Scripts\python.exe skills/docs-to-offline/scripts/docs_to_offline.py --site orca resume
```

翻译文件中的每个 `translation` 都需填写；保留 `source` 原文。需要使用 Google 网页翻译接口时，
可以显式添加 `update --translator google`，详细条件见 [工作流说明](skills/docs-to-offline/references/workflow.md)。

| 操作 | 命令尾部 |
| --- | --- |
| 只检查 Orca 更新 | `--site orca check` |
| 更新两套文档 | `update` |
| 只更新 T3 Code | `--site t3 update` |
| 不抓取，重新排版 | `build` |
| 检查现有成品 | `validate` |
| 从已发布 HTML 恢复缓存 | `seed` |

所有命令也支持在子命令前指定 `--root <仓库目录>`。站点入口、选择器、抓取范围和输出目录位于
`configs/sites.json`；术语表位于 `configs/glossary.json`。

缓存 `.cache/` 和工作目录 `.work/` 不提交 Git。**保留 `.cache/` 才能持续复用源文和译文**；
重新克隆时可以从完整 HTML 恢复输入。清理截图、日志时不要顺带删除翻译缓存。

构建在临时目录完成，离线页面和 PDF 验证通过后才替换成品。抓取不完整、出现未翻译文本或验证失败时，
脚本返回非零状态并保留此前成品。检查日志在 `.work/<运行时间>/`。

## 安装 Skill

```powershell
python tools/install_skill.py
```

默认安装到 `~/.codex/skills/docs-to-offline`。已有安装需要显式使用 `--update`。
安装后在新会话中调用：

> 使用 `$docs-to-offline` 更新这个仓库里的 Orca 和 T3 Code，只翻译变化内容，重新生成完整 HTML 和中英文 PDF。

安装版与仓库版使用同一套脚本；仓库更新后重新执行安装命令即可同步。
完整约定见 [SKILL.md](skills/docs-to-offline/SKILL.md)。

## 测试与发布

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe skills/docs-to-offline/scripts/docs_to_offline.py validate
```

GitHub Pages 从 `main` 分支根目录发布 [阅读入口](index.html)。更新成品后，检查 Git 差异，再提交和推送。
Skill 本身不会自动上传文件或发布到 GitHub。频繁更新 PDF 时，可以改用版本化 Releases 分发。

生成器和 Skill 代码采用 [MIT](LICENSE-CODE) 许可；抓取的教程内容不包含在该授权中。
