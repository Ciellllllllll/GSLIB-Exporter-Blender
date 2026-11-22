"""表示中のメッシュを描画用・衝突用オクツリーとして書き出す手順。

SceneData を受け取る。描画用は静的メッシュと同じ頂点・マテリアル・テクスチャで、
三角形の順番だけオクツリーの葉の順に並べ替えたメッシュを書く。衝突用は位置だけの
メッシュ（マテリアル 1 つ、葉ごとに面グループ 1 つ）で、テクスチャは書かない。
.oct はテキストのみで、同じフォルダのメッシュのファイル名を書く。
"""

import os

from ..domain import material as material_lib
from ..domain import mesh
from ..domain import naming
from ..domain import octree as octree_lib
from . import export_static_mesh
from .export_static_mesh import ExportError
from .ports import ExportOutcome


def run(scene_data, filepath, texture_format, binary, writers, kind):
    """SceneData をオクツリーとして書き出す。kind は "OCTREE" か "COLLISION"。"""
    extension = "mshb" if binary else "msh"
    mesh_file_name = os.path.basename(os.path.splitext(filepath)[0] + "." + extension)
    problem = naming.check_file_name(mesh_file_name)
    if problem:
        # .oct に書く名前が GSLIB の 1 語にできないときは、何も書かずに失敗する
        raise ExportError(problem)

    if kind == "COLLISION":
        return _run_collision(scene_data, filepath, texture_format, binary, writers)
    return _run_draw(scene_data, filepath, texture_format, binary, writers)


def _run_draw(scene_data, filepath, texture_format, binary, writers):
    """描画用オクツリーを書き出す。"""
    shared = export_static_mesh.build_material_plan(scene_data.materials,
                                                    [scene_data.triangles], texture_format)

    triangles = []
    group_keys = []
    for first, second, third, material_key in scene_data.triangles:
        material_no = shared.material_nos[material_key]
        triangles.append((scene_data.vertices[first][:3],
                          scene_data.vertices[second][:3],
                          scene_data.vertices[third][:3]))
        group_keys.append((shared.categories[material_no], material_no))

    octree = octree_lib.build(triangles, group_keys,
                              octree_lib.MAX_TRIANGLES_DRAW, octree_lib.MAX_DEPTH_DRAW)

    indices = []
    face_groups = []
    for key, first_triangle, num_triangles in octree.face_groups:
        face_groups.append(mesh.FaceGroup(key[1], len(indices), num_triangles * 3))
        for triangle_number in octree.triangle_order[first_triangle:first_triangle + num_triangles]:
            indices.extend(scene_data.triangles[triangle_number][:3])

    built_mesh = mesh.StaticMesh(shared.materials, face_groups, indices,
                                 list(scene_data.vertices), scene_data.num_tex_coords)
    mesh.validate(built_mesh)

    return _write_files(filepath, built_mesh, octree, binary, texture_format,
                        writers, shared.texture_requests, scene_data.warnings)


def _run_collision(scene_data, filepath, texture_format, binary, writers):
    """衝突用オクツリーを書き出す。"""
    triangles = []
    group_keys = []
    for first, second, third, _material_key in scene_data.triangles:
        triangles.append((scene_data.vertices[first][:3],
                          scene_data.vertices[second][:3],
                          scene_data.vertices[third][:3]))
        group_keys.append(0)

    octree = octree_lib.build(triangles, group_keys,
                              octree_lib.MAX_TRIANGLES_COLLISION, octree_lib.MAX_DEPTH_COLLISION)

    # 頂点は位置が完全に同じものだけを統合する
    vertex_numbers = {}
    vertices = []
    indices = []
    face_groups = []
    for _key, first_triangle, num_triangles in octree.face_groups:
        face_groups.append(mesh.FaceGroup(0, len(indices), num_triangles * 3))
        for triangle_number in octree.triangle_order[first_triangle:first_triangle + num_triangles]:
            for corner in scene_data.triangles[triangle_number][:3]:
                position = scene_data.vertices[corner][:3]
                index = vertex_numbers.get(position)
                if index is None:
                    index = len(vertices)
                    vertex_numbers[position] = index
                    vertices.append(position + (0.0,) * (mesh.VERTEX_SIZE - 3))
                indices.append(index)

    entry = material_lib.GsMaterial((1.0, 1.0, 1.0, 1.0), (0.0, 0.0, 0.0, 1.0),
                                    (0.0, 0.0, 0.0, 1.0), {})
    built_mesh = mesh.StaticMesh([entry], face_groups, indices, vertices, 0, num_normals=0)
    mesh.validate(built_mesh)

    return _write_files(filepath, built_mesh, octree, binary, texture_format,
                        writers, [], scene_data.warnings)


def _write_files(filepath, built_mesh, octree, binary, texture_format, writers, texture_requests,
                 read_warnings):
    """メッシュ・.oct・テクスチャを書く。"""
    stem = os.path.splitext(filepath)[0]
    extension = "mshb" if binary else "msh"
    mesh_path = stem + "." + extension
    warnings = list(read_warnings)
    warnings.extend(export_static_mesh.check_stale_files(mesh_path, texture_requests,
                                                         texture_format, writers))

    writers.write_mesh(mesh_path, built_mesh, binary)
    octree_path = stem + ".oct"
    writers.write_octree(octree_path, os.path.basename(mesh_path), octree)

    requests, pixel_warnings = export_static_mesh.collect_pixels(texture_requests, writers.read_pixels)
    warnings.extend(pixel_warnings)

    texture_paths = []
    if requests:
        texture_paths = writers.write_textures(os.path.dirname(mesh_path), requests, texture_format)

    return ExportOutcome(mesh_path=mesh_path, texture_paths=texture_paths, warnings=warnings,
                         octree_path=octree_path)
