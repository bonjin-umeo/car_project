#!/usr/bin/env python3
"""PreToolUse hook: WebSearch/WebFetch をメインエージェントから直接実行させず、
advanced-expert への委任を促す。サブエージェント内の呼び出しは許可する。"""
import json, os, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
CFG = os.path.join(os.path.dirname(HERE), "model-routing.json")


def load_cfg():
    try:
        with open(CFG, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def deny(reason):
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "deny",
        "permissionDecisionReason": reason}}, ensure_ascii=False))


def main():
    try:
        d = json.load(sys.stdin)
    except Exception:
        return 0  # 入力を読めない場合は何もしない(通常の権限確認に任せる)
    tool = d.get("tool_name", "")
    if tool not in ("WebSearch", "WebFetch"):
        return 0
    cfg = load_cfg()
    if cfg.get("enforce") is False or os.environ.get("MODEL_ROUTING_DISABLE"):
        return 0  # 停止スイッチ
    agent = cfg.get("advanced_agent", "advanced-expert")
    if os.environ.get("MODEL_ROUTING_DEBUG"):
        try:
            with open(os.path.join(tempfile.gettempdir(), "model-routing-debug.log"), "a", encoding="utf-8") as f:
                f.write(json.dumps({k: d.get(k) for k in ("tool_name", "agent_id", "agent_type", "session_id")}) + "\n")
        except Exception:
            pass
    # 実行主体の識別: agent_type(委任先の種類) と agent_id(サブエージェント内か)
    if d.get("agent_type") == agent:
        return 0
    if d.get("agent_id") and cfg.get("allow_other_subagents_web", True):
        return 0
    # 同一操作の無限リトライ防止: セッション単位で拒否回数を数える
    n = 1
    try:
        p = os.path.join(tempfile.gettempdir(), "model-routing-deny-%s.json" % d.get("session_id", "x"))
        st = {}
        if os.path.exists(p):
            with open(p, encoding="utf-8") as f:
                st = json.load(f)
        n = st.get(tool, 0) + 1
        st[tool] = n
        st["t"] = time.time()
        with open(p, "w", encoding="utf-8") as f:
            json.dump(st, f)
    except Exception:
        pass
    msg = ("%s は高度処理専用エージェントが担当します。Agent ツールで subagent_type=\"%s\" に、"
           "調べる内容・目的・必要な出典の種類をまとめて委任してください。" % (tool, agent))
    if n >= 2:
        msg += "(この操作は既に %d 回拒否されています。直接の再実行は成功しません。必ず委任してください)" % n
    deny(msg)
    return 0


if __name__ == "__main__":
    sys.exit(main())
