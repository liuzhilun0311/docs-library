"""Apply bilingual terminology and sentence corrections to cached translations."""
import re
import json
from pathlib import Path

NAMES = {
    "Orca":"虎鲸|奥卡|逆戟鲸", "Claude Code":"克劳德·代码|克劳德代码|克劳德·科德|Claude *代码",
    "Claude":"克劳德|克洛德", "Codex":"法典", "Cursor":"光标|游标", "Linear":"线性",
    "Conductor":"指挥家|指挥|导体", "Jira":"吉拉", "Antigravity":"反重力",
    "Google Play":"谷歌游戏", "Google":"谷歌", "Apple Silicon":"苹果硅",
    "Apple":"苹果", "Intel":"英特尔", "AppImage":"应用程序图像|应用程序映像",
    "Arch Linux":"架构Linux|架构 Linux", "Home Manager":"家庭管理器",
    "OpenAI":"开放人工智能", "xAI":"人工智能", "OpenRouter":"开放路由器",
    "Muse Code":"缪斯密码|缪斯代码|Muse *代码", "Muse":"缪斯", "Grok Build":"格罗克构建|Grok *构建",
    "Grok":"格罗克", "OpenCode":"开放代码", "Pi":"圆周率", "OMP":"欧姆普",
    "Aider":"艾德尔", "Goose":"鹅", "Amp":"放大器", "Kiro":"基罗",
    "CodeBuddy":"码友", "Node":"节点", "ZCode":"零码|Z代码", "Kimi Code":"基米密码|Kimi *代码",
    "Kimi":"基米", "MiniMax":"最小最大", "OpenClaw":"开爪", "Hermes Agent":"爱马仕代理",
    "Hermes":"爱马仕", "Copilot":"副驾驶", "MiMo":"MIMO", "Auggie":"奥吉",
    "Slack":"松弛", "Discord":"不和谐", "Telegram":"电报", "iMessage":"短信",
    "Ghostty":"幽灵", "Signal":"信号", "Microsoft":"微软", "Android":"安卓",
    "Windows":"视窗", "macOS":"苹果系统", "SnapShots":"快照", "Gemini":"双子座",
    "1Password":"1密码", "Forgejo":"福尔赫霍", "Gitea":"吉泰亚", "GitCafe":"吉特咖啡馆",
    "Vim":"维姆", "CLIProxyAPI":"CLI代理API", "App Store":"应用商店",
}
LABELS = set("""Auto|Full access|Auto-accept edits|Supervised|New worktree|Check for Updates|Check|Install|Off|Update|Copy command|Add Repo|Add project|Set up|Update now|Add to PATH|WSL only|Binary path|Sign in|Show command|Skip for now|Show more|Add provider|Resume|Resume in New Chat|Open agents as|Set all to Chat|Chat|Add Command|Local only|Run both|Save local setup|Show hidden worktrees|Hide non-Orca worktrees|New thread|Permissions|Settings|Providers|Add account|Sign out|Restart|Auto-setup|Nightly|Stable|perf|Open|Save|Cancel|Apply|Enable|Disable|Done|Finish|Full Access|Allow once|Allow always|Always allow|Deny|Allow|Connect|Disconnect|Copy link|Start thread|Add environment|Add server|Add a setup script|Copy|Continue|Refresh|New project|Add Project|Add folder|Open folder|Clone repository""".split("|"))

PHRASES = {
    "orca-linear":"orca-linear",
    "in a structured chat to inspect Orca's servers next to the agent's own and manage available sign-ins and connections.":"，即可在结构化对话中并排查看 Orca 和编程助手各自的服务器，并管理登录和连接。",
    "Composer: Cycle Host":"输入框：切换主机", "PR watching":"跟踪 PR",
    "Watch / babysit a PR":"持续跟踪 PR", "Work on PR":"处理 PR",
    "Create PR":"创建 PR", "Agent PR tools":"编程助手的 PR 工具",
    "PR rollup badge":"PR 汇总标记", "Checks":"检查", "Kiro CLI":"Kiro CLI",
    "A finished turn collapses to its answer. If the agent reports a failed turn, the turn ends instead of continuing to show as running.":"每轮对话结束时，界面会折叠执行过程，只显示回答。如果助手报告执行失败，本轮对话随即结束，界面也会清除运行状态。",
    "You can permanently delete an Orca chat from its sidebar row, the bot's":"要永久删除 Orca 对话，可以在侧边栏找到该对话，或打开机器人的",
    "that runs agents keeps its own list. Pick the host with the host picker at the top of the page. A host with no servers offers":"都有独立的服务器列表。请在页面顶部选择运行编程助手的主机。若主机尚未配置服务器，可选择",
    "Intel Macs":"搭载 Intel 处理器的 Mac", "Nix (flakes, Nix 2.30+)":"Nix（使用 flakes，需 Nix 2.30 或更高版本）",
    "Windows Subsystem for Linux":"Windows Subsystem for Linux（WSL）",
    "Set":"设置", "Git blame":"Git blame", "GitHub Releases":"GitHub Releases",
    "Ghostty import":"导入 Ghostty 配置", "Claude usage polling":"轮询 Claude 用量",
    "Forgejo/Gitea":"Forgejo/Gitea", "Composer context":"输入框中的上下文",
    "Inline review comments":"行内审查评论", "Turn diffs":"单轮对话的代码改动",
    "Requirements":"准备工作", "Desktop app":"桌面版", "Mobile app":"移动版",
    "Start server and open web app":"启动服务器并打开 Web 应用",
    "Start server without browser":"仅启动服务器", "Reclaim database space":"回收数据库空间",
    "Multiple instances":"多个实例", "Claude Agent Teams":"Claude Agent Teams",
    "Binary path":"可执行文件路径", "Google Agent Platform":"Google Agent Platform",
    "Goose & Auggie":"Goose 与 Auggie", "Claude in Chrome":"Claude in Chrome",
    "Add to PATH":"Add to PATH", "Git status":"Git status", "Git ref":"Git 引用",
}


def wording(source, translated, tag):
    key = " ".join(source.split())
    if not key or not translated:
        return translated
    text = translated.strip()
    if key in NAMES or (tag in ("strong", "kbd", "b") and (
            key in LABELS or ("→" in key and len(key) < 125))):
        text = key
    elif key in PHRASES:
        text = PHRASES[key]
    elif key != text:
        for name, aliases in NAMES.items():
            if name in key and (name not in text or name == "Linear") and re.search(r"\b" + re.escape(name) + r"\b", key):
                text = re.sub(aliases, name, text)
        if re.search(r"agent", key, re.I) and not re.search(r"proxy|user.agent|ssh.agent|authenticat.*agent", key, re.I):
            text = re.sub("代理商|代理人|代理程序|代理|客服人员|经纪人|智能体", "编程助手", text)
            text = text.replace("子编程助手", "子助手").replace("编程编程助手", "编程助手")
        for english, wrong, right in (
            ("thread","线程|话题|螺纹","会话"), ("worktree","工作树木|工作树状结构","工作树"),
            ("checkout","结账|结帐","检出目录"), ("composer","作曲家|作曲器|作曲者|撰写器|编写器","输入框"),
            ("pr","公关","PR"), ("check","支票","检查"), ("turn","跑步转弯|正在运行的转弯","当前轮次"),
            ("turn","转弯","轮次"), ("repo","存储库","仓库"),
            ("provider","提供程序|提供者|供应商|提供商","服务提供方"),
            ("client","客户(?!端)","客户端"), ("repository","存储库|资料库","仓库"),
            ("token","代币","Token"), ("turn","转向差异","本轮改动"),
            ("issue","线性问题|工单问题","议题"), ("pull request","拉取请求","Pull Request"),
            ("prompt","提示符文本","提示词"), ("auto","汽车","自动"),
            ("import","进口","导入"), ("set","套装","设置"), ("branch","树枝","分支"),
            ("stash","藏匿","暂存"), ("web app","网络应用程序","Web 应用"),
            ("desktop app","桌面应用程序","桌面应用"), ("mobile app","移动应用程序","移动应用"),
        ):
            if english in key.lower():
                text = re.sub(wrong, right, text)
        text = text.replace("您", "你").replace("帐户", "账号").replace("内嵌评论评论","行内审查评论")
        text = re.sub(r"(?<=[\u4e00-\u9fff])(?=[A-Za-z0-9])|(?<=[A-Za-z0-9])(?=[\u4e00-\u9fff])", " ", text)
    return translated[:len(translated)-len(translated.lstrip())] + text + translated[len(translated.rstrip()):]


def review(source, target):
    # Older Orca snapshots include an extra layout div in the translated copy.
    def nodes(article):
        return [node for node in article.iter() if node.tag != "div"]
    en, zh = nodes(source), nodes(target)
    if [n.tag for n in en] != [n.tag for n in zh]:
        raise ValueError("English and Chinese article structures differ")
    for original, local in zip(en, zh):
        if original.tag in ("pre", "code") or original.xpath("ancestor::pre|ancestor::code"):
            local.text = original.text
        elif original.text and local.text:
            local.text = wording(original.text, local.text, original.tag)
        if original.tail and local.tail and not original.xpath("ancestor::pre|ancestor::code"):
            local.tail = wording(original.tail, local.tail, "tail")
    for original, local in zip(en, zh):
        if original.tag in ("p", "li", "td", "h2", "h3"):
            sentence = " ".join(original.text_content().split())
            parts = SENTENCES.get(sentence)
            if parts and len(parts) == len(local)*2+1:
                local.text = parts[0]
                for child, label, tail in zip(local, parts[1::2], parts[2::2]):
                    if label and not len(child) and child.tag != "code":
                        child.text = label
                    child.tail = tail


SENTENCES = json.loads(Path(__file__).with_name("sentences.json").read_text(encoding="utf-8"))
