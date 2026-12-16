# モデル自動振り分け(Sonnet 通常 / advanced-expert 高度処理)

## 導入(Windows PowerShell。Python 3 が必要)
```
python install.py            # 導入・更新(何度実行しても重複しません)
python install.py --dry-run  # 変更せず確認
python install.py --uninstall
```
導入後は Claude Code を **完全に再起動**(新規セッション)してください。

## 確認・操作
- 状態: `python ~/.claude/scripts/check-model-updates.py status`
- 強制制御を一時停止: `~/.claude/model-routing.json` の `"enforce"` を `false` に(戻せば再開)
- 高度処理モデル変更: `python ~/.claude/scripts/check-model-updates.py apply --advanced opus`
- 変更を戻す: `... restore`  /  完全に元へ: `python install.py --uninstall`(`~/.claude/backups/` にも保存)
- 更新確認の強制実行: `... check --force`(通常は7日に1回、起動時に背景で実行)
