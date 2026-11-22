"""表示中のメッシュオブジェクトから、評価済みメッシュの頂点データを集める。

対象は表示されているメッシュオブジェクト（モディファイア適用後の評価結果）。
三角形化は loop_triangles、頂点はループ単位で作り、同じ値の組（位置・法線・
接線・従法線・UV）は統合する。シーン・メッシュ・画像は書き換えない
（読み取りに使う一時メッシュは必ず破棄する）。5 角形以上の面があるメッシュは、
接線を計算するために bmesh で三角形化した一時コピーを読む。
"""

import bmesh
import bpy
import numpy as np

from ..domain import coordinates
from . import material_reader


class SceneData:
    """書き出し手順に渡す、シーンから集めたデータ。"""

    def __init__(self, vertices, triangles, materials, images, num_tex_coords, warnings):
        self.vertices = vertices
        self.triangles = triangles
        self.materials = materials
        self.images = images
        self.num_tex_coords = num_tex_coords
        self.warnings = warnings


def read(texture_format):
    """表示中の全メッシュを GSLIB 座標で集める。texture_format は 'DDS' か 'PNG'。"""
    objects = [mesh_object for mesh_object in bpy.context.view_layer.objects
               if mesh_object.type == "MESH" and mesh_object.visible_get()]
    depsgraph = bpy.context.evaluated_depsgraph_get()

    records = []
    materials = {None: material_reader.default_source()}
    images = {}
    warnings = []
    for mesh_object in objects:
        record = _read_object(mesh_object, depsgraph, materials, images, warnings)
        if record is not None:
            records.append(record)

    # 属性は全メッシュで揃える。2 つ目の UV マップを持つメッシュが 1 つでも
    # あれば UV1 を出し、無いメッシュは UV0 で補う。
    num_tex_coords = 2 if any(record["has_uv1"] for record in records) else 1

    vertices = []
    triangles = []
    for record in records:
        _assemble(record, texture_format == "PNG", vertices, triangles)

    return SceneData(vertices, triangles, materials, images, num_tex_coords, warnings)


def _read_object(mesh_object, depsgraph, materials, images, warnings):
    """オブジェクト 1 つの評価済みメッシュを読み、組み立て用の元データを返す。"""
    evaluated = mesh_object.evaluated_get(depsgraph)
    evaluated_mesh = evaluated.to_mesh()
    triangulated_mesh = None
    try:
        if _needs_triangulation(evaluated_mesh):
            triangulated_mesh = _triangulated_copy(evaluated_mesh)
            reading_mesh = triangulated_mesh
        else:
            reading_mesh = evaluated_mesh

        if len(reading_mesh.polygons) == 0:
            return None

        world_matrix = evaluated.matrix_world
        determinant_sign = -1.0 if world_matrix.determinant() < 0.0 else 1.0

        for slot in evaluated.material_slots:
            if slot.material is not None and slot.material.name not in materials:
                materials[slot.material.name] = material_reader.convert(slot.material, images)
        slot_names = [slot.material.name if slot.material else None
                      for slot in evaluated.material_slots]

        vertex_count = len(reading_mesh.vertices)
        loop_count = len(reading_mesh.loops)
        reading_mesh.calc_loop_triangles()
        triangle_count = len(reading_mesh.loop_triangles)
        if triangle_count == 0:
            return None

        uv_layers = reading_mesh.uv_layers
        record = {
            "matrix": np.array([[world_matrix[row][column] for column in range(4)]
                                for row in range(4)], dtype=np.float64),
            "determinant_sign": determinant_sign,
            "slot_names": slot_names,
            "has_uv1": len(uv_layers) >= 2,
            "positions": _float_matrix(reading_mesh.vertices, "co", vertex_count * 3, 3),
            "loop_vertex": _int_array(reading_mesh.loops, "vertex_index", loop_count),
            "corner_normals": _float_matrix(reading_mesh.corner_normals, "vector", loop_count * 3, 3),
            "triangle_loops": _int_matrix(reading_mesh.loop_triangles, "loops", triangle_count * 3, 3),
            "triangle_materials": _int_array(reading_mesh.loop_triangles, "material_index", triangle_count),
            "uv0": _uv(uv_layers[0], loop_count) if len(uv_layers) >= 1 else None,
            "uv1": _uv(uv_layers[1], loop_count) if len(uv_layers) >= 2 else None,
            "tangent": None,
            "bitangent_signs": None,
        }

        # 接線は MikkTSpace（UV0 があるとき）。計算できないメッシュは法線から作る。
        if len(uv_layers) >= 1:
            try:
                reading_mesh.calc_tangents(uvmap=uv_layers[0].name)
                record["tangent"] = _float_matrix(reading_mesh.loops, "tangent", loop_count * 3, 3)
                record["bitangent_signs"] = _float_array(reading_mesh.loops, "bitangent_sign", loop_count)
            except RuntimeError as error:
                warnings.append(f"{mesh_object.name}: 接線を計算できませんでした ({error})。法線から作ります")
        return record
    finally:
        evaluated.to_mesh_clear()
        if triangulated_mesh is not None:
            bpy.data.meshes.remove(triangulated_mesh)


def _needs_triangulation(source_mesh):
    """5 角形以上の面があるか（接線の計算は 3 角形と 4 角形にしかできない）。"""
    return any(len(polygon.vertices) > 4 for polygon in source_mesh.polygons)


def _triangulated_copy(source_mesh):
    """元のメッシュはそのままに、bmesh で三角形化した一時コピーを作る。"""
    mesh_builder = bmesh.new()
    mesh_builder.from_mesh(source_mesh)
    bmesh.ops.triangulate(mesh_builder, faces=mesh_builder.faces)
    copy_mesh = bpy.data.meshes.new(source_mesh.name)
    mesh_builder.to_mesh(copy_mesh)
    mesh_builder.free()
    return copy_mesh


def _assemble(record, flip_vertical, vertices, triangles):
    """オブジェクト 1 つ分をワールド変換し GSLIB 座標にして、頂点を統合しながら並べる。"""
    matrix = record["matrix"]
    matrix3x3 = matrix[:3, :3]
    translation = matrix[:3, 3]
    normal_matrix = coordinates.normal_matrix(matrix)
    if normal_matrix is None:
        normal_matrix_array = matrix3x3
    else:
        normal_matrix_array = np.array(normal_matrix, dtype=np.float64)

    world_positions = record["positions"] @ matrix3x3.T + translation
    world_normals = _normalize_rows(record["corner_normals"] @ normal_matrix_array.T)
    has_tangents = record["tangent"] is not None
    if has_tangents:
        world_tangents = _normalize_rows(record["tangent"] @ matrix3x3.T)
        handedness_list = (record["bitangent_signs"].astype(np.float64)
                           * record["determinant_sign"]).tolist()

    # UV1 が無いメッシュの UV1 は UV0 で補う。PNG のときの反転は UV0 だけに
    # かけるので、補う値は反転前の UV0 から取る。
    uv1_list = _uv_pairs(record, "uv1")
    if flip_vertical and record["uv0"] is not None:
        record["uv0"][:, 1] = 1.0 - record["uv0"][:, 1]

    # 頂点をループ単位で作り、同じ値の組は統合する
    vertex_keys = {}
    position_list = world_positions.tolist()
    normal_list = world_normals.tolist()
    tangent_list = world_tangents.tolist() if has_tangents else None
    uv0_list = _uv_pairs(record, "uv0")
    loop_vertex_list = record["loop_vertex"].tolist()
    slot_names = record["slot_names"]
    determinant_sign = record["determinant_sign"]

    for triangle_index, triangle in enumerate(record["triangle_loops"].tolist()):
        if determinant_sign < 0.0:
            # 行列式が負（鏡面）のオブジェクトは三角形の巻き順を入れ替える
            triangle = [triangle[0], triangle[2], triangle[1]]
        corners = []
        for loop in triangle:
            point = coordinates.to_gslib(*position_list[loop_vertex_list[loop]])
            normal = coordinates.to_gslib(*normal_list[loop])
            if has_tangents:
                tangent = coordinates.to_gslib(*tangent_list[loop])
                binormal = coordinates.binormal(normal, tangent, handedness_list[loop])
                if _is_degenerate(tangent) or _is_degenerate(binormal):
                    tangent, binormal = coordinates.degenerate_frame(normal)
            else:
                tangent, binormal = coordinates.degenerate_frame(normal)
            key = point + normal + tangent + binormal + tuple(uv0_list[loop]) + tuple(uv1_list[loop])
            corners.append(_vertex_index(vertex_keys, vertices, key))
        triangles.append((corners[0], corners[1], corners[2],
                          _material_key_of(slot_names, record["triangle_materials"][triangle_index])))


def _material_key_of(slot_names, material_index):
    """三角形のマテリアル枠の名前。枠が無い・番号が範囲外のときは既定マテリアル (None)。"""
    if 0 <= material_index < len(slot_names):
        return slot_names[material_index]
    return None


def _vertex_index(vertex_keys, vertices, key):
    """同じ値の頂点タプルの番号を返す（無ければ追加する）。"""
    index = vertex_keys.get(key)
    if index is None:
        index = len(vertices)
        vertices.append(key)
        vertex_keys[key] = index
    return index


def _uv_pairs(record, name):
    """UV 配列を (u, v) の組のリストにする。

    UV1 が無いメッシュは UV0 で補い、UV0 も無いメッシュは 0 で補う。
    """
    if record[name] is not None:
        return record[name].tolist()
    if name == "uv1" and record["uv0"] is not None:
        return record["uv0"].tolist()
    return [(0.0, 0.0)] * len(record["loop_vertex"])


def _is_degenerate(vector):
    """長さがほぼ 0 のベクトルか。"""
    squared = vector[0] * vector[0] + vector[1] * vector[1] + vector[2] * vector[2]
    return squared < coordinates.DEGENERATE_LIMIT


def _normalize_rows(vectors):
    """行ごとに正規化する（長さ 0 の行はそのまま）。"""
    lengths = np.linalg.norm(vectors, axis=1, keepdims=True)
    return vectors / np.maximum(lengths, 1e-20)


def _uv(uv_layer, loop_count):
    """UV マップ 1 つ分を (ループ, 2) の float64 配列にする。"""
    if uv_layer is None:
        return None
    buffer = np.empty(loop_count * 2, dtype=np.float32)
    uv_layer.data.foreach_get("uv", buffer)
    return buffer.reshape(-1, 2).astype(np.float64)


def _float_matrix(collection, attribute, size, columns):
    """bpy の数値コレクションから (行, 列) の float64 配列を作る。"""
    buffer = np.empty(size, dtype=np.float32)
    collection.foreach_get(attribute, buffer)
    return buffer.reshape(-1, columns).astype(np.float64)


def _float_array(collection, attribute, size):
    """bpy の数値コレクションから 1 次元の float64 配列を作る。"""
    buffer = np.empty(size, dtype=np.float32)
    collection.foreach_get(attribute, buffer)
    return buffer.astype(np.float64)


def _int_array(collection, attribute, size):
    """bpy の整数コレクションから 1 次元の int 配列を作る。"""
    buffer = np.empty(size, dtype=np.int32)
    collection.foreach_get(attribute, buffer)
    return buffer


def _int_matrix(collection, attribute, size, columns):
    """bpy の整数コレクションから (行, 列) の int 配列を作る。"""
    return _int_array(collection, attribute, size).reshape(-1, columns)
