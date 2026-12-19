"""ja_check.py のテスト（標準ライブラリだけ）。

回し方（リポジトリの一番上で）: python3 -m unittest discover -s tests -v
"""
import importlib.util
import sys
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "skills" / "japanese-unslop" / "scripts" / "ja_check.py"
spec = importlib.util.spec_from_file_location("ja_check", SCRIPT)
ja = importlib.util.module_from_spec(spec)
sys.dont_write_bytecode = True
spec.loader.exec_module(ja)


def all_rules():
    """好みの一覧と off の行も入れた、配っている行の全部。自分で足した行（my.json）は外す。"""
    return [(r, pat) for r, pat in ja.load(include_off=True) if r["kind"] != "mine"]


class Rules(unittest.TestCase):
    def test_ng_examples_are_found(self):
        for r, pat in all_rules():
            for text in r.get("ng") or []:
                with self.subTest(rule=r["bad"], text=text):
                    self.assertTrue(pat.search(ja.strip(text)), "直す例が見つからない")

    def test_ok_examples_are_not_found(self):
        for r, pat in all_rules():
            for text in r.get("ok") or []:
                with self.subTest(rule=r["bad"], text=text):
                    self.assertFalse(pat.search(ja.strip(text)), "そのままでよい例が見つかってしまう")

    def test_every_rule_has_examples(self):
        for r, _ in all_rules():
            with self.subTest(rule=r["bad"]):
                self.assertTrue(r.get("ng"))
                self.assertTrue(r.get("ok"))

    def test_forced_paraphrases_are_on_by_default(self):
        """カタカナ語を無理に和語にした言葉は、好みの一覧を使わなくても「直す」で見つかる。"""
        rules = [x for x in ja.load() if x[0]["kind"] == "common"]
        for text in ["弱点を直した部品を、本番のサーバーに出してよいですか", "有料の道具は要りません",
                     "ターミナルの窓を開き直します", "次の版で直します", "ファイルの写しを作ります"]:
            with self.subTest(text=text):
                self.assertTrue([h for h in ja.find(text, rules) if h["level"] == "stop"])
        for text in ["料理の道具をそろえる", "部屋の窓を開ける", "壊れた部品を交換しました", "相手チームの弱点は守備だ"]:
            with self.subTest(text=text):
                self.assertEqual(ja.find(text, rules), [])

    def test_quotes_code_and_urls_are_skipped(self):
        rules = [x for x in ja.load() if x[0]["kind"] == "common"]
        self.assertEqual(ja.find("「API の鍵」という言い方", rules), [])
        self.assertEqual(ja.find("`API の鍵` を見る", rules), [])
        self.assertTrue(ja.find("API の鍵を入れます", rules))


class Hook(unittest.TestCase):
    def test_shape_rules_do_not_rewrite_replies(self):
        # 太字のラベルは返事では普通に使うので、フックでは知らせない
        out = ja.hook({"last_assistant_message": "- **日時**: 12 月 20 日\n- **場所**: 会議室", "session_id": "t"})
        self.assertEqual(out, {})

    def test_stop_word_blocks_and_asks_to_keep_meaning(self):
        out = ja.hook({"last_assistant_message": "API の鍵を設定に入れます", "session_id": "test-ja-check"})
        self.assertEqual(out.get("decision"), "block")
        self.assertIn("数字・否定・条件", out["reason"])


class Compare(unittest.TestCase):
    def test_same_meaning_has_no_findings(self):
        before = "設定を変更することができます。処理は 3 回まで再試行します。"
        after = "設定を変更できます。処理は 3 回まで再試行します。"
        self.assertEqual(ja.compare(before, after), [])

    def test_added_number_is_reported(self):
        out = ja.compare("この設定が地味に効いてきます。", "この設定で、起動が 2 秒速くなります。")
        self.assertTrue(any("数字が増えた" in x and "2秒" in x for x in out), out)

    def test_dropped_number_and_name(self):
        out = ja.compare("API の応答は 300ms 以内です。", "応答は速いです。")
        self.assertTrue(any("数字が消えた" in x for x in out), out)
        self.assertTrue(any("英数字の名前が消えた" in x and "API" in x for x in out), out)

    def test_negation_change(self):
        out = ja.compare("手戻りがなくなったわけではない。", "手戻りがなくなった。")
        self.assertTrue(any("否定の数" in x for x in out), out)

    def test_strength_change(self):
        out = ja.compare("原因は設定の誤りとみられる。", "原因は設定の誤りだ。")
        self.assertTrue(any("とみられる" in x for x in out), out)
        out = ja.compare("管理者の場合だけ削除できる。", "削除できる。")
        self.assertTrue(any("だけ" in x for x in out), out)

    def test_fullwidth_digits_and_commas_are_the_same(self):
        self.assertEqual(ja.compare("売上は１，２００円です。", "売上は 1200 円です。"), [])

    def test_conjunction_is_not_counted_as_shika(self):
        self.assertEqual(ja.compare("しかし、動きません。", "ただ、動きません。"), [])

    def test_idioms_with_nai_are_not_negation(self):
        self.assertEqual(ja.compare("データが静かに壊れる。", "気づかないうちにデータが壊れる。"), [])
        self.assertEqual(ja.compare("遅れるかもしれない。", "遅れるかもしれません。"), [])

    def test_removed_sentences(self):
        before = "A を直した。B を直した。C は来週にする。D は見送る。"
        out = ja.compare(before, "A を直した。")
        self.assertTrue(any("文の数" in x for x in out), out)


if __name__ == "__main__":
    unittest.main()
