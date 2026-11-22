"""メッシュ 1 つ分を GSLIB 形式のテキスト(.msh)とバイナリ(.mshb)に書き出す。

並びの規則は 1 か所（_header と、書き出し手順の並び）で守り、テキストと
バイナリで書き出し関数を並べる。両者が同じ内容になることは読み戻しテストで
確かめる。書く前に domain の検証を通す。
"""

import os

from ..domain import mesh
from ..domain.material import TEXTURE_SLOT_ORDER
from .binary_writer import BinaryFile
from .text_writer import TextFile, format_float, format_hex


def _header(static_mesh):
    """ファイル先頭の 13 個の値。テキスト・バイナリ共通の並び。"""
    return (
        0,                          # MeshInfo（16 進）
        7,                          # numFormat（読み飛ばされる値。7 を書く）
        1,                          # bPoints
        3,                          # numNormals（法線＋接線＋従法線）
        0,                          # bDiffuseColors（頂点カラーは出さない）
        0,                          # bSpecularColors
        static_mesh.num_tex_coords,  # numTexCoords
        0,                          # numWeights（静的メッシュにウェイトは無い）
        0,                          # bBoneIndices
        len(static_mesh.materials),  # numMaterials
        len(static_mesh.face_groups),  # numFaceGroups
        static_mesh.num_indices,    # numIndices
        static_mesh.num_vertices,   # numVertices
    )


def _texture_names(entry):
    """MaterialInfo のビットが立っているテクスチャ名を書き出し順で返す。"""
    return [entry.textures[slot] for bit, slot in TEXTURE_SLOT_ORDER if entry.textures.get(slot)]


def write_mesh(path, static_mesh, binary):
    """拡張子に合わせてテキストかバイナリで書く。"""
    if binary:
        write_binary(path, static_mesh)
    else:
        write_text(path, static_mesh)


def write_text(path, static_mesh):
    """テキスト形式(.msh)で書く。"""
    mesh.validate(static_mesh)
    _prepare_directory(path)
    with open(path, "w", encoding="ascii", newline="\n") as stream:
        text_file = TextFile(stream)
        header = _header(static_mesh)

        text_file.comment("MeshInfo")
        text_file.word(format_hex(header[0]))
        text_file.blank()

        text_file.comment("VertexFormat")
        text_file.words([str(value) for value in header[1:9]])
        text_file.blank()

        text_file.comment("NumMaterials NumFaceGroups")
        text_file.words([str(value) for value in header[9:11]])
        text_file.blank()

        text_file.comment("NumIndices NumVertices")
        text_file.words([str(value) for value in header[11:13]])
        text_file.blank()

        text_file.comment("Materials")
        for material_no, entry in enumerate(static_mesh.materials):
            text_file.comment(f"Material {material_no}")
            _write_material_text(text_file, entry)
        text_file.blank()

        text_file.comment("FaceGroups")
        for group in static_mesh.face_groups:
            text_file.words([format_hex(group.face_info), str(group.material_no),
                             str(group.start_indices), str(group.num_indices)])
        text_file.blank()

        text_file.comment("Indices")
        for start in range(0, static_mesh.num_indices, 3):
            text_file.words([str(value) for value in static_mesh.indices[start:start + 3]])
        text_file.blank()

        _write_attributes_text(text_file, static_mesh)


def _write_material_text(text_file, entry):
    """マテリアル 1 つをテキストで書く。"""
    text_file.word(format_hex(entry.material_info()))
    text_file.words([format_float(value) for value in entry.diffuse])
    text_file.words([format_float(value) for value in entry.ambient])
    text_file.words([format_float(value) for value in entry.specular])
    text_file.words([format_float(value) for value in entry.emissive])
    text_file.word(format_float(entry.power))
    for name in _texture_names(entry):
        text_file.word(name)


def _attribute_sequence(static_mesh):
    """書き出す頂点属性の並び（テキスト・バイナリ共通）。"""
    attributes = ["point", "normal"]
    for i in range(static_mesh.num_tex_coords):
        attributes.append("uv0" if i == 0 else "uv1")
    attributes.extend(("tangent", "binormal"))
    return attributes


def _write_attributes_text(text_file, static_mesh):
    """頂点ごとの属性をテキストで書く。"""
    for attribute in _attribute_sequence(static_mesh):
        text_file.comment(_attribute_comment_of(attribute))
        _write_vertex_column_text(text_file, static_mesh, attribute)
        text_file.blank()


def _attribute_comment_of(attribute):
    """頂点属性のコメント行の見出し。"""
    if attribute == "point":
        return "VertexPoint"
    if attribute == "normal":
        return "VertexNormal"
    if attribute.startswith("uv"):
        return f"VertexTextureCoord{attribute[2]}"
    if attribute == "tangent":
        return "VertexTangent"
    return "VertexBinormal"


def _write_vertex_column_text(text_file, static_mesh, attribute):
    """頂点属性 1 つ分を、1 頂点 1 行で書く。"""
    start, end = mesh.VERTEX_LAYOUT[attribute]
    for vertex in static_mesh.vertices:
        text_file.words([format_float(value) for value in vertex[start:end]])


def write_binary(path, static_mesh):
    """バイナリ形式(.mshb)で書く。"""
    mesh.validate(static_mesh)
    _prepare_directory(path)
    with open(path, "wb") as stream:
        binary_file = BinaryFile(stream)
        header = _header(static_mesh)

        binary_file.uint(header[0])  # MeshInfo
        for value in header[1:13]:
            binary_file.uint(value)

        for entry in static_mesh.materials:
            _write_material_binary(binary_file, entry)

        for group in static_mesh.face_groups:
            binary_file.uint(group.face_info)
            binary_file.uint(group.material_no)
            binary_file.uint(group.start_indices)
            binary_file.uint(group.num_indices)

        for index in static_mesh.indices:
            binary_file.uint(index)

        _write_attributes_binary(binary_file, static_mesh)


def _write_material_binary(binary_file, entry):
    """マテリアル 1 つをバイナリで書く。"""
    binary_file.uint(entry.material_info())
    for value in entry.diffuse:
        binary_file.float(value)
    for value in entry.ambient:
        binary_file.float(value)
    for value in entry.specular:
        binary_file.float(value)
    for value in entry.emissive:
        binary_file.float(value)
    binary_file.float(entry.power)
    for name in _texture_names(entry):
        binary_file.name128(name)


def _write_attributes_binary(binary_file, static_mesh):
    """頂点ごとの属性をバイナリで書く。"""
    for attribute in _attribute_sequence(static_mesh):
        _write_vertex_column_binary(binary_file, static_mesh, attribute)


def _write_vertex_column_binary(binary_file, static_mesh, attribute):
    """頂点属性 1 つ分をバイナリで書く。"""
    start, end = mesh.VERTEX_LAYOUT[attribute]
    for vertex in static_mesh.vertices:
        for value in vertex[start:end]:
            binary_file.float(value)


def _prepare_directory(path):
    """出力先のフォルダが無ければ作る。"""
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)
