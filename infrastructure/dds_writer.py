"""DDS ファイルの書き込み。

GSLIB の読み込み (DDSFile.h / GSload_dds.cpp) と同じ並びで書く:
マジック 4 バイト、ヘッダ 124 バイト、その後ろからファイル末尾までが
レベル0 の画像データ 1 段だけ。ミップは GSLIB が読み込み後に
自動生成する (GSmesh.c の gsTextureGenerateMipmap) ので、ここでは作らない。
"""

import struct

import numpy as np

from ..domain.texture_packing import as_pixels, quantize_rgba8

MAGIC = 0x20534444

# DDS ヘッダのフラグ (DDSFile.h)
FLAG_CAPS = 0x00000001
FLAG_HEIGHT = 0x00000002
FLAG_WIDTH = 0x00000004
FLAG_PITCH = 0x00000008
FLAG_PIXELFORMAT = 0x00001000

# ピクセルフォーマット
FORMAT_FOURCC = 0x00000004
FORMAT_RGBA = 0x00000041
FORMAT_A16B16G16R16F = 0x00000071

# 補助フラグ
CAPS1_TEXTURE = 0x00001000

_HEADER_SIZE = 124
_PIXEL_FORMAT_SIZE = 32

# (PixelFormat のフラグ, FourCC, ビット数, R/G/B/A のマスク)
_RGBA8 = (FORMAT_RGBA, 0, 32, 0x000000FF, 0x0000FF00, 0x00FF0000, 0xFF000000)
_A16B16G16R16F = (FORMAT_FOURCC, FORMAT_A16B16G16R16F, 0, 0, 0, 0, 0)


def write_dds(path, pixels, *, hdr=False):
    """float32 (高さ, 幅, 4)・下から上の行を、GSLIB が読める DDS で書く。

    hdr=False は非圧縮 RGBA8 (0〜1 にクランプして四捨五入、色空間は変換しない)。
    hdr=True は A16B16G16R16F (float16、値はクランプしない)。
    """
    base = as_pixels(pixels)

    if hdr:
        pixel_format = _A16B16G16R16F
        bytes_per_pixel = 8
        # NaN はテクスチャとして無意味なので 0 にする。inf は float16 で書けるので残す
        values = np.nan_to_num(base, nan=0.0)
        # float32 の inf を float16 にするのは正しい結果 (inf) になるが、numpy が警告を出すので止める
        with np.errstate(over="ignore"):
            data = values.astype("<f2").tobytes()
    else:
        pixel_format = _RGBA8
        bytes_per_pixel = 4
        data = quantize_rgba8(base).tobytes()

    pitch = base.shape[1] * bytes_per_pixel
    header = _build_header(base.shape[1], base.shape[0], pixel_format, pitch)

    with open(path, "wb") as file:
        file.write(struct.pack("<I", MAGIC))
        file.write(header)
        file.write(data)


def _build_header(width, height, pixel_format, pitch):
    """サーフェース記述子 124 バイト (ミップ 1 段) を組み立てる。"""
    flags = FLAG_CAPS | FLAG_HEIGHT | FLAG_WIDTH | FLAG_PITCH | FLAG_PIXELFORMAT

    format_flags, fourcc, bit_count, red, green, blue, alpha = pixel_format

    header = struct.pack("<7I", _HEADER_SIZE, flags, height, width, pitch, 0, 1)
    header += struct.pack("<11I", *([0] * 11))
    header += struct.pack("<8I", _PIXEL_FORMAT_SIZE, format_flags, fourcc, bit_count, red, green, blue, alpha)
    header += struct.pack("<4I", CAPS1_TEXTURE, 0, 0, 0)
    header += struct.pack("<I", 0)

    return header
