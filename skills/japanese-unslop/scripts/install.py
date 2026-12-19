#!/usr/bin/env python3
"""Claude Code に入れる・外す（Python 3.8 以上・Mac と Windows）。

何が変わるかを見る: python3 install.py
入れる:             python3 install.py --yes
外す:               python3 install.py --off

Windows では python3 の所を py と打つ。
変えるのは Claude Code の設定フォルダ（普通はホームの .claude）の 2 か所だけ。
  skills/japanese-unslop/  このフォルダのコピー
  settings.json           返事のチェックを 1 行足す（最初に変える前の中身は settings.json.bak に残す）
別のフォルダで試す時は --to フォルダ を足す。
"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NAME = "japanese-unslop"


def is_ours(h):
    text = " ".join([str(h.get("command", ""))] + [str(a) for a in h.get("args") or []]).replace("\\", "/")
    return f"{NAME}/scripts/ja_check.py" in text


def without_ours(settings):
    """このチェックだけを外す。ほかのフックと設定は残す。"""
    new = dict(settings)
    hooks = dict(new.get("hooks") or {})
    groups = []
    for g in hooks.get("Stop") or []:
        rest = [h for h in g.get("hooks") or [] if not is_ours(h)]
        if rest:
            groups.append(dict(g, hooks=rest))
    hooks.pop("Stop", None)
    if groups:
        hooks["Stop"] = groups
    new.pop("hooks", None)
    if hooks:
        new["hooks"] = hooks
    return new


def with_ours(settings, script):
    new = without_ours(settings)
    hooks = dict(new.get("hooks") or {})
    # シェルを通さない形式。空白の入ったフォルダ名でも、Windows でも同じように動く
    entry = {"type": "command", "command": sys.executable, "args": [str(script), "hook"], "timeout": 15}
    hooks["Stop"] = (hooks.get("Stop") or []) + [{"hooks": [entry]}]
    new["hooks"] = hooks
    return new


def main(argv):
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="replace")
    base = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    if "--to" in argv:
        i = argv.index("--to")
        if i + 1 >= len(argv):
            print("--to のあとにフォルダを書いてください")
            return 2
        base = Path(argv[i + 1]).resolve()
        argv = argv[:i] + argv[i + 2:]
    if argv not in ([], ["--yes"], ["--off"]):
        print(__doc__)
        return 2
    dest, path = base / "skills" / NAME, base / "settings.json"
    try:
        text = path.read_text(encoding="utf-8-sig") if path.exists() else ""
        old = json.loads(text) if text.strip() else {}
        if not isinstance(old, dict):
            raise ValueError("中身が設定の形式ではありません")
        new = without_ours(old) if argv == ["--off"] else with_ours(old, dest / "scripts" / "ja_check.py")
    except (OSError, ValueError, AttributeError, TypeError) as e:
        print(f"{path} を読めないので、何も変えませんでした（{e}）")
        return 1
    if not argv:
        print(f"まだ何も変えていません。--yes を付けると、次の 2 つをします。\n1. {dest} にコピーする\n2. {path} の Stop を次の中身にする")
        print(json.dumps(new["hooks"]["Stop"], ensure_ascii=False, indent=2))
        return 0
    if argv == ["--yes"] and dest.resolve() != ROOT:
        shutil.copytree(ROOT, dest, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__", ".DS_Store"))
    if argv == ["--yes"]:
        r = subprocess.run([sys.executable, str(dest / "scripts" / "ja_check.py"), "table"])
        if r.returncode:
            print("言葉の一覧を読めないので、設定は変えませんでした。rules/my.json を直してから、もう一度行ってください")
            return 1
    if new != old:
        base.mkdir(parents=True, exist_ok=True)
        backup = path.with_name("settings.json.bak")
        if path.exists() and not backup.exists():    # 入れる前の中身を、2 回目で上書きしない
            shutil.copyfile(path, backup)
        tmp = path.with_name("settings.json.tmp")
        tmp.write_text(json.dumps(new, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, path)
    if argv == ["--off"]:
        print(f"返事のチェックを外しました。スキルも消す時は、このフォルダを削除してください: {dest}")
    else:
        print("入れました。Claude Code を開き直すと使えます")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
