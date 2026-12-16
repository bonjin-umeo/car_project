#!/usr/bin/env python3
"""モデル自動振り分けを ~/.claude(または CLAUDE_CONFIG_DIR)へ導入する。何度実行しても重複しない。

  python install.py              導入/更新
  python install.py --uninstall  導入物を取り除く(他の設定は保持)
  python install.py --dry-run    変更せず内容を表示
"""
import json, os, re, shutil, sys
from datetime import datetime

SRC = os.path.dirname(os.path.abspath(__file__))
BASE = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
B, E = "<!-- model-routing:begin -->", "<!-- model-routing:end -->"
FILES = ["agents/advanced-expert.md", "hooks/enforce-model.py", "scripts/check-model-updates.py"]
MARKERS = ("enforce-model.py", "check-model-updates.py")
DRY = "--dry-run" in sys.argv


def p(*a):
    return os.path.join(BASE, *a)


def rj(path):
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as f:
        return json.load(f)  # 壊れていれば例外で停止(上書きしない)


def wj(path, obj):
    if DRY:
        return
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
        f.write("\n")


def backup(ts):
    d = p("backups", "install-" + ts)
    if DRY:
        return d
    os.makedirs(d, exist_ok=True)
    # 認証情報(.credentials.json など)は対象外。設定本体のみ。
    for rel in ("settings.json", "CLAUDE.md", "agents/advanced-expert.md", "model-routing.json"):
        if os.path.exists(p(rel)):
            dst = os.path.join(d, rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(p(rel), dst)
    return d


def strip_ours(s):
    for ev in list((s.get("hooks") or {}).keys()):
        groups = []
        for g in s["hooks"][ev]:
            hs = [h for h in g.get("hooks", []) if not any(m in h.get("command", "") for m in MARKERS)]
            if hs:
                g["hooks"] = hs
                groups.append(g)
        if groups:
            s["hooks"][ev] = groups
        else:
            del s["hooks"][ev]
    if not s.get("hooks"):
        s.pop("hooks", None)


def cmd(script):
    py = sys.executable.replace("\\", "/")
    return '"%s" "%s"' % (py, p(*script.split("/")).replace("\\", "/"))


def md_without_block(txt):
    return re.sub(r"\n*" + re.escape(B) + r".*?" + re.escape(E) + r"\n*", "\n", txt, flags=re.S)


def install():
    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    s = rj(p("settings.json"))
    bdir = backup(ts)
    for rel in FILES:
        if not DRY:
            os.makedirs(os.path.dirname(p(rel)), exist_ok=True)
            shutil.copy2(os.path.join(SRC, rel), p(rel))
    # 中央設定: 既にある場合(モデル変更済みなど)は利用者の値を保持し、足りない項目だけ補う
    cfg = rj(os.path.join(SRC, "model-routing.json"))
    cur = rj(p("model-routing.json"))
    cfg.update(cur)
    wj(p("model-routing.json"), cfg)
    if cur.get("advanced_model") and not DRY:  # 保持した高度処理モデルをエージェントへ反映
        t = open(p("agents/advanced-expert.md"), encoding="utf-8").read()
        t = re.sub(r"(?m)^model:.*$", "model: " + cur["advanced_model"], t, count=1)
        open(p("agents/advanced-expert.md"), "w", encoding="utf-8", newline="\n").write(t)
    # settings.json: 既存のフック・権限・MCP等は保持し、こちらの2件だけ入れ替える
    prev = s.get("model")
    if "previous_model" not in cfg:  # 初回導入時のみ、導入前のmodel設定を記録(アンインストールで復元)
        cfg["previous_model"] = prev if prev != cfg["normal_model"] else None
        wj(p("model-routing.json"), cfg)
    strip_ours(s)
    s["model"] = cfg["normal_model"]
    hk = s.setdefault("hooks", {})
    hk.setdefault("PreToolUse", []).append({"matcher": "WebSearch|WebFetch", "hooks": [
        {"type": "command", "command": cmd("hooks/enforce-model.py"), "timeout": 10}]})
    hk.setdefault("SessionStart", []).append({"hooks": [
        {"type": "command", "command": cmd("scripts/check-model-updates.py") + " hook", "timeout": 10}]})
    wj(p("settings.json"), s)
    # CLAUDE.md: 既存内容は残し、目印付きブロックだけ追加/更新
    cur_md = open(p("CLAUDE.md"), encoding="utf-8").read() if os.path.exists(p("CLAUDE.md")) else ""
    block = open(os.path.join(SRC, "CLAUDE.block.md"), encoding="utf-8").read().strip()
    new_md = md_without_block(cur_md).rstrip() + ("\n\n" if cur_md.strip() else "") + B + "\n" + block + "\n" + E + "\n"
    if not DRY:
        open(p("CLAUDE.md"), "w", encoding="utf-8", newline="\n").write(new_md)
    print("導入完了(dry-run)" if DRY else "導入完了", "->", BASE)
    print("  バックアップ:", bdir, "/ 以前の model 設定:", prev)
    print("  Python:", sys.executable)


def uninstall():
    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    bdir = backup("pre-uninstall-" + ts)
    s = rj(p("settings.json"))
    strip_ours(s)
    c = rj(p("model-routing.json"))
    if s.get("model") == c.get("normal_model"):
        if c.get("previous_model"):
            s["model"] = c["previous_model"]
        else:
            s.pop("model", None)
    wj(p("settings.json"), s)
    if os.path.exists(p("CLAUDE.md")):
        t = md_without_block(open(p("CLAUDE.md"), encoding="utf-8").read()).strip()
        if t:
            open(p("CLAUDE.md"), "w", encoding="utf-8", newline="\n").write(t + "\n")
        else:
            os.remove(p("CLAUDE.md"))
    for rel in FILES + ["model-routing.json", "model-routing-state.json"]:
        if os.path.exists(p(rel)):
            os.remove(p(rel))
    print("取り除きました。バックアップ:", bdir)


if __name__ == "__main__":
    uninstall() if "--uninstall" in sys.argv else install()
