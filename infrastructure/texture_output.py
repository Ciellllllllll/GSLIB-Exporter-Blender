"""テクスチャの書き出し要求を、dds_writer / png_writer につなぐ薄い層。

ピクセルの加工（法線マップの DXT5nm 配置、メタリック・スムースネスの合成、
Diffuse の合成と float 画像の sRGB 変換）は domain.texture_packing に、
ファイルへの書き込みは dds_writer / png_writer に任せる。
画像の行は Blender と同じ下から上のままで渡す。
"""

import os

from ..domain.texture_packing import (combine_diffuse, linear_rgb_to_srgb,
                                      pack_metallic_smoothness, pack_normal_dxt5nm)
from .dds_writer import write_dds
from .png_writer import write_png


def write_textures(directory, requests, texture_format):
    """要求の分だけテクスチャを書き、書いたファイルのパスを返す。"""
    paths = []
    for request in requests:
        path = os.path.join(directory, request.file_name)
        pixels = _packed_pixels(request)
        if texture_format == "DDS":
            write_dds(path, pixels, hdr=request.is_float)
        else:
            write_png(path, pixels)
        paths.append(path)
    return paths


def _packed_pixels(request):
    """書き出し前にピクセルを加工する。"""
    if request.kind == "normal":
        return pack_normal_dxt5nm(request.pixels)
    if request.kind == "specular":
        return pack_metallic_smoothness(request.metallic, request.roughness)
    if request.kind == "diffuse":
        return _diffuse_pixels(request)
    return _emissive_pixels(request)


def _diffuse_pixels(request):
    """Diffuse テクスチャを合成し、float 画像なら RGB を sRGB に変換する。"""
    combined = combine_diffuse(request.pixels, request.alpha)
    if request.is_float:
        return linear_rgb_to_srgb(combined)
    return combined


def _emissive_pixels(request):
    """float 画像の Emissive は RGB を sRGB に変換して書く。"""
    if request.is_float:
        return linear_rgb_to_srgb(request.pixels)
    return request.pixels
