"""GSLIB スケルトンのデータと組み立て規則。

GSLIB のボーンは並び順が意味を持つ: ボーン 0 がただ 1 つのルートで、姿勢の
計算はそこから子と兄弟をたどる。書き出す値（親からの相対位置と matBoneOffset）
は blender 層が GSLIB 座標で計算して渡し、ここでは親子の整合・ダミーのルート・
名前の正規化・上限の検査をして、ファイルに書ける形に整える。matBoneOffset は
ファイルどおり行ベクトル（4 行目が平行移動）の 16 個の数値で持つ。
"""

from . import naming

# StandardSkinMesh.vert の gs_BoneMatrices[200]
MAX_BONES = 200

# 変形ボーンのルートが 2 本以上のときに足すダミーのルートの名前
DUMMY_ROOT_NAME = "Root"

# ボーン名はバイナリの 64 バイト欄（終端の 0 込み）なので 63 バイトまで
MAX_BONE_NAME_BYTES = 63

# ダミーのルートの matBoneOffset（列ベクトル形式の行並びで並べた単位行列）
_DUMMY_OFFSET = (1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0)


class SkeletonError(Exception):
    """GSLIB のルールで書けないスケルトン。"""


class GsBone:
    """GSLIB のボーン 1 本分。"""

    def __init__(self, bone_id, output_name, original_name, parent_id, parent_offset, bone_offset):
        self.bone_id = bone_id
        self.output_name = output_name      # バイナリの 64 バイト欄に書く名前
        self.original_name = original_name  # Blender のボーン名（ダミーは None）
        self.parent_id = parent_id          # ルートは -1
        self.parent_offset = parent_offset  # (x, y, z)
        self.bone_offset = bone_offset      # matBoneOffset（行ベクトル形式の 16 個）


class GsSkeleton:
    """GSLIB スケルトン 1 つ分。"""

    def __init__(self, bones):
        self.bones = bones
        self._number_by_name = {bone.original_name: bone.bone_id for bone in bones
                                if bone.original_name is not None}

    @property
    def num_bones(self):
        return len(self.bones)

    @property
    def has_dummy(self):
        """ダミーのルートを足したか（変形ボーンのルートが 2 本以上のとき）。"""
        return self.bones[0].original_name is None

    def bone_number_of(self, original_name):
        """Blender のボーン名からボーン番号を返す（無ければ None）。"""
        return self._number_by_name.get(original_name)


def build(entries):
    """深さ優先順に並べた変形ボーンの定義から GsSkeleton を組み立てる。

    entries の 1 つは (元の名前, 親の元の名前か None, 親からの相対位置,
    matBoneOffset) で、matBoneOffset は列ベクトル形式の行並びで並べた 16 個の
    数値。変形ボーンのルートが 2 本以上のときは、原点のダミーのルートを
    ボーン 0 に足して元のルートをその子にする。
    """
    if not entries:
        raise SkeletonError("変形ボーンが 1 本もありません")

    _validate_entries(entries)
    roots = [entry for entry in entries if entry[1] is None]

    ordered = list(entries)
    has_dummy = len(roots) >= 2
    if has_dummy:
        ordered = [(None, None, (0.0, 0.0, 0.0), _DUMMY_OFFSET)] + ordered
    if len(ordered) > MAX_BONES:
        raise SkeletonError(f"ボーンが {len(ordered)} 本あります。{MAX_BONES} 本以内にしてください")

    names = _unique_names(ordered)
    bones = []
    numbers = {}
    for index, entry in enumerate(ordered):
        original_name, parent_name, parent_offset, offset = entry
        parent_id = _parent_id_of(index, parent_name, has_dummy, numbers)
        numbers[original_name] = index
        bones.append(GsBone(index, names[index], original_name, parent_id,
                            parent_offset, _transpose(offset)))
    return GsSkeleton(bones)


def _validate_entries(entries):
    """名前の重複と、親が自分より前にあることを確かめる。"""
    seen = set()
    for entry in entries:
        name, parent_name = entry[0], entry[1]
        if name in seen:
            raise SkeletonError(f"ボーン {name} が 2 回あります")
        seen.add(name)
        if parent_name is not None and parent_name not in seen:
            raise SkeletonError(f"ボーン {name} の親 {parent_name} が自分より先にありません")


def _parent_id_of(index, parent_name, has_dummy, numbers):
    """親のボーン番号。ルートは -1、ダミーを足したときの元のルートはダミー（0）。"""
    if index == 0 and has_dummy:
        return -1
    if parent_name is None:
        return 0 if has_dummy else -1
    return numbers[parent_name]


def _unique_names(ordered):
    """重複しない出力名を割り当てる（実ボーンを先に決め、ダミーは最後に決める）。"""
    used = set()
    names = [None] * len(ordered)
    for index, entry in enumerate(ordered):
        if entry[0] is not None:
            names[index] = _make_unique(_bone_name(entry[0]), used)
    for index, entry in enumerate(ordered):
        if entry[0] is None:
            names[index] = _make_unique(DUMMY_ROOT_NAME, used)
    return names


def _bone_name(original):
    """ボーン名をテクスチャ名と同じ規則で ASCII に正規化し、63 バイト以内にする。"""
    return naming.sanitize(original)[:MAX_BONE_NAME_BYTES]


def _make_unique(base, used):
    """base を重複しない名前にする（衝突したら _1、_2… を付ける）。"""
    name = base[:MAX_BONE_NAME_BYTES]
    serial = 0
    while name in used:
        serial += 1
        suffix = f"_{serial}"
        name = base[:MAX_BONE_NAME_BYTES - len(suffix)] + suffix
    used.add(name)
    return name


def _transpose(offset):
    """列ベクトル形式で並べた 16 個を、ファイルに書く行ベクトル形式（転置）に並べ替える。"""
    return tuple(offset[column * 4 + row] for row in range(4) for column in range(4))
