#!/usr/bin/env python3
"""不自然な日本語を見つける（Python 3.8 以上・標準ライブラリだけ・Mac と Windows）。

ファイルを調べる:     python3 ja_check.py 原稿.md メモ.txt
言葉を足す:           python3 ja_check.py add 誤った言葉 直した言葉
  知らせるだけにする: python3 ja_check.py add 誤った言葉 直した言葉 --note
強さを変える:         python3 ja_check.py level 言葉 stop|note|off
好みの一覧を使う:     python3 ja_check.py taste on|off
今の一覧を見る:       python3 ja_check.py list

Windows では python3 の所を py と打つ。
強さ: stop = 返事を書き直させる / note = 知らせるだけ / off = 使わない
調べない所: コード・URL・ファイルの場所・「」の中（引用や、言葉そのものの話）

終了コード: 0 = stop の言葉なし / 1 = あり / 2 = 調べられなかった
`hook` は Claude Code が呼び出す時の名前。人は使わない。
"""
import hashlib
import json
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RULES = ROOT / "rules"
MINE = RULES / "my.json"          # 自分で足した物。配る物には入っていないので、入れ直しても消えない
TABLE = ROOT / "references" / "words.md"
LEVELS = ("stop", "note", "off")
MAX_REWRITES = 2                  # 1 つの返事を書き直させる回数の上限


class RuleError(Exception):
    pass


def read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as e:
        raise RuleError(f"{path.name} を読めません（{e}）")


def mine():
    v = read_json(MINE) if MINE.exists() else {}
    if not isinstance(v, dict):
        raise RuleError("my.json の書き方が違います")
    return {"add": v.get("add", []), "level": v.get("level", {}), "taste": bool(v.get("taste", False))}


def load(include_off=False):
    """[(行, 正規表現)]。行の kind は common（誰にでも）・taste（好み）・mine（自分で足した）。"""
    my = mine()
    rows = [dict(r, kind="common") for r in read_json(RULES / "common.json")["rules"]]
    rows += [dict(r, kind="taste") for r in read_json(RULES / "taste.json")["rules"]]
    rows += [dict(r, kind="mine") for r in my["add"]]
    out = []
    for r in rows:
        if not r.get("bad") or not r.get("good"):
            raise RuleError("bad（誤った言葉）か good（直した言葉）が空の行があります")
        level = r.get("level", "stop")
        if r["kind"] == "taste" and not my["taste"]:
            level = "off"
        level = my["level"].get(r["bad"], level)
        if level not in LEVELS:
            raise RuleError(f"{r['bad']} の強さは stop・note・off のどれかにしてください")
        if level == "off" and not include_off:
            continue
        try:
            pat = re.compile(r.get("re") or re.escape(r["bad"]))
        except re.error as e:
            raise RuleError(f"{r['bad']} の re が正しくありません（{e}）")
        out.append((dict(r, level=level), pat))
    return out


def strip(text):
    """調べない所を空白にする。行番号が変わらないように改行は残す。"""
    for pat in (r"```.*?(?:```|\Z)", r"`[^`\n]*`", r"https?://[^\s）」]+",
                r"「[^「」]*(?:「[^「」]*」[^「」]*)*」", r"[\w.~-]*/[\w./~-]+\.\w+"):
        text = re.sub(pat, lambda m: re.sub(r"[^\n]", " ", m.group(0)), text, flags=re.S)
    return text


def find(text, rules=None):
    """[{line, word, around, good, level}] を行の順に返す。"""
    clean, lines, out = strip(text), text.split("\n"), []
    for r, pat in (load() if rules is None else rules):
        for m in pat.finditer(clean):
            if not m.group(0):
                continue
            n = clean.count("\n", 0, m.start())
            col = m.start() - (clean.rfind("\n", 0, m.start()) + 1)
            around = lines[n][max(0, col - 12):col + len(m.group(0)) + 10].strip()
            out.append({"line": n + 1, "word": m.group(0), "around": around, "good": r["good"], "level": r["level"]})
    return sorted(out, key=lambda h: (h["line"], h["word"]))


def summary(hits, limit=8):
    rows = {}
    for h in hits:
        rows.setdefault(h["word"], f"「{h['word']}」→ {h['good']}（場所「{h['around']}」）")
    more = f" ほか {len(rows) - limit} 種類" if len(rows) > limit else ""
    return "／".join(list(rows.values())[:limit]) + more


# ---- Claude Code の Stop フック ----

def hook(data):
    """返す物: {} はそのまま終わる。decision=block は書き直し。systemMessage は人への知らせ。"""
    if not isinstance(data, dict):
        return {}
    text = data.get("last_assistant_message")
    if not isinstance(text, str) or not text:
        return {}
    sid = hashlib.sha256(str(data.get("session_id", "")).encode("utf-8")).hexdigest()[:16]
    counter = Path(tempfile.gettempdir()) / f"japanese-unslop-{sid}.txt"
    count = 0
    if data.get("stop_hook_active"):
        try:
            count = int(counter.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            count = MAX_REWRITES      # 回数が分からない時は、続けずに終わる
    try:
        hits = find(text)
    except RuleError as e:
        return {"systemMessage": f"日本語のチェックが動いていません: {e}"}
    stop = [h for h in hits if h["level"] == "stop"]
    if stop and count < MAX_REWRITES:
        try:
            counter.write_text(str(count + 1), encoding="utf-8")
        except OSError:
            pass                      # 次の回で上の except に入り、そこで終わる
        return {"decision": "block", "reason":
                "直前の返事に、不自然な日本語があります: " + summary(stop) +
                "。言葉だけを入れ替えず、文として自然になるように直し、直した返事の全文だけを出してください。"
                "直した事の説明と謝りは書かないでください。"
                "元の文を引用する時や、言葉そのものの話をする時は「」で囲めば対象外です。"}
    try:
        counter.unlink()
    except OSError:
        pass
    if stop:
        return {"systemMessage": f"{MAX_REWRITES} 回書き直しても残った言葉: " + summary(stop, 4)}
    if hits:
        return {"systemMessage": "気になる言葉（書き直しはしていません）: " + summary(hits, 4)}
    return {}


# ---- 人が使うコマンド ----

def table():
    """一覧を表にする。Claude はこの表を読む。"""
    title = {"common": "誰にでも勧められる物", "taste": "好みの物", "mine": "自分で足した物"}
    out = ["# 言い換えの表", "", "`ja_check.py` が `rules/` から作った表。使っている行だけが載る。",
           "強さ「直す」は必ず直す。「見る」は前後を読み、おかしい時だけ直す。"]
    rules = load()
    for kind, name in title.items():
        rows = [r for r, _ in rules if r["kind"] == kind]
        if rows:
            out += ["", f"## {name}", "", "| 不自然な言い方 | 直し方 | 強さ | 直す例 | そのままでよい例 |", "|---|---|---|---|---|"]
            out += ["| {} | {} | {} | {} | {} |".format(
                r["bad"], r["good"], "直す" if r["level"] == "stop" else "見る",
                (r.get("ng") or [r["bad"]])[0], (r.get("ok") or ["なし"])[0]) for r in rows]
    return "\n".join(out) + "\n"


def save(my):
    """壊れた一覧を残さないよう、読めない中身なら元に戻す。"""
    before = MINE.read_bytes() if MINE.exists() else None
    MINE.write_text(json.dumps(my, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    try:
        text = table()
    except RuleError:
        if before is None:
            MINE.unlink()
        else:
            MINE.write_bytes(before)
        raise
    TABLE.write_text(text, encoding="utf-8")


def cmd_add(args):
    level = "note" if "--note" in args else "stop"
    words = [a.strip() for a in args if a != "--note"]
    if len(words) != 2 or not all(words):
        raise RuleError("add のあとに、誤った言葉と直した言葉を 1 つずつ書いてください")
    bad, good = words
    if bad in good:
        raise RuleError("直した言葉の中に誤った言葉が入っています。直しても、また見つかってしまいます")
    if any(r["bad"] == bad and r["kind"] != "mine" for r, _ in load(include_off=True)):
        raise RuleError(f"{bad} は前からある行です。強さは level で変えられます")
    tip = ""
    if len(bad) == 1 and level == "stop":
        level, tip = "note", "（1 文字の言葉はほかの言葉の中でも見つかるので、知らせるだけにしました）"
    my = mine()
    my["add"] = [r for r in my["add"] if r.get("bad") != bad] + [{"bad": bad, "good": good, "level": level}]
    my["level"].pop(bad, None)
    save(my)
    print(f"足しました: {bad} → {good}・{level}{tip}")


def cmd_level(args):
    if len(args) != 2 or args[1] not in LEVELS:
        raise RuleError("level のあとに、言葉と stop・note・off のどれかを書いてください")
    if args[0] not in [r["bad"] for r, _ in load(include_off=True)]:
        raise RuleError(f"{args[0]} は一覧にありません。list で名前を見てください")
    my = mine()
    my["level"][args[0]] = args[1]
    save(my)
    print(f"変えました: {args[0]} は {args[1]}")


def cmd_taste(args):
    if args not in (["on"], ["off"]):
        raise RuleError("taste のあとに on か off を書いてください")
    my = mine()
    my["taste"] = args == ["on"]
    save(my)
    print("好みの一覧を" + ("使います" if my["taste"] else "使いません"))


def cmd_files(paths):
    rules, stop, note = load(), 0, 0
    for p in paths:
        try:
            text = Path(p).read_text(encoding="utf-8-sig")
        except UnicodeDecodeError:
            text = Path(p).read_text(encoding="cp932")   # 古い Windows のメモ帳
        for h in find(text, rules):
            stop, note = stop + (h["level"] == "stop"), note + (h["level"] == "note")
            mark = "直す" if h["level"] == "stop" else "見る"
            print(f"{p}:{h['line']}: [{mark}] {h['word']} → {h['good']}: {h['around']}")
    print(f"直す {stop} 件・見る {note} 件")
    return 1 if stop else 0


def main(argv):
    for s in (sys.stdin, sys.stdout, sys.stderr):   # Windows の既定は UTF-8 ではない
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="replace")
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(__doc__)
        return 0 if argv else 2
    if argv[0] == "hook":
        try:
            out = hook(json.load(sys.stdin))
        except Exception as e:                      # チェックの失敗で会話を止めない。失敗した事は知らせる
            out = {"systemMessage": f"日本語のチェックが動いていません: {type(e).__name__}"}
        if out:
            print(json.dumps(out, ensure_ascii=False))
        return 0
    try:
        if argv[0] == "list":
            for r, _ in load(include_off=True):
                print(f"{r['level']:4}  {r['kind']:6}  {r['bad']} → {r['good']}")
            return 0
        if argv == ["table"]:                       # 入れる時に、my.json も入れた表を作り直す
            TABLE.parent.mkdir(exist_ok=True)
            TABLE.write_text(table(), encoding="utf-8")
            return 0
        if argv[0] in ("add", "level", "taste"):
            {"add": cmd_add, "level": cmd_level, "taste": cmd_taste}[argv[0]](argv[1:])
            return 0
        return cmd_files(argv)
    except (RuleError, OSError, UnicodeDecodeError) as e:
        print(f"できませんでした: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
