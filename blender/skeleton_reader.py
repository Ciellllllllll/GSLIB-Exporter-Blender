"""アーマチュア・ボーン・アクションを読み、スキンメッシュ用のデータを集める。

シーンは書き換えない。読み取りの間だけ変えるもの（pose_position、アクション、
スロット、NLA の評価、ポーズボーンの値、現在フレーム）は必ず退避して
finally で戻す。メッシュの頂点は scene_reader の手順でレスト姿勢の評価結果
から集め、ウェイトはこの層で頂点ごとに作って統合キーに渡す。
"""

import math

import bpy
from mathutils import Matrix

from ..domain import coordinates
from ..domain import skeleton as skeleton_lib
from . import scene_reader


class ExportError(Exception):
    """書き出しを続けられない問題。"""


# キーを TRS に分解して組み直したとき、元の行列とこの差を越えたらせん断として警告する
SHEAR_LIMIT = 1e-4

# coordinates.to_gslib_character と同じ基底変換 G（列ベクトル: (x, y, z) → (x, z, -y)）
_GSLIB_BASIS = Matrix(((1.0, 0.0, 0.0, 0.0),
                       (0.0, 0.0, 1.0, 0.0),
                       (0.0, -1.0, 0.0, 0.0),
                       (0.0, 0.0, 0.0, 1.0)))


class BonePlan:
    """書き出しに必要なボーン 1 本分の定数（レスト姿勢で決まる値）。"""

    def __init__(self, name, parent_name, parent_offset, offset_rows, frame, rest_matrix, pose_bone):
        self.name = name
        self.parent_name = parent_name          # いちばん近い変形ボーンの祖先（無ければ None）
        self.parent_offset = parent_offset      # ParentBoneOffset（GSLIB 座標）
        self.offset_rows = offset_rows          # matBoneOffset（列ベクトル形式の行並び）
        self.frame = frame                      # 基準の枠 F_b（GSLIB 座標）
        self.rest_matrix = rest_matrix          # Rest_b（アーマチュア空間）
        self.pose_bone = pose_bone


class ActionSamples:
    """1 つのアクションをサンプリングした結果。"""

    def __init__(self, name, use_cyclic, root_motion, times, trs, shear_bones):
        self.name = name
        self.use_cyclic = use_cyclic
        self.root_motion = root_motion
        self.times = times              # 60fps 単位の整数時刻（昇順・重複なし）
        self.trs = trs                  # ボーン名 → [(拡大, 回転, 位置)]（times と同じ長さ）
        self.shear_bones = shear_bones  # 分解の誤差が大きかったボーンの名前


class SkinnedScene:
    """スキンメッシュの書き出し手順に渡す、シーンから集めたデータ。"""

    def __init__(self, scene_data, ordered_bones, actions, warnings):
        self.scene_data = scene_data        # scene_reader.SceneData（レスト姿勢・ウェイト付き）
        self.ordered_bones = ordered_bones  # domain/skeleton.build に渡すボーンの定義
        self.actions = actions              # ActionSamples のリスト（書き出す順）
        self.warnings = warnings


def read(texture_format):
    """スキンメッシュの書き出しに必要なデータを集める。texture_format は 'DDS' か 'PNG'。"""
    visible_meshes = [mesh_object for mesh_object in bpy.context.view_layer.objects
                      if mesh_object.type == "MESH" and mesh_object.visible_get()]
    armature = _select_armature(visible_meshes)
    targets, skipped_count = _collect_targets(armature, visible_meshes)

    plans = _collect_bones(armature)
    entries = [(plan.name, plan.parent_name, plan.parent_offset, plan.offset_rows) for plan in plans]
    skeleton = skeleton_lib.build(entries)
    number_by_name = {plan.name: skeleton.bone_number_of(plan.name) for plan in plans}

    warnings = []
    if skipped_count:
        warnings.append(f"アーマチュアと関係のないメッシュ {skipped_count} 件は書きません")
    skin_key_of = _make_skin_key_of(armature, number_by_name, warnings)

    # ポーズとフレームは、最初の depsgraph の更新（アクションの評価で手で付けた
    # ポーズが上書きされる）より前に退避し、全部読み終わったら戻す
    scene = bpy.context.scene
    saved_frame = scene.frame_current
    saved_subframe = scene.frame_subframe
    saved_poses = _save_pose_bones(armature)
    try:
        scene_data = _read_meshes_in_rest(armature, targets, texture_format, skin_key_of)
        actions = _sample_actions(armature, plans)
        return SkinnedScene(scene_data, entries, actions, warnings)
    finally:
        scene.frame_set(saved_frame, subframe=saved_subframe)
        bpy.context.view_layer.update()
        # ポーズの復元は update の後（update は未消化のアニメーションの評価で
        # キーのあるチャンネルの値を上書きするので、復元を最後にする）
        _restore_pose_bones(armature, saved_poses)


def _select_armature(visible_meshes):
    """書き出すアーマチュアを 1 つ決める。無いときと 2 つ以上のときは例外。"""
    armatures = []
    for mesh_object in visible_meshes:
        for modifier in mesh_object.modifiers:
            if modifier.type == "ARMATURE" and modifier.show_viewport and modifier.object is not None:
                armatures.append(modifier.object)
        if _is_bone_child(mesh_object):
            armatures.append(mesh_object.parent)
    unique = []
    for armature in armatures:
        if armature.type == "ARMATURE" and armature not in unique:
            unique.append(armature)
    if not unique:
        raise ExportError("Armature モディファイアやボーンの親を持つメッシュが表示されていません")
    if len(unique) >= 2:
        raise ExportError("アーマチュアが 2 つ以上あります。1 つにしてください")
    return unique[0]


def _is_bone_child(mesh_object):
    """ボーンを親にしているメッシュか。"""
    return mesh_object.parent_type == "BONE" and mesh_object.parent is not None


def _collect_targets(armature, visible_meshes):
    """書き出すメッシュ（アーマチュアで変形するものとボーンの子）を集める。"""
    targets = []
    skipped = 0
    for mesh_object in visible_meshes:
        if _uses_armature(mesh_object, armature) or (_is_bone_child(mesh_object)
                                                     and mesh_object.parent == armature):
            targets.append(mesh_object)
        else:
            skipped += 1
    return targets, skipped


def _uses_armature(mesh_object, armature):
    """表示が有効な Armature モディファイアでこのアーマチュアを使うか。

    評価済みオブジェクトのモディファイアは、コピーオンライトの別インスタンス
    を指すことがあるので original で比べる。
    """
    for modifier in mesh_object.modifiers:
        if modifier.type == "ARMATURE" and modifier.show_viewport:
            candidate = modifier.object
            if candidate is not None and getattr(candidate, "original", candidate) == armature:
                return True
    return False


def _collect_bones(armature):
    """変形ボーンだけをルートから深さ優先で並べ、ボーンごとの定数を作る。"""
    plans = []
    for bone in armature.data.bones:
        if bone.parent is None:
            _walk_bone(bone, None, armature, plans)
    return plans


def _walk_bone(bone, parent_plan, armature, plans):
    """レスト階層をたどる。変形ボーンだけを並べ、親はいちばん近い変形ボーンの祖先。"""
    if bone.use_deform:
        plan = _make_bone_plan(bone, parent_plan, armature)
        plans.append(plan)
        for child in bone.children:
            _walk_bone(child, plan, armature, plans)
    else:
        for child in bone.children:
            _walk_bone(child, parent_plan, armature, plans)


def _make_bone_plan(bone, parent_plan, armature):
    """ボーン 1 本分の定数を作る。

    基準の枠 F_b は、最上位の実ボーン（親がワールドかダミー）が T(bind)、
    それ以外が G·W·Rest_b（レスト姿勢の回転まで含める）。最上位の実ボーン
    の F に回転を含めないのは、ルートモーションで回転を単位にされたときに
    レスト姿勢の見た目になるようにするため。
    """
    rest_matrix = bone.matrix_local.copy()
    world = armature.matrix_world.copy()
    world_and_basis = _GSLIB_BASIS @ world
    frame = world_and_basis @ rest_matrix            # F_b = G·W·Rest_b

    if parent_plan is None:
        # 最上位の実ボーンは回転を含めない（ルートモーションで回転を単位に
        # されたとき、レスト姿勢の見た目になるようにするため）
        frame = Matrix.Translation(frame.translation)
        parent_frame = Matrix.Identity(4)
        parent_name = None
    else:
        parent_frame = parent_plan.frame
        parent_name = parent_plan.name

    parent_offset = tuple((parent_frame.inverted() @ frame).translation)
    offset_rows = tuple(frame.inverted()[row][column] for row in range(4) for column in range(4))
    return BonePlan(bone.name, parent_name, parent_offset, offset_rows, frame,
                    rest_matrix, armature.pose.bones[bone.name])


def _make_skin_key_of(armature, number_by_name, warnings):
    """scene_reader に渡す、頂点ごとの（ウェイト 3 本, ボーン番号 4 個）を作る関数。

    ウェイトが無い頂点と、変形ボーンにたどり着けないボーンの子メッシュは
    ボーン 0（ダミーがあればダミー、無ければルート）に固定する。
    """
    bone_zero = 0

    def skin_key_of(evaluated_object, vertex_count):
        if _uses_armature(evaluated_object, armature):
            return _group_skin_keys(evaluated_object, vertex_count, number_by_name, bone_zero, warnings)
        return _bone_child_skin_keys(armature, evaluated_object, vertex_count,
                                     number_by_name, bone_zero, warnings)

    return skin_key_of


def _group_skin_keys(evaluated_object, vertex_count, number_by_name, bone_zero, warnings):
    """頂点グループから大きい順に 4 本選び、合計 1 に正規化する。

    ファイルには 3 本だけ書く（4 本目は GSLIB が 1-合計 で求める）。ウェイトが
    無い頂点はボーン 0 にウェイト 1 で出して数を警告する。
    """
    deform_groups = [group for group in evaluated_object.vertex_groups if group.name in number_by_name]
    unweighted = 0
    keys = []
    for vertex_index in range(vertex_count):
        pairs = []
        for group in deform_groups:
            weight = _weight_of(group, vertex_index)
            if weight > 0.0:
                pairs.append((weight, number_by_name[group.name]))
        pairs.sort(reverse=True)
        picked = pairs[:4]
        total = sum(weight for weight, _ in picked)
        if total <= 0.0:
            unweighted += 1
            keys.append((1.0, 0.0, 0.0, bone_zero, 0, 0, 0))
            continue
        scale = 1.0 / total
        keys.append(_skin_key([(weight * scale, number) for weight, number in picked], bone_zero))
    if unweighted:
        warnings.append(f"{unweighted} 個の頂点に変形ボーンのウェイトがなかったため、"
                        f"ボーン {bone_zero} で出しました")
    return keys


def _weight_of(group, vertex_index):
    """頂点のグループのウェイト（グループに無い頂点は 0.0）。"""
    try:
        return group.weight(vertex_index)
    except RuntimeError:
        return 0.0


def _bone_child_skin_keys(armature, evaluated_object, vertex_count, number_by_name, bone_zero, warnings):
    """ボーンを親にしたメッシュは、そのボーンにウェイト 1 で固定する。

    親のボーンが変形ボーンでなければ、いちばん近い変形ボーンの祖先を使う。
    どちらも無いときはボーン 0 で出して警告する。
    """
    parent_bone = evaluated_object.parent_bone
    number = None
    if parent_bone and parent_bone in armature.pose.bones:
        ancestor = _nearest_deform_bone(armature.pose.bones[parent_bone].bone)
        if ancestor is not None:
            number = number_by_name.get(ancestor)
    if number is None:
        warnings.append(f"{evaluated_object.name}: 親ボーン {parent_bone} に変形ボーンがないため、"
                        f"ボーン {bone_zero} で出しました")
        number = bone_zero
    return [(1.0, 0.0, 0.0, number, 0, 0, 0)] * vertex_count


def _nearest_deform_bone(bone):
    """自分もしくは祖先でいちばん近い変形ボーンの名前（無ければ None）。"""
    current = bone
    while current is not None:
        if current.use_deform:
            return current.name
        current = current.parent
    return None


def _skin_key(picked, bone_zero):
    """4 本に満たないウェイトを 0 で補い、(w0, w1, w2, b0, b1, b2, b3) の形にする。"""
    padded = picked + [(0.0, bone_zero)] * (4 - len(picked))
    weights = [pair[0] for pair in padded[:3]]
    numbers = [pair[1] for pair in padded]
    return tuple(weights) + tuple(numbers)


def _read_meshes_in_rest(armature, targets, texture_format, skin_key_of):
    """レスト姿勢の評価結果でメッシュを読む（pose_position は必ず戻す）。"""
    saved_pose_position = armature.data.pose_position
    armature.data.pose_position = "REST"
    bpy.context.view_layer.update()
    try:
        return scene_reader.read(texture_format, objects=targets, skin_key_of=skin_key_of,
                                 to_gslib=coordinates.to_gslib_character)
    finally:
        armature.data.pose_position = saved_pose_position
        bpy.context.view_layer.update()


def _collect_actions(armature):
    """書き出すアクションとスロットを順に集める。

    下の NLA トラックから順（トラック内は開始フレーム順）に集め、最後に
    アクティブなアクションが入っていなければ足す。同じアクションは 1 回だけ。
    """
    animation_data = armature.animation_data
    if animation_data is None:
        return []
    collected = []
    seen = set()
    for track in animation_data.nla_tracks:
        strips = sorted(track.strips, key=lambda strip: (strip.frame_start, strip.frame_end))
        for strip in strips:
            if strip.action is None or strip.action.name in seen:
                continue
            seen.add(strip.action.name)
            collected.append((strip.action, strip.action_slot))
    active = animation_data.action
    if active is not None and active.name not in seen:
        collected.append((active, animation_data.action_slot))
    return collected


def _sample_actions(armature, plans):
    """各アクションをフレームごとに評価してキーの値を集める。

    ポーズとフレームの退避と復元は read() が行う。ここでは各アクションごとに、
    ポーズを単位に戻してからサンプリングする。
    """
    return [_sample_action(armature, plans, action, slot)
            for action, slot in _collect_actions(armature)]


def _sample_action(armature, plans, action, slot):
    """アクション 1 つをフレームごとに評価する。"""
    animation_data = armature.animation_data
    saved_action = animation_data.action
    saved_slot = animation_data.action_slot
    saved_use_nla = animation_data.use_nla
    saved_pose_position = armature.data.pose_position
    try:
        # pose_bone.matrix は REST モードだとレスト姿勢になるので、POSE にして読む
        armature.data.pose_position = "POSE"
        bpy.context.view_layer.update()
        _reset_pose_bones(armature)
        animation_data.use_nla = False
        animation_data.action = action
        animation_data.action_slot = _pick_slot(action, slot)
        return _sample_frames(armature, plans, action)
    finally:
        animation_data.action = saved_action
        if saved_action is not None:
            # slot が None（スロットの決まっていないアクション）だったときも、
            # None を代入して元の状態に戻す
            animation_data.action_slot = saved_slot
        animation_data.use_nla = saved_use_nla
        armature.data.pose_position = saved_pose_position
        bpy.context.view_layer.update()


def _sample_frames(armature, plans, action):
    """範囲の各整数フレームで各ボーンの TRS を集める。

    時刻は 60fps 単位の整数に丸め、同じ時刻になったキーは最初のサンプルを残して
    1 つにする（時刻 0 が開始フレームの姿勢になるように）。
    """
    scene = bpy.context.scene
    fps = scene.render.fps / scene.render.fps_base
    start, end = action.frame_range
    first = math.ceil(start - 1e-6)
    last = math.floor(end + 1e-6)
    frames = [(frame, 0.0) for frame in range(first, last + 1)]
    if not frames:
        # 整数を含まない手動のフレーム範囲でも、少なくとも 1 サンプルは出す
        middle = (start + end) / 2.0
        frames = [(math.floor(middle), middle - math.floor(middle))]
    times = [round((frame + subframe - start) * 60.0 / fps) for frame, subframe in frames]
    kept = [index for index in range(len(frames))
            if index == 0 or times[index] != times[index - 1]]

    trs = {plan.name: [] for plan in plans}
    shear_bones = set()
    for index in kept:
        frame, subframe = frames[index]
        scene.frame_set(frame, subframe=subframe)
        bpy.context.view_layer.update()
        for plan, sample in zip(plans, _frame_trs(armature, plans, shear_bones)):
            trs[plan.name].append(sample)
    return ActionSamples(action.name, action.use_cyclic, _root_motion_of(action),
                         [times[index] for index in kept], trs, shear_bones)


def _frame_trs(armature, plans, shear_bones):
    """1 フレームの各ボーンのキーの値（拡大, 回転, 位置）を作る。

    変形行列は D_b = G·W·Pose_b·Rest_b⁻¹·W⁻¹·G⁻¹、GSLIB 側の姿勢は
    O_b = D_b·F_b。キーは A_b = T(-ParentBoneOffset)·O_parent⁻¹·O_b を
    TRS に分解したもの。分解して組み直した行列の差が大きいボーンは警告の
    対象にする。
    """
    world = armature.matrix_world.copy()
    world_and_basis = _GSLIB_BASIS @ world
    world_and_basis_inverse = world_and_basis.inverted()

    orientations = {}
    for plan in plans:
        pose_matrix = plan.pose_bone.matrix.copy()
        deformation = (world_and_basis @ pose_matrix @ plan.rest_matrix.inverted()
                       @ world_and_basis_inverse)
        orientations[plan.name] = deformation @ plan.frame

    samples = []
    for plan in plans:
        own_pose = orientations[plan.name]
        parent_pose = orientations[plan.parent_name] if plan.parent_name is not None else None
        key_matrix = _key_matrix(plan, own_pose, parent_pose)
        samples.append(_decompose(plan.name, key_matrix, shear_bones))
    return samples


def _key_matrix(plan, own_pose, parent_pose):
    """キーの行列 A_b を作る。親が無いボーン（ワールドかダミー）は O_parent = I。"""
    parent_offset = Matrix.Translation(plan.parent_offset)
    if parent_pose is None:
        return parent_offset.inverted() @ own_pose
    return parent_offset.inverted() @ parent_pose.inverted() @ own_pose


def _decompose(bone_name, key_matrix, shear_bones):
    """キーの行列を TRS に分解し、せん断の有無を調べる。"""
    scale = key_matrix.to_scale()
    quaternion = key_matrix.to_quaternion()
    rotation_matrix = quaternion.to_matrix()
    scale_matrix = Matrix.Diagonal((scale[0], scale[1], scale[2]))
    original = key_matrix.to_3x3()
    difference = max(abs((rotation_matrix @ scale_matrix)[row][column] - original[row][column])
                     for row in range(3) for column in range(3))
    if difference > SHEAR_LIMIT:
        shear_bones.add(bone_name)

    location = tuple(key_matrix.translation)
    rotation = (quaternion.x, quaternion.y, quaternion.z, quaternion.w)
    return (tuple(scale), rotation, location)


def _root_motion_of(action):
    """アクションのカスタムプロパティ gslib_root_motion の値。"""
    return action.get("gslib_root_motion")


def _pick_slot(action, preferred):
    """アクションに割り当てるスロットを決める（ストリップのスロットか最初のスロット）。"""
    identifiers = [entry.identifier for entry in action.slots]
    if preferred is not None and preferred.identifier in identifiers:
        return preferred
    if identifiers:
        return action.slots[0]
    return None


def _save_pose_bones(armature):
    """全ポーズボーンの姿勢の値を退避する。"""
    saved = {}
    for pose_bone in armature.pose.bones:
        saved[pose_bone.name] = (pose_bone.location.copy(), pose_bone.rotation_mode,
                                 pose_bone.rotation_quaternion.copy(), pose_bone.rotation_euler.copy(),
                                 tuple(pose_bone.rotation_axis_angle), tuple(pose_bone.scale))
    return saved


def _restore_pose_bones(armature, saved):
    """退避したポーズボーンの値を戻す。"""
    for pose_bone in armature.pose.bones:
        location, mode, quaternion, euler, axis_angle, scale = saved[pose_bone.name]
        pose_bone.rotation_mode = mode
        pose_bone.location = location
        pose_bone.rotation_quaternion = quaternion
        pose_bone.rotation_euler = euler
        pose_bone.rotation_axis_angle = axis_angle
        pose_bone.scale = scale


def _reset_pose_bones(armature):
    """全ポーズボーンを単位に戻す（F-Curve の無いボーンに前のアクションの値が残るため）。"""
    for pose_bone in armature.pose.bones:
        pose_bone.location = (0.0, 0.0, 0.0)
        pose_bone.rotation_quaternion = (1.0, 0.0, 0.0, 0.0)
        pose_bone.rotation_euler = (0.0, 0.0, 0.0)
        pose_bone.rotation_axis_angle = (0.0, 0.0, 1.0, 0.0)
        pose_bone.scale = (1.0, 1.0, 1.0)
