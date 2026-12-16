#!/usr/bin/env python3
"""モデル更新確認・モデル変更・復元。標準ライブラリのみ。

  hook                 SessionStart用。通知があれば表示し、7日経過時のみ背景で確認を起動
  check [--force]      公式のモデル一覧ページを取得し、新しいモデルIDを検出して通知を保存
  status               現在の設定と確認状況を表示
  apply --advanced X   高度処理モデルを変更(バックアップ・検証・失敗時は自動復元)
  apply --normal X     通常処理モデルを変更
  restore [TIMESTAMP]  apply直前のバックアップから復元

エイリアス(sonnet/opus)は公式側で最新版に追従するため、自動更新は行わない。
新シリーズ等の候補は「通知のみ」。契約内か・追加課金なしかは機械的に確認できないため。
"""
import json, os, re, shutil, subprocess, sys, time, urllib.request
from datetime import datetime, timezone

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CFG = os.path.join(BASE, "model-routing.json")
STATE = os.path.join(BASE, "model-routing-state.json")
LOCK = os.path.join(BASE, "model-routing.lock")
AGENT = os.path.join(BASE, "agents", "advanced-expert.md")
SETTINGS = os.path.join(BASE, "settings.json")
BACKUPS = os.path.join(BASE, "backups")
ALIASES = {"sonnet", "opus", "haiku", "fable"}
ID_RE = re.compile(r"claude-[a-z]+-\d+(?:-\d+)*")
SEED = ["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5", "claude-fable-5-2"]


def rj(p, default):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def wj(p, obj):
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, p)


def now():
    return datetime.now(timezone.utc)


def due(state, cfg):
    t = state.get("last_checked")
    if not t:
        return True
    try:
        age = now() - datetime.fromisoformat(t)
    except Exception:
        return True
    return age.total_seconds() >= cfg.get("check_interval_days", 7) * 86400


def check(force=False):
    cfg, state = rj(CFG, {}), rj(STATE, {})
    if not force and not due(state, cfg):
        return
    # 複数セッションの重複確認防止: 排他的ロック(古いロックは10分で無効)
    try:
        if os.path.exists(LOCK) and time.time() - os.path.getmtime(LOCK) > 600:
            os.remove(LOCK)
        fd = os.open(LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.close(fd)
    except OSError:
        return
    try:
        # 失敗しても再試行しない: 先に確認日時を記録する
        state = rj(STATE, {})
        state["last_checked"] = now().isoformat()
        wj(STATE, state)
        try:
            req = urllib.request.Request(cfg.get("update_source", ""), headers={"User-Agent": "model-routing-check"})
            with urllib.request.urlopen(req, timeout=10) as r:
                text = r.read(2_000_000).decode("utf-8", "replace")
            found = sorted(set(ID_RE.findall(text)))
            if not found:
                raise ValueError("モデルIDを検出できませんでした")
            state["last_result"] = "ok"
        except Exception as e:
            state["last_result"] = "失敗(設定は変更していません): %s" % type(e).__name__
            wj(STATE, state)
            return
        known = set(state.get("known_ids") or [])
        if not known:  # 初回は基準を保存するだけで通知しない
            state["known_ids"] = sorted(set(SEED) | set(found))
        else:
            new = sorted(set(found) - known)
            if new:
                state["known_ids"] = sorted(known | set(new))
                state["pending_notice"] = (
                    "モデル更新確認: 公式ページに新しいモデルID候補 %s があります。自動移行はしていません"
                    "(契約内か・追加課金なしかを自動確認できないため)。opus/sonnet のエイリアスは公式側で最新版に追従します。"
                    "別シリーズへ切り替える場合は、公式の位置付けと料金を確認の上で "
                    "`python %s apply --advanced <別名>` を実行してください。" % (", ".join(new), os.path.abspath(__file__)))
        wj(STATE, state)
    finally:
        try:
            os.remove(LOCK)
        except OSError:
            pass


def hook():
    try:
        sys.stdin.read()
    except Exception:
        pass
    cfg, state = rj(CFG, {}), rj(STATE, {})
    if state.get("pending_notice"):
        msg = state.pop("pending_notice")
        wj(STATE, state)
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": msg}}, ensure_ascii=False))
    if cfg.get("check_interval_days") and due(state, cfg) and not os.path.exists(LOCK):
        kw = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
        if os.name == "nt":
            kw["creationflags"] = 0x00000008 | 0x00000200  # DETACHED_PROCESS | NEW_PROCESS_GROUP
        else:
            kw["start_new_session"] = True
        try:
            subprocess.Popen([sys.executable, os.path.abspath(__file__), "check"], **kw)
        except Exception:
            pass


def valid(m):
    return m in ALIASES or bool(re.fullmatch(ID_RE, m))


def backup_for_apply():
    ts = datetime.now().strftime("apply-%Y%m%d-%H%M%S")
    d, i = os.path.join(BACKUPS, ts), 1
    while os.path.exists(d):  # 同名があっても上書きしない
        i += 1
        d = os.path.join(BACKUPS, "%s-%d" % (ts, i))
    os.makedirs(d)
    for p in (CFG, SETTINGS, AGENT):
        if os.path.exists(p):
            shutil.copy2(p, os.path.join(d, os.path.basename(p)))
    return d


def set_models(normal=None, advanced=None):
    cfg = rj(CFG, {})
    if advanced:
        cfg["advanced_model"] = advanced
        txt = open(AGENT, encoding="utf-8").read()
        new, n = re.subn(r"(?m)^model:.*$", "model: " + advanced, txt, count=1)
        if n != 1:
            raise ValueError("advanced-expert.md に model 行が見つかりません")
        open(AGENT, "w", encoding="utf-8", newline="\n").write(new)
    if normal:
        cfg["normal_model"] = normal
        s = rj(SETTINGS, None)
        if s is None:
            raise ValueError("settings.json を読めません")
        s["model"] = normal
        wj(SETTINGS, s)
    wj(CFG, cfg)


def verify():
    s = rj(SETTINGS, None)
    cfg = rj(CFG, None)
    txt = open(AGENT, encoding="utf-8").read()
    m = re.search(r"(?m)^model:\s*(\S+)\s*$", txt)
    assert s is not None and cfg is not None and m, "構文または model 行が不正"
    assert s.get("model") == cfg["normal_model"], "settings.json と model-routing.json の通常モデルが不一致"
    assert m.group(1) == cfg["advanced_model"], "エージェントと model-routing.json の高度処理モデルが不一致"


def restore(ts=None):
    if not os.path.isdir(BACKUPS):
        sys.exit("バックアップがありません")
    names = sorted(n for n in os.listdir(BACKUPS) if n.startswith("apply-"))
    if ts:
        names = [n for n in names if n == ts or n == "apply-" + ts]
    if not names:
        sys.exit("該当するバックアップがありません")
    d = os.path.join(BACKUPS, names[-1])
    for p in (CFG, SETTINGS, AGENT):
        src = os.path.join(d, os.path.basename(p))
        if os.path.exists(src):
            shutil.copy2(src, p)
    print("復元しました:", d)


def apply(args):
    adv = args[args.index("--advanced") + 1] if "--advanced" in args else None
    nor = args[args.index("--normal") + 1] if "--normal" in args else None
    if not (adv or nor):
        sys.exit("--advanced か --normal を指定してください")
    for m in (adv, nor):
        if m and not valid(m):
            sys.exit("無効なモデル指定: %s (別名 %s か、claude-... 形式の完全IDのみ可)" % (m, "/".join(sorted(ALIASES))))
    if adv == "fable":
        print("注意: fable は Opus より単価が高いモデルです。契約内の利用量と制限を確認してください。")
    d = backup_for_apply()
    try:
        set_models(nor, adv)
        verify()
    except Exception as e:
        restore(os.path.basename(d))
        sys.exit("失敗したため元に戻しました: %s" % e)
    print("変更しました(バックアップ: %s)。新しいセッションから有効です。" % d)


def status():
    cfg, state = rj(CFG, {}), rj(STATE, {})
    print("通常モデル:", cfg.get("normal_model"), "/ 高度処理モデル:", cfg.get("advanced_model"))
    print("最終確認:", state.get("last_checked", "未実施"), "/ 結果:", state.get("last_result", "-"))
    print("確認間隔(日):", cfg.get("check_interval_days"), "/ 次回確認が必要:", due(state, cfg))
    print("未通知のお知らせ:", state.get("pending_notice", "なし"))


if __name__ == "__main__":
    a = sys.argv[1:]
    cmd = a[0] if a else "status"
    if cmd == "hook":
        hook()
    elif cmd == "check":
        check("--force" in a)
        status()
    elif cmd == "apply":
        apply(a[1:])
    elif cmd == "restore":
        restore(a[1] if len(a) > 1 else None)
    else:
        status()
