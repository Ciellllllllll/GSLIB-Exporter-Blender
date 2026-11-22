"""静的メッシュとスキンメッシュのデータと、GSLIB で読めることを確かめる検証。

静的メッシュはウェイトを持たない（numWeights=0、bBoneIndices=0）。スキン
メッシュはウェイト 3 本とボーン番号を持ち（4 本目は GSLIB が 1-合計 で求める）、
skinned=True で頂点が 23 個の数値になる。法線・接線・従法線と UV0 は常に出す。
頂点はタプルで持ち、並びは VERTEX_LAYOUT で定義する。
"""

from . import material as material_lib


class ValidationError(Exception):
    """GSLIB で読めない形のメッシュを書こうとした。"""


# 頂点タプルの並び。scene_reader がこの順でタプルを組み立て、
# format_writer がこの表で位置を確定させる（変更するときは両方を見る）
VERTEX_LAYOUT = {
    "point": (0, 3),
    "normal": (3, 6),
    "tangent": (6, 9),
    "binormal": (9, 12),
    "uv0": (12, 14),
    "uv1": (14, 16),
    "weights": (16, 19),
    "bone_indices": (19, 23),
}
VERTEX_SIZE = 16
SKINNED_VERTEX_SIZE = 23


class FaceGroup:
    """同じマテリアルの三角形の連続した範囲。"""

    def __init__(self, material_no, start_indices, num_indices):
        self.face_info = 0
        self.material_no = material_no
        self.start_indices = start_indices
        self.num_indices = num_indices


class StaticMesh:
    """GSLIB 静的メッシュ 1 つ分。"""

    def __init__(self, materials, face_groups, indices, vertices, num_tex_coords, num_normals=3, skinned=False):
        self.materials = materials
        self.face_groups = face_groups
        self.indices = indices
        self.vertices = vertices
        self.num_tex_coords = num_tex_coords
        self.num_normals = num_normals
        self.skinned = skinned

    @property
    def num_vertices(self):
        return len(self.vertices)

    @property
    def num_indices(self):
        return len(self.indices)

    @property
    def vertex_size(self):
        return SKINNED_VERTEX_SIZE if self.skinned else VERTEX_SIZE


def validate(mesh):
    """GSLIB で読める形になっているか確かめる。問題があれば例外を出す。"""
    problems = []

    if mesh.num_vertices == 0:
        problems.append("頂点が 1 つもありません")
    if mesh.num_normals not in (0, 3):
        problems.append("法線の数は 0 か 3 でなければなりません")
    if not 0 <= mesh.num_tex_coords <= 2:
        problems.append("テクスチャ座標は 0〜2 組でなければなりません")
    if mesh.num_indices % 3 != 0:
        problems.append("インデックス数が 3 の倍数ではありません")
    for index in mesh.indices:
        if not 0 <= index < mesh.num_vertices:
            problems.append(f"インデックス {index} が頂点数 {mesh.num_vertices} の範囲外です")
            break

    for vertex in mesh.vertices:
        if len(vertex) != mesh.vertex_size:
            problems.append("頂点の属性の数が正しくありません")
            break

    for group in mesh.face_groups:
        if group.num_indices <= 0:
            problems.append("インデックス 0 個の面グループがあります")
        if group.start_indices < 0:
            problems.append("面グループの開始位置が負です")
        if group.start_indices + group.num_indices > mesh.num_indices:
            problems.append("面グループのインデックス範囲がファイルの外に出ています")
        if not 0 <= group.material_no < len(mesh.materials):
            problems.append("面グループのマテリアル番号が範囲外です")

    if mesh.face_groups and not mesh.materials:
        problems.append("面グループがあるのにマテリアルがありません")

    for entry in mesh.materials:
        material_lib.validate_material(entry, problems)

    if problems:
        raise ValidationError("、".join(problems))
