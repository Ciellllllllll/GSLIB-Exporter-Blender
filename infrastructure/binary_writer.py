"""GSLIB バイナリ形式の書き込み。

リトルエンディアン。整数・float とも 4 バイト。テクスチャ名は 128 バイト
固定長、ボーン名は 64 バイト固定長で、ともに終端の 0 も長さに含める
（テクスチャ名は 127 バイトまで、ボーン名は 63 バイトまで）。
"""

import math
import struct

_NAME_BYTES = 128
_BONE_NAME_BYTES = 64


class BinaryFile:
    """GSLIB バイナリ形式の書き込み。"""

    def __init__(self, stream):
        self._stream = stream

    def uint(self, value):
        """符号なし 32 ビット整数。"""
        self._stream.write(struct.pack("<I", value))

    def int(self, value):
        """符号あり 32 ビット整数（ParentBoneID の -1 用）。"""
        self._stream.write(struct.pack("<i", value))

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

    def name64(self, text):
        """ボーン名を 64 バイト固定長（0 で埋める）で書く。"""
        data = text.encode("ascii")
        if len(data) > _BONE_NAME_BYTES - 1:
            raise ValueError(f"ボーン名 {text!r} が 63 バイトを超えます")
        self._stream.write(data + b"\0" * (_BONE_NAME_BYTES - len(data)))
