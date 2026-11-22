"""アーマチュアで変形するメッシュを、スケルトン・アニメーションと一緒に書き出す手順。

メッシュ・マテリアル・テクスチャの組み立ては export_static_mesh の手順を
skinned=True で使い、ここではスケルトンとアニメーションの組み立てと
.skl/.sklb・.anm/.anmb の書き出しを行う。入力は blender 層が読んだ SkinnedScene
（レスト姿勢のメッシュと、ボーンごとのキーのサンプル）。
"""

import os

from ..domain import animation as animation_lib
from ..domain import skeleton as skeleton_lib
from . import export_static_mesh
from .export_static_mesh import ExportError
from .ports import ExportOutcome


def run(skin_scene, filepath, texture_format, binary, writers):
    """SkinnedScene を書き出す。戻り値は ExportOutcome。

    スケルトンとアニメーションを先に組み立てて、問題があれば何も書かずに
    例外を出す。
    """
    skeleton = skeleton_lib.build(skin_scene.ordered_bones)
    animations = _build_animations(skeleton, skin_scene.actions)

    mesh_outcome = export_static_mesh.run(skin_scene.scene_data, filepath, texture_format,
                                          binary, writers, skinned=True)

    stem = os.path.splitext(filepath)[0]
    skeleton_path = stem + (".sklb" if binary else ".skl")
    animation_path = stem + (".anmb" if binary else ".anm")
    writers.write_skeleton(skeleton_path, skeleton, binary)
    writers.write_animation(animation_path, animations,
                            [bone.output_name for bone in skeleton.bones], binary)

    warnings = list(skin_scene.warnings)
    warnings.extend(_shear_warnings(skin_scene.actions))
    warnings.extend(mesh_outcome.warnings)
    warnings.extend(_stale_file_warnings(skeleton_path, animation_path, binary, writers))
    warnings.extend(_no_animation_warning(animations))

    return ExportOutcome(mesh_path=mesh_outcome.mesh_path, texture_paths=mesh_outcome.texture_paths,
                         warnings=warnings, skeleton_path=skeleton_path, animation_path=animation_path)


def _build_animations(skeleton, actions):
    """サンプリングしたアクションから GSLIB アニメーションを組み立てる。"""
    animations = []
    for action in actions:
        root_motion_bits = animation_lib.parse_root_motion(action.root_motion)
        if skeleton.has_dummy and root_motion_bits:
            raise ExportError("ダミーのルートがあるスケルトンでは gslib_root_motion を指定できません")
        animation = animation_lib.GsAnimation(action.name)
        for bone in skeleton.bones:
            animation.bone_frames.append(_build_bone_frame(bone, action))
        loops = action.use_cyclic and _max_time(animation) > 0
        if not loops:
            animation.bone_frames[0].key_frame_info |= animation_lib.CLAMP
        animation.bone_frames[0].key_frame_info |= root_motion_bits
        animations.append(animation)
    return animations


def _build_bone_frame(bone, action):
    """ボーン 1 本分のキーを作る（半球のそろえと間引きをする）。"""
    frame = animation_lib.BoneFrame()
    if bone.original_name is None:
        return frame  # ダミーはキーを書かない（GSLIB が既定値の単位で読む）
    samples = action.trs[bone.original_name]
    frame.scale_keys = animation_lib.thin_keys(
        _sample_keys(action.times, samples, 0), animation_lib.lerp,
        animation_lib.vector_error, animation_lib.SCALE_TOLERANCE)
    frame.rotate_keys = animation_lib.thin_keys(
        animation_lib.align_hemispheres(_sample_keys(action.times, samples, 1)),
        animation_lib.slerp, animation_lib.rotation_error, animation_lib.ROTATION_DOT_TOLERANCE)
    frame.position_keys = animation_lib.thin_keys(
        _sample_keys(action.times, samples, 2), animation_lib.lerp,
        animation_lib.vector_error, animation_lib.POSITION_TOLERANCE)
    return frame


def _sample_keys(times, samples, index):
    """サンプルの 1 成分（0=拡大、1=回転、2=位置）を (時刻, 値) の並びにする。"""
    return [(time, sample[index]) for time, sample in zip(times, samples)]


def _max_time(animation):
    """全ボーン全キーの最大時刻（キーが無ければ 0）。"""
    latest = 0
    for frame in animation.bone_frames:
        for keys in (frame.scale_keys, frame.rotate_keys, frame.position_keys):
            if keys:
                latest = max(latest, keys[-1][0])
    return latest


def _shear_warnings(actions):
    """キーを TRS に分解できなかったボーンの警告。"""
    warnings = []
    for action in actions:
        if action.shear_bones:
            names = "、".join(sorted(action.shear_bones))
            warnings.append(f"アクション {action.name}: ボーン {names} のキーがせん断を含みます。"
                            "アーマチュアの拡大を均一にするか適用してください")
    return warnings


def _stale_file_warnings(skeleton_path, animation_path, binary, writers):
    """GSLIB が優先して読み込む古いスケルトン・アニメーションのファイルを検出する。"""
    warnings = []
    stem = os.path.splitext(skeleton_path)[0]
    if not binary and writers.exists(stem + ".sklb"):
        warnings.append("同じ名前の古い .sklb があるため、そちらが優先して読み込まれます")
    stem = os.path.splitext(animation_path)[0]
    if not binary and writers.exists(stem + ".anmb"):
        warnings.append("同じ名前の古い .anmb があるため、そちらが優先して読み込まれます")
    return warnings


def _no_animation_warning(animations):
    """アクションが 1 つもないときの警告（numAnimations = 0 で書く）。"""
    if animations:
        return []
    return ["アニメーションが 1 つもないため、アニメーションなしで書き出しました"]
