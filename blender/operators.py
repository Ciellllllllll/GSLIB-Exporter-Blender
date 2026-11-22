"""書き出しボタンの操作。

シーンの読み取り（blender 層）と、書き込みの入口（infrastructure）をつないで、
application の手順に渡す。
"""

import os

import bpy

from ..application import export_static_mesh
from ..infrastructure import format_writer, texture_output
from . import material_reader, scene_reader


class Writers:
    """application に渡す書き込みの入口（ports.py の docstring にある入口の実装）。"""

    def __init__(self, scene_data):
        self._scene_data = scene_data

    def write_mesh(self, path, mesh, binary):
        format_writer.write_mesh(path, mesh, binary)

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


class GSLIB_OT_export_static_mesh(bpy.types.Operator):
    """表示中のメッシュを GSLIB 形式で書き出す"""

    bl_idname = "gslib_exporter.export_static_mesh"
    bl_label = "静的メッシュを書き出す"
    bl_options = {"REGISTER"}

    filepath: bpy.props.StringProperty(subtype="FILE_PATH")

    def invoke(self, context, event):
        # 拡張子は現在のバイナリ設定に合わせて付け直す（設定を変えて再実行しても正しいファイルになる）
        extension = "mshb" if self._settings(context).use_binary else "msh"
        if self.filepath:
            self.filepath = os.path.splitext(self.filepath)[0] + "." + extension
        else:
            self.filepath = "Scene." + extension
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        settings = self._settings(context)
        try:
            scene_data = scene_reader.read(settings.texture_format)
            outcome = export_static_mesh.run(
                scene_data, self.filepath,
                settings.texture_format, settings.use_binary, Writers(scene_data))
        except Exception as error:
            self.report({"ERROR"}, f"書き出しに失敗しました: {error}")
            return {"CANCELLED"}

        if outcome.warnings:
            self.report({"WARNING"}, "、".join(outcome.warnings))
        else:
            self.report({"INFO"}, f"{outcome.mesh_path} に書き出しました")
        return {"FINISHED"}

    def _settings(self, context):
        return context.scene.gslib_exporter
