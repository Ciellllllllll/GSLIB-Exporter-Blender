"""書き出しボタンの操作。

シーンの読み取り（blender 層）と、書き込みの入口（infrastructure）をつないで、
application の手順に渡す。設定の出力の種類（export_kind）で手順を呼び分ける。
"""

import os

import bpy

from ..application import (export_aux_lights, export_indirect, export_octree,
                           export_skinned_mesh, export_static_mesh)
from ..infrastructure import (aux_light_writer, animation_writer, format_writer,
                              indirect_writer, octree_writer, skeleton_writer, texture_output)
from . import material_reader, scene_reader, skeleton_reader


class Writers:
    """application に渡す書き込みの入口（ports.py の docstring にある入口の実装）。"""

    def __init__(self, scene_data):
        self._scene_data = scene_data

    def write_mesh(self, path, mesh, binary):
        format_writer.write_mesh(path, mesh, binary)

    def write_octree(self, path, mesh_file_name, octree):
        octree_writer.write_octree(path, mesh_file_name, octree)

    def write_skeleton(self, path, skeleton, binary):
        skeleton_writer.write_skeleton(path, skeleton, binary)

    def write_animation(self, path, animations, bone_names, binary):
        animation_writer.write_animation(path, animations, bone_names, binary)

    def write_indirect(self, path, indirect_mesh, mesh_file_name):
        indirect_writer.write(path, indirect_mesh, mesh_file_name)

    def write_aux_lights(self, path, lights):
        aux_light_writer.write(path, lights)

    def write_textures(self, directory, requests, texture_format):
        return texture_output.write_textures(directory, requests, texture_format)

    def exists(self, path):
        return os.path.exists(path)

    def read_pixels(self, image_name):
        """テクスチャ計画の元画像名からピクセルを取り出す。"""
        image = self._scene_data.images.get(image_name)
        if image is None:
            return None
        return material_reader.read_pixels(image)


# 出力の種類と、ファイル選択に使う拡張子の対応。None はバイナリ設定で決める
_EXTENSIONS = {
    "STATIC": None,
    "SKINNED": None,
    "OCTREE": "oct",
    "COLLISION": "oct",
    "INDIRECT": "ind",
    "AUX_LIGHT": "txt",
}


class GSLIB_OT_export(bpy.types.Operator):
    """表示中の内容を GSLIB 形式で書き出す"""

    bl_idname = "gslib_exporter.export"
    bl_label = "書き出す"
    bl_options = {"REGISTER"}

    filepath: bpy.props.StringProperty(subtype="FILE_PATH")

    def invoke(self, context, event):
        # 拡張子は現在の設定に合わせて付け直す（設定を変えて再実行しても正しいファイルになる）
        settings = self._settings(context)
        extension = _EXTENSIONS[settings.export_kind]
        if extension is None:
            extension = "mshb" if settings.use_binary else "msh"
        if self.filepath:
            self.filepath = os.path.splitext(self.filepath)[0] + "." + extension
        else:
            self.filepath = "Scene." + extension
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        settings = self._settings(context)
        try:
            outcome = self._run(settings)
        except Exception as error:
            self.report({"ERROR"}, f"書き出しに失敗しました: {error}")
            return {"CANCELLED"}

        if outcome.warnings:
            self.report({"WARNING"}, "、".join(outcome.warnings))
        else:
            self.report({"INFO"}, f"{self._written_paths(outcome)} に書き出しました")
        return {"FINISHED"}

    def _run(self, settings):
        """出力の種類に合わせてシーンを読み、書き出し手順を呼ぶ。"""
        if settings.export_kind == "SKINNED":
            skin_scene = skeleton_reader.read(settings.texture_format)
            return export_skinned_mesh.run(
                skin_scene, self.filepath,
                settings.texture_format, settings.use_binary, Writers(skin_scene.scene_data))
        if settings.export_kind in ("OCTREE", "COLLISION"):
            scene_data = scene_reader.read(settings.texture_format)
            return export_octree.run(
                scene_data, self.filepath,
                settings.texture_format, settings.use_binary, Writers(scene_data),
                settings.export_kind)
        if settings.export_kind == "INDIRECT":
            scene_data = scene_reader.read_indirect(settings.texture_format)
            return export_indirect.run(
                scene_data, self.filepath,
                settings.texture_format, settings.use_binary, Writers(scene_data))
        if settings.export_kind == "AUX_LIGHT":
            lights, light_threshold, warnings = scene_reader.read_lights()
            return export_aux_lights.run(lights, light_threshold, self.filepath, warnings,
                                         Writers(None))
        scene_data = scene_reader.read(settings.texture_format)
        return export_static_mesh.run(
            scene_data, self.filepath,
            settings.texture_format, settings.use_binary, Writers(scene_data))

    def _written_paths(self, outcome):
        """書き出したファイルのパスをつなげた報告文。"""
        paths = [outcome.mesh_path]
        for path in (outcome.octree_path, outcome.indirect_path,
                     outcome.skeleton_path, outcome.animation_path):
            if path:
                paths.append(path)
        return "、".join(paths)

    def _settings(self, context):
        return context.scene.gslib_exporter
