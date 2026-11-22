"""表示中のメッシュを GSLIB インダイレクトメッシュとして書き出す手順。

形状（シェイプ）ごとの頂点と三角形、インスタンスのワールド行列を受け取り、
マテリアルの統合 → 形状の結合 → インスタンスの分解 → メッシュとテクスチャと
.ind の書き出しを行う。マテリアルとテクスチャの組み立て、面グループの組み立て、
古いファイルの検出は、静的メッシュの手順（export_static_mesh）と同じものを使う。
"""

import os
from dataclasses import dataclass

from ..domain import indirect as indirect_domain
from ..domain import mesh
from ..domain import naming
from . import export_static_mesh
from .export_static_mesh import ExportError
from .ports import ExportOutcome


@dataclass
class ExportPlan:
    """書き出す内容（メッシュと描画命令、それに付くテクスチャの計画）。"""

    static_mesh: mesh.StaticMesh
    indirect_mesh: indirect_domain.IndirectMesh
    texture_requests: list
    warnings: list


def run(scene_data, filepath, texture_format, binary, writers):
    """IndirectSceneData を書き出す。戻り値は ExportOutcome。"""
    extension = "mshb" if binary else "msh"
    mesh_path = os.path.splitext(filepath)[0] + "." + extension
    mesh_file_name = os.path.basename(mesh_path)
    problem = naming.check_file_name(mesh_file_name)
    if problem:
        raise ExportError(problem)

    plan = _build_plan(scene_data, texture_format)

    warnings = list(scene_data.warnings) + list(plan.warnings)
    warnings.extend(export_static_mesh.check_stale_files(mesh_path, plan.texture_requests,
                                                         texture_format, writers))

    writers.write_mesh(mesh_path, plan.static_mesh, binary)
    indirect_path = os.path.splitext(filepath)[0] + ".ind"
    writers.write_indirect(indirect_path, plan.indirect_mesh, mesh_file_name)

    requests, pixel_warnings = export_static_mesh.collect_pixels(plan.texture_requests,
                                                                 writers.read_pixels)
    warnings.extend(pixel_warnings)

    texture_paths = []
    if requests:
        texture_paths = writers.write_textures(os.path.dirname(mesh_path), requests, texture_format)

    return ExportOutcome(mesh_path=mesh_path, texture_paths=texture_paths, warnings=warnings,
                         indirect_path=indirect_path)


def _build_plan(scene_data, texture_format):
    """メッシュと描画命令とテクスチャの計画を組み立てる。"""
    shared = export_static_mesh.build_material_plan(
        scene_data.materials, [shape.triangles for shape in scene_data.shapes], texture_format)

    vertices = []
    indices = []
    face_groups = []
    shape_instance_lists = []
    warnings = []
    for shape_source in scene_data.shapes:
        vertex_offset = len(vertices)
        groups, shape_indices = export_static_mesh.build_geometry(shape_source.triangles,
                                                                  shared.material_nos,
                                                                  shared.categories)
        index_offset = len(indices)
        indices.extend(index + vertex_offset for index in shape_indices)
        vertices.extend(shape_source.vertices)
        for group in groups:
            group.start_indices += index_offset
        face_groups.extend(groups)
        sphere = indirect_domain.shape_bounding_sphere(shape_source.vertices)
        shape_instance_lists.append(indirect_domain.build_instances(
            shape_source.world_matrices, sphere, groups, warnings))

    if not shape_instance_lists:
        raise ExportError("書き出すオブジェクトがありません")
    instances = indirect_domain.arrange_instances(shape_instance_lists, shared.categories)
    if not instances:
        raise ExportError("描画命令が 1 つもありません")
    command_infos = indirect_domain.build_command_infos(instances)

    built_mesh = mesh.StaticMesh(shared.materials, face_groups, indices, vertices,
                                 scene_data.num_tex_coords)
    mesh.validate(built_mesh)

    indirect_mesh = indirect_domain.IndirectMesh(command_infos, instances)
    return ExportPlan(static_mesh=built_mesh, indirect_mesh=indirect_mesh,
                      texture_requests=shared.texture_requests, warnings=warnings)
