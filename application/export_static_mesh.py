"""表示中のメッシュを GSLIB メッシュ（静的・スキン両方）として書き出す手順。

シーンの読み取り（blender 層）が済んだ SceneData を受け取り、
マテリアルの統合 → 面グループの並べ替え → 検証 → メッシュとテクスチャの
書き出しを行う。domain だけに依存し、ファイルへの書き込みと画像の読み込みは
blender 層が用意する入口（writers）を通して受け取る。

マテリアルとテクスチャの計画づくり（build_material_plan）、面グループの組み立て
（build_geometry）、テクスチャのピクセルの読み取り（collect_pixels）、古いファイルの
検出（check_stale_files）は、オクツリー・インダイレクト・スキンメッシュの
書き出しでも使う共通の手順なので公開している。
"""

import os
from dataclasses import dataclass

from ..domain import mesh
from ..domain import material
from ..domain import naming
from ..domain.face_group_optimizer import (CATEGORY_CUTOFF, CATEGORY_OPAQUE,
                                           CATEGORY_TRANSPARENT, merge_and_sort)
from .ports import ExportOutcome, TexturePlanEntry, TextureRequest


class ExportError(Exception):
    """書き出しを続けられない問題。"""


@dataclass
class ExportPlan:
    """書き出す内容（メッシュと、それに付くテクスチャの計画）。"""

    static_mesh: mesh.StaticMesh
    texture_requests: list


@dataclass
class MaterialPlan:
    """マテリアルとテクスチャの計画（静的メッシュと描画用オクツリーで共通）。"""

    materials: list
    categories: list
    material_nos: dict
    texture_requests: list


def run(scene_data, filepath, texture_format, binary, writers, skinned=False):
    """SceneData を書き出す。戻り値は ExportOutcome。スキンメッシュは skinned=True。"""
    plan = _build_plan(scene_data, texture_format, skinned)

    extension = "mshb" if binary else "msh"
    mesh_path = os.path.splitext(filepath)[0] + "." + extension
    warnings = list(scene_data.warnings)
    warnings.extend(check_stale_files(mesh_path, plan.texture_requests, texture_format, writers))

    writers.write_mesh(mesh_path, plan.static_mesh, binary)

    requests, pixel_warnings = collect_pixels(plan.texture_requests, writers.read_pixels)
    warnings.extend(pixel_warnings)

    texture_paths = []
    if requests:
        texture_paths = writers.write_textures(os.path.dirname(mesh_path), requests, texture_format)

    return ExportOutcome(mesh_path=mesh_path, texture_paths=texture_paths, warnings=warnings)


def _build_plan(scene_data, texture_format, skinned=False):
    """メッシュとテクスチャの計画を組み立てる。"""
    shared = build_material_plan(scene_data.materials, [scene_data.triangles], texture_format)

    groups, indices = build_geometry(scene_data.triangles, shared.material_nos, shared.categories)

    built_mesh = mesh.StaticMesh(shared.materials, groups, indices,
                                 list(scene_data.vertices), scene_data.num_tex_coords, skinned=skinned)
    mesh.validate(built_mesh)

    return ExportPlan(static_mesh=built_mesh, texture_requests=shared.texture_requests)


def build_material_plan(materials, triangle_lists, texture_format):
    """マテリアルの統合とテクスチャの計画を作る（三角形の並べ替えの前まで）。

    triangle_lists は (頂点番号, 頂点番号, 頂点番号, マテリアルのキー) の並びの
    リストで、マテリアルはこの順で出現順をつける。静的メッシュは 1 つの並び、
    インダイレクトは形状ごとの並びを渡す。
    """
    extension = "dds" if texture_format == "DDS" else "png"

    # マテリアルの元データを三角形への出現順に並べる
    draft_keys = _draft_order(materials, triangle_lists)

    # 書き出すテクスチャの内容（用途と元画像と合成値の組）を出現順に集め、
    # 内容ごとに GSLIB に書ける出力名を割り当てる
    contents = _collect_contents(materials, draft_keys)
    output_names = naming.assign_unique_output_names(
        [_primary_image_of(content) for content in contents], extension)
    name_of_content = dict(zip(contents, output_names))

    built_materials, categories, material_nos = _build_materials(materials, draft_keys, name_of_content)
    texture_requests = _texture_plan(contents, output_names)
    return MaterialPlan(built_materials, categories, material_nos, texture_requests)


def _draft_order(materials, triangle_lists):
    """三角形に使われているマテリアルを、最初に現れた順に返す。"""
    keys = []
    seen = set()
    for triangle_list in triangle_lists:
        for triangle in triangle_list:
            material_key = triangle[3]
            if material_key not in seen:
                seen.add(material_key)
                keys.append(material_key)
            if material_key not in materials:
                raise ExportError(f"マテリアル {material_key} の元データがありません")
    if not keys:
        raise ExportError("三角形が 1 つもありません")
    return keys


def _collect_contents(materials, draft_keys):
    """書き出すテクスチャの内容を、用途と元画像と合成値の組で重複なく集める。"""
    contents = []
    seen = set()
    for draft_key in draft_keys:
        for content in _content_keys_of(materials[draft_key]):
            if content not in seen:
                seen.add(content)
                contents.append(content)
    return contents


def _diffuse_content(draft):
    """Diffuse テクスチャの内容（Base Color 画像とアルファ画像の組）。"""
    return ("diffuse", draft.base_color_image, draft.alpha_image)


def _normal_content(draft):
    """法線テクスチャの内容。"""
    return ("normal", draft.normal_image)


def _specular_content(draft):
    """Specular テクスチャの内容（メタリックとラフネスの画像と値の組）。"""
    return ("specular", draft.metallic_image, draft.metallic,
            draft.roughness_image, draft.roughness)


def _emissive_content(draft):
    """Emissive テクスチャの内容。"""
    return ("emissive", draft.emission_image)


def _content_keys_of(draft):
    """ドラフトが書き出すテクスチャの内容のキーを出現順に返す。"""
    contents = []
    if draft.base_color_image or draft.alpha_image:
        contents.append(_diffuse_content(draft))
    if draft.normal_image:
        contents.append(_normal_content(draft))
    if draft.metallic_image or draft.roughness_image:
        contents.append(_specular_content(draft))
    if draft.emission_image:
        contents.append(_emissive_content(draft))
    return contents


def _primary_image_of(content):
    """出力ファイル名のもとになる主画像の名前。"""
    kind = content[0]
    if kind == "specular":
        return content[1] or content[3]
    if kind == "diffuse":
        return content[1] or content[2]
    return content[1]


def _build_materials(materials, draft_keys, name_of_content):
    """元データから GSLIB マテリアルを組み立て、内容が同じものを統合する。"""
    built_materials = []
    categories = []
    material_nos = {}
    index_of_content = {}
    for draft_key in draft_keys:
        draft = materials[draft_key]
        entry = _build_material(draft, name_of_content)
        category = _category_of(draft)
        content_key = (entry.key(), category)
        if content_key not in index_of_content:
            index_of_content[content_key] = len(built_materials)
            built_materials.append(entry)
            categories.append(category)
        material_nos[draft_key] = index_of_content[content_key]
    return built_materials, categories, material_nos


def _build_material(draft, name_of_content):
    """マテリアル 1 つの元データを GSLIB マテリアルに変換する。"""
    textures = {}
    if draft.base_color_image or draft.alpha_image:
        textures["texture"] = name_of_content[_diffuse_content(draft)]
    if draft.normal_image:
        textures["normal_texture"] = name_of_content[_normal_content(draft)]
    if draft.emission_image:
        textures["emissive_texture"] = name_of_content[_emissive_content(draft)]
    if draft.metallic_image or draft.roughness_image:
        textures["specular_texture"] = name_of_content[_specular_content(draft)]

    if draft.base_color_image:
        diffuse_rgb = (1.0, 1.0, 1.0)
    else:
        diffuse_rgb = tuple(material.linear_to_srgb(value) for value in draft.diffuse_linear)
    diffuse = diffuse_rgb + (draft.alpha,)

    if draft.metallic_image or draft.roughness_image:
        specular = (1.0, 1.0, 1.0, 1.0)
    else:
        specular = (draft.metallic, draft.metallic, draft.metallic, 1.0 - draft.roughness)

    emissive_rgb = tuple(material.linear_to_srgb(value * draft.emission_strength)
                         for value in draft.emission_linear)
    emissive = emissive_rgb + (1.0,)

    cutoff = draft.alpha_threshold if draft.is_cutout else None
    return material.GsMaterial(diffuse, specular, emissive, textures, cutoff)


def _category_of(draft):
    """描画順の区分を返す（0=不透明、1=カットオフ、2=半透明）。"""
    if draft.is_cutout:
        return CATEGORY_CUTOFF
    if draft.is_blended:
        return CATEGORY_TRANSPARENT
    return CATEGORY_OPAQUE


def build_geometry(triangles, material_nos, categories):
    """三角形からインデックスと面グループを作り、描画順に並べ替える。

    同じマテリアルの連続を 1 つの面グループにまとめ、並べ替えの後で離れて現れた
    同じマテリアルも結合する（結合しないと、描画命令が同じマテリアルで分断される）。
    """
    groups = []
    indices = []
    for first, second, third, material_key in triangles:
        material_no = material_nos[material_key]
        start = len(indices)
        indices.extend((first, second, third))
        if groups and groups[-1].material_no == material_no:
            groups[-1].num_indices += 3
        else:
            groups.append(mesh.FaceGroup(material_no, start, 3))
    return merge_and_sort(groups, indices, categories)


def _texture_plan(contents, output_names):
    """テクスチャごとの書き出し計画を作る（同じ内容は 1 回だけ書く）。"""
    texture_requests = []
    for content, file_name in zip(contents, output_names):
        kind = content[0]
        if kind == "specular":
            texture_requests.append(TexturePlanEntry(
                file_name=file_name, kind=kind,
                metallic_image=content[1], metallic=content[2],
                roughness_image=content[3], roughness=content[4]))
        elif kind == "diffuse":
            texture_requests.append(TexturePlanEntry(
                file_name=file_name, kind=kind,
                source_image=content[1], alpha_image=content[2]))
        else:
            texture_requests.append(TexturePlanEntry(
                file_name=file_name, kind=kind, source_image=content[1]))
    return texture_requests


def collect_pixels(texture_requests, read_pixels):
    """計画の元画像名からピクセルを集め、書き出し要求を作る。"""
    requests = []
    warnings = []
    for entry in texture_requests:
        if entry.kind == "specular":
            loaded_entry = _load_specular(entry, read_pixels, warnings)
            if loaded_entry is None:
                continue
            requests.append(TextureRequest(file_name=entry.file_name, kind=entry.kind,
                                           metallic=loaded_entry[0], roughness=loaded_entry[1]))
        elif entry.kind == "diffuse":
            pixels, is_float = _load_optional(entry.source_image, read_pixels, warnings)
            if pixels is None and entry.source_image:
                continue
            alpha = _load_optional(entry.alpha_image, read_pixels, warnings)[0]
            if alpha is None and entry.alpha_image:
                continue
            requests.append(TextureRequest(file_name=entry.file_name, kind=entry.kind,
                                           pixels=pixels, alpha=alpha, is_float=is_float))
        else:
            loaded = read_pixels(entry.source_image)
            if loaded is None:
                warnings.append(f"画像 {entry.source_image} を読み込めません")
                continue
            pixels, is_float = loaded
            requests.append(TextureRequest(file_name=entry.file_name, kind=entry.kind,
                                           pixels=pixels, is_float=is_float))
    return requests, warnings


def _load_specular(entry, read_pixels, warnings):
    """Specular の元画像と値を読む。読めないときは None を返す。"""
    metallic = entry.metallic
    if entry.metallic_image:
        loaded = read_pixels(entry.metallic_image)
        if loaded is None:
            warnings.append(f"画像 {entry.metallic_image} を読み込めません")
            return None
        metallic = loaded[0]
    roughness = entry.roughness
    if entry.roughness_image:
        loaded = read_pixels(entry.roughness_image)
        if loaded is None:
            warnings.append(f"画像 {entry.roughness_image} を読み込めません")
            return None
        roughness = loaded[0]
    return metallic, roughness


def _load_optional(image_name, read_pixels, warnings):
    """画像のピクセルを読む。名前が無ければ (None, False)。読めなければ警告。"""
    if not image_name:
        return None, False
    loaded = read_pixels(image_name)
    if loaded is None:
        warnings.append(f"画像 {image_name} を読み込めません")
        return None, False
    return loaded


def check_stale_files(mesh_path, texture_requests, texture_format, writers):
    """GSLIB が優先して読み込む古いファイルを検出して知らせる（削除はしない）。"""
    warnings = []
    base = os.path.splitext(mesh_path)[0]
    if not mesh_path.endswith(".mshb") and writers.exists(base + ".mshb"):
        warnings.append("同じ名前の古い .mshb があるため、そちらが優先して読み込まれます")
    if texture_format == "PNG":
        directory = os.path.dirname(mesh_path)
        for entry in texture_requests:
            stem = os.path.join(directory, os.path.splitext(entry.file_name)[0])
            for old_extension in (".dds", ".bmp"):
                if writers.exists(stem + old_extension):
                    warnings.append(f"テクスチャ {os.path.basename(stem)}{old_extension} が残っているため、"
                                    f"そちらが優先して読み込まれます")
                    break
    return warnings
