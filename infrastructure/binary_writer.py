"""GSLIB バイナリ形式の書き込み。

リトルエンディアン。整数・float とも 4 バイト。テクスチャ名は 128 バイト
固定長で、終端の 0 も長さに含める（名前は 127 バイトまで）。
"""

import math
import struct

_NAME_BYTES = 128


class BinaryFile:
    """GSLIB バイナリ形式の書き込み。"""

    def __init__(self, stream):
        self._stream = stream

    def uint(self, value):
        """符号なし 32 ビット整数。"""
        self._stream.write(struct.pack("<I", value))

    def float(self, value):
        """32 ビット浮動小数点。nan / inf は書けないので例外を出す。"""
        number = float(value)
        if not math.isfinite(number):
            raise ValueError(f"nan / inf は書けません: {value}")
        self._stream.write(struct.pack("<f", number))

    def name128(self, text):
        """テクスチャ名を 128 バイト固定長（0 で埋める）で書く。"""
        data = text.encode("ascii")
        if len(data) > _NAME_BYTES - 1:
            raise ValueError(f"テクスチャ名 {text!r} が 127 バイトを超えます")
        self._stream.write(data + b"\0" * (_NAME_BYTES - len(data)))
