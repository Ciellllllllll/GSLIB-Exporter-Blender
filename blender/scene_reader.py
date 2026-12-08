"""表示中のメッシュオブジェクトから、評価済みメッシュの頂点データを集める。

対象は表示されているメッシュオブジェクト（モディファイア適用後の評価結果）。
三角形化は loop_triangles、頂点はループ単位で作り、同じ値の組（位置・法線・
接線・従法線・UV、スキンメッシュはさらにウェイトとボーン番号）は統合する。
シーン・メッシュ・画像は書き換えない（読み取りに使う一時メッシュは必ず破棄する）。
5 角形以上の面があるメッシュは、接線を計算するために bmesh で三角形化した
一時コピーを読む。
"""

import bmesh
import bpy
import math
import numpy as np
from mathutils import Vector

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


def read(texture_format, objects=None, skin_key_of=None, to_gslib=coordinates.to_gslib):
    """表示中の全メッシュを GSLIB 座標で集める。texture_format は 'DDS' か 'PNG'。

    objects で対象のメッシュを絞れる（無ければ表示中のメッシュ全部）。
    skin_key_of は (評価済みオブジェクト, 頂点数) を受け取り頂点ごとの
    （ウェイト, ボーン番号）のキー成分を返す関数で、スキンメッシュの書き出し
    で頂点の統合キーにウェイトとボーン番号を含めるときに渡す。
    to_gslib は座標の変換（スキンメッシュは coordinates.to_gslib_character）。
    """
    if objects is None:
        objects = [mesh_object for mesh_object in bpy.context.view_layer.objects
                   if mesh_object.type == "MESH" and mesh_object.visible_get()]
    depsgraph = bpy.context.evaluated_depsgraph_get()

    records = []
    materials = {None: material_reader.default_source()}
    images = {}
    warnings = []
    for mesh_object in objects:
        record = _read_object(mesh_object, depsgraph, materials, images, warnings, skin_key_of)
        if record is not None:
            records.append(record)

    # 属性は全メッシュで揃える。2 つ目の UV マップを持つメッシュが 1 つでも
    # あれば UV1 を出し、無いメッシュは UV0 で補う。UV マップが無ければ 0 組。
    if any(record["has_uv1"] for record in records):
        num_tex_coords = 2
    elif any(record["has_uv0"] for record in records):
        num_tex_coords = 1
    else:
        num_tex_coords = 0

    vertices = []
    triangles = []
    for record in records:
        _assemble(record, texture_format == "PNG", vertices, triangles, to_gslib=to_gslib)

    return SceneData(vertices, triangles, materials, images, num_tex_coords, warnings)


class ShapeSource:
    """インダイレクトの形状 1 つ分と、それを置くインスタンスのワールド行列。"""

    def __init__(self, vertices, triangles, world_matrices):
        self.vertices = vertices
        self.triangles = triangles
        self.world_matrices = world_matrices


class IndirectSceneData:
    """書き出し手順に渡す、インダイレクト用に集めたデータ。"""

    def __init__(self, shapes, materials, images, num_tex_coords, warnings):
        self.shapes = shapes
        self.materials = materials
        self.images = images
        self.num_tex_coords = num_tex_coords
        self.warnings = warnings


def read_indirect(texture_format):
    """表示中のメッシュを、インダイレクト用にローカル座標で集める。

    同じメッシュデータ・同じマテリアルの並び・行列式の符号を持つモディファイア
    無しのオブジェクトを 1 つの形状にまとめ、モディファイアがあるオブジェクトは
    単独の形状にする。行列式が負のオブジェクトは、巻き順を入れ替えた別の形状に
    なる。texture_format は 'DDS' か 'PNG'。
    """
    objects = [mesh_object for mesh_object in bpy.context.view_layer.objects
               if mesh_object.type == "MESH" and mesh_object.visible_get()]
    depsgraph = bpy.context.evaluated_depsgraph_get()

    # 形状ごとにオブジェクトをまとめる（モディファイアがあるオブジェクトは単独）
    groups = {}
    order = []
    for mesh_object in objects:
        evaluated = mesh_object.evaluated_get(depsgraph)
        slot_names = [slot.material.name if slot.material else None
                      for slot in evaluated.material_slots]
        determinant_sign = -1.0 if evaluated.matrix_world.determinant() < 0.0 else 1.0
        if len(mesh_object.modifiers) > 0:
            key = mesh_object
        else:
            key = (mesh_object.data, tuple(slot_names), determinant_sign)
        world_matrix = tuple(tuple(evaluated.matrix_world[row][column] for column in range(4))
                             for row in range(4))
        if key not in groups:
            groups[key] = {"members": [], "world_matrices": []}
            order.append(key)
        groups[key]["members"].append(mesh_object)
        groups[key]["world_matrices"].append(world_matrix)

    materials = {None: material_reader.default_source()}
    images = {}
    warnings = []
    shapes = []
    has_uv0 = False
    has_uv1 = False
    for key in order:
        group = groups[key]
        record = _read_object(group["members"][0], depsgraph, materials, images, warnings)
        if record is None:
            # 面の無いメッシュ。その形状と、それを置くオブジェクトは書かない
            continue
        has_uv0 = has_uv0 or record["has_uv0"]
        has_uv1 = has_uv1 or record["has_uv1"]
        vertices = []
        triangles = []
        _assemble(record, texture_format == "PNG", vertices, triangles, to_world=False,
                  winding_flip=record["determinant_sign"] < 0.0)
        shapes.append(ShapeSource(vertices, triangles, group["world_matrices"]))

    num_tex_coords = 2 if has_uv1 else 1 if has_uv0 else 0
    return IndirectSceneData(shapes, materials, images, num_tex_coords, warnings)


class LightSource:
    """補助ライトに換算する前の、ライトの値（数値だけ）。"""

    def __init__(self, name, kind, color_linear, brightness, position,
                 use_custom_distance, cutoff_distance,
                 direction=None, spot_size=None, spot_blend=None, use_temperature=False):
        self.name = name
        self.kind = kind
        self.color_linear = color_linear
        self.brightness = brightness
        self.position = position
        self.use_custom_distance = use_custom_distance
        self.cutoff_distance = cutoff_distance
        self.direction = direction
        self.spot_size = spot_size
        self.spot_blend = spot_blend
        self.use_temperature = use_temperature


def read_lights():
    """表示中のライトを補助ライト用に集める。

    対象はポイントライトとスポットライト。戻り値は (ライトのリスト, シーンの
    ライトのしきい値, 警告)。
    """
    light_threshold = bpy.context.scene.eevee.light_threshold

    lights = []
    warnings = []
    skipped = 0
    for light_object in (entry for entry in bpy.context.view_layer.objects
                         if entry.type == "LIGHT" and entry.visible_get()):
        light = light_object.data
        if light.type not in ("POINT", "SPOT"):
            skipped += 1
            continue

        direction = None
        spot_size = None
        spot_blend = None
        if light.type == "SPOT":
            direction = _gslib_direction(light_object.matrix_world)
            spot_size = light.spot_size
            spot_blend = light.spot_blend
        lights.append(LightSource(
            name=light_object.name,
            kind=light.type,
            color_linear=(light.color[0], light.color[1], light.color[2]),
            brightness=light.energy * 2.0 ** light.exposure,
            position=coordinates.to_gslib(*light_object.matrix_world.translation),
            use_custom_distance=light.use_custom_distance,
            cutoff_distance=light.cutoff_distance,
            direction=direction,
            spot_size=spot_size,
            spot_blend=spot_blend,
            use_temperature=light.use_temperature))

    if skipped:
        warnings.append(f"ポイントライトとスポットライト以外のライト {skipped} 個は書き出しません")
    return lights, light_threshold, warnings


def _gslib_direction(world_matrix):
    """ライトのローカル -Z をワールドで変換して GSLIB 座標にし、正規化する。"""
    direction = world_matrix.to_3x3() @ Vector((0.0, 0.0, -1.0))
    converted = coordinates.to_gslib(direction.x, direction.y, direction.z)
    length = math.sqrt(sum(component ** 2 for component in converted))
    if length < 1e-20:
        return converted
    return tuple(component / length for component in converted)


def _read_object(mesh_object, depsgraph, materials, images, warnings, skin_key_of=None):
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
            "has_uv0": len(uv_layers) >= 1,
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
        if skin_key_of is not None:
            record["skin_keys"] = skin_key_of(evaluated, vertex_count)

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


def _assemble(record, flip_vertical, vertices, triangles, to_world=True, winding_flip=None,
              to_gslib=coordinates.to_gslib):
    """オブジェクト 1 つ分を GSLIB 座標にして、頂点を統合しながら並べる。

    to_world が真ならワールド変換してから GSLIB 座標にする（静的メッシュ）。
    偽ならオブジェクトのローカル座標のまま軸だけ入れ替える（インダイレクトの
    形状。軸の入れ替え G は行列式 +1 の回転なので、従法線の符号や巻き順は
    ワールドの行列式で変わらない）。
    winding_flip は三角形の巻き順を (0, 2, 1) に入れ替えるか。省略したときは
    ワールド行列の行列式が負のオブジェクトで入れ替える。
    """
    matrix = record["matrix"]
    if to_world:
        matrix3x3 = matrix[:3, :3]
        translation = matrix[:3, 3]
        normal_matrix = coordinates.normal_matrix(matrix)
        if normal_matrix is None:
            normal_matrix_array = matrix3x3
        else:
            normal_matrix_array = np.array(normal_matrix, dtype=np.float64)

        transformed_positions = record["positions"] @ matrix3x3.T + translation
        transformed_normals = _normalize_rows(record["corner_normals"] @ normal_matrix_array.T)
        transformed_tangents = None
        handedness_list = None
        if record["tangent"] is not None:
            transformed_tangents = _normalize_rows(record["tangent"] @ matrix3x3.T)
            handedness_list = (record["bitangent_signs"].astype(np.float64)
                               * record["determinant_sign"]).tolist()
        if winding_flip is None:
            winding_flip = record["determinant_sign"] < 0.0
    else:
        transformed_positions = record["positions"]
        transformed_normals = _normalize_rows(record["corner_normals"])
        transformed_tangents = None
        handedness_list = None
        if record["tangent"] is not None:
            transformed_tangents = _normalize_rows(record["tangent"])
            handedness_list = record["bitangent_signs"].astype(np.float64).tolist()

    has_tangents = record["tangent"] is not None

    # UV1 が無いメッシュの UV1 は UV0 で補う。PNG のときの反転は UV0 だけに
    # かけるので、補う値は反転前の UV0 から取る。
    uv1_list = _uv_pairs(record, "uv1")
    if flip_vertical and record["uv0"] is not None:
        record["uv0"][:, 1] = 1.0 - record["uv0"][:, 1]

    skin_keys = record.get("skin_keys")

    # 頂点をループ単位で作り、同じ値の組は統合する
    vertex_keys = {}
    position_list = transformed_positions.tolist()
    normal_list = transformed_normals.tolist()
    tangent_list = transformed_tangents.tolist() if has_tangents else None
    uv0_list = _uv_pairs(record, "uv0")
    loop_vertex_list = record["loop_vertex"].tolist()
    slot_names = record["slot_names"]

    for triangle_index, triangle in enumerate(record["triangle_loops"].tolist()):
        if winding_flip:
            # 行列式が負（鏡面）の変換は三角形の巻き順を入れ替える
            triangle = [triangle[0], triangle[2], triangle[1]]
        corners = []
        for loop in triangle:
            point = to_gslib(*position_list[loop_vertex_list[loop]])
            normal = to_gslib(*normal_list[loop])
            if has_tangents:
                tangent = to_gslib(*tangent_list[loop])
                binormal = coordinates.binormal(normal, tangent, handedness_list[loop])
                if _is_degenerate(tangent) or _is_degenerate(binormal):
                    tangent, binormal = coordinates.degenerate_frame(normal)
            else:
                tangent, binormal = coordinates.degenerate_frame(normal)
            key = point + normal + tangent + binormal + tuple(uv0_list[loop]) + tuple(uv1_list[loop])
            if skin_keys is not None:
                key = key + tuple(skin_keys[loop_vertex_list[loop]])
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
