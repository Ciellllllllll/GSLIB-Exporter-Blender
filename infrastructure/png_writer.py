"""PNG ファイルの書き込み。

GSLIB は PNG を上の行から読む (GSload_png.c は lodepng、行を反転しない) ので、
下から上の pixels を上下反転して書く。RGBA8、フィルタなし。
依存は zlib など標準ライブラリだけ。
"""

import struct
import zlib

from ..domain.texture_packing import as_pixels, quantize_rgba8

_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def write_png(path, pixels):
    """float32 (高さ, 幅, 4)・下から上の行を、RGBA8 の PNG で書く。"""
    rgba8 = quantize_rgba8(as_pixels(pixels))
    flipped = rgba8[::-1]

    scanlines = bytearray()
    for row in flipped:
        scanlines.append(0)
        scanlines += row.tobytes()

    ihdr = struct.pack(">II5B", flipped.shape[1], flipped.shape[0], 8, 6, 0, 0, 0)
    body = _chunk(b"IHDR", ihdr)
    body += _chunk(b"IDAT", zlib.compress(bytes(scanlines)))
    body += _chunk(b"IEND", b"")

    with open(path, "wb") as file:
        file.write(_SIGNATURE)
        file.write(body)


def _chunk(chunk_type, payload):
    """長さ + 種類 + 中身 + CRC32 のチャンク1つを作る。"""
    crc = zlib.crc32(chunk_type + payload) & 0xFFFFFFFF

    return struct.pack(">I", len(payload)) + chunk_type + payload + struct.pack(">I", crc)
