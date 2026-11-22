"""GSLIB テキスト形式の書き込み。

数値は常に '.' 区切りで書く（Python の repr はロケールに依存しない）。
nan / inf は GSLIB の %f で意味が変わるので書かない。
"""

import math


def format_float(value):
    """浮動小数点をテキストにする。nan / inf は書けないので例外を出す。"""
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"nan / inf は書けません: {value}")
    return repr(number)


def format_hex(value):
    """32 ビットの値を 8 桁の 16 進にする。"""
    return f"{value:08X}"


class TextFile:
    """GSLIB テキスト形式の書き込み。コメント行と、1 行ごとの数値の並び。"""

    def __init__(self, stream):
        self._stream = stream

    def comment(self, text):
        self._stream.write(f"# {text}\n")

    def blank(self):
        self._stream.write("\n")

    def word(self, text):
        """1 語を 1 行で書く（テクスチャ名など）。"""
        self._stream.write(text + "\n")

    def words(self, tokens):
        """複数の語を空白区切りで 1 行に書く。"""
        self._stream.write(" ".join(tokens) + "\n")
