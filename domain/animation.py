"""GSLIB アニメーションのキーのデータと、整え方の規則。

キーの値はすべてファイルと同じ形（拡大 (x, y, z)、回転 (x, y, z, w)、
位置 (x, y, z)、時刻は 60fps 単位の整数）。半球のそろえと間引きは、GSLIB の
読み込み側の補間（線形と、最短経路を取る gsQuaternionSlerp と同じもの）で
検査してから消す。
"""

import math

# KeyFrameInfo のビット（GSanimation.h）
CLAMP = 1 << 0
ROOT_MOTION_X = 1 << 1
ROOT_MOTION_Y = 1 << 2
ROOT_MOTION_Z = 1 << 3
ROOT_MOTION_R = 1 << 4

# 間引きで消せるキーの誤差。位置と拡大は成分差の最大値、回転は内積の絶対値で判定する。
# 回転を緩くすると、原点から遠い頂点で読み戻した変形が 1e-3 を越えてずれる
POSITION_TOLERANCE = 1e-5
SCALE_TOLERANCE = 1e-5
ROTATION_DOT_TOLERANCE = 1e-9

# アクションのカスタムプロパティ gslib_root_motion の文字とビットの対応（GSLIB の軸）
ROOT_MOTION_CHARS = {"X": ROOT_MOTION_X, "Y": ROOT_MOTION_Y,
                     "Z": ROOT_MOTION_Z, "R": ROOT_MOTION_R}


class BoneFrame:
    """ボーン 1 本分のキー。"""

    def __init__(self, key_frame_info=0):
        self.key_frame_info = key_frame_info
        self.scale_keys = []      # (時刻, (x, y, z))
        self.rotate_keys = []     # (時刻, (x, y, z, w))
        self.position_keys = []   # (時刻, (x, y, z))


class GsAnimation:
    """アニメーション 1 つ分。bone_frames はスケルトンのボーンと同じ順。"""

    def __init__(self, name):
        self.name = name          # テキスト版のコメントに書くアクション名
        self.bone_frames = []


def parse_root_motion(value):
    """アクションのカスタムプロパティ gslib_root_motion を KeyFrameInfo のビットにする。"""
    if value is None:
        return 0
    if not isinstance(value, str):
        raise ValueError(f"gslib_root_motion は文字列で指定してください: {value!r}")
    bits = 0
    for char in value:
        if char not in ROOT_MOTION_CHARS:
            raise ValueError(f"gslib_root_motion に使えない文字があります: {char!r}（X Y Z R のみ）")
        bits |= ROOT_MOTION_CHARS[char]
    return bits


def align_hemispheres(rotate_keys):
    """回転キーを前のキーと同じ半球にそろえる（内積が負なら符号を反転する）。"""
    aligned = []
    previous = None
    for time, value in rotate_keys:
        if previous is not None and _dot(previous, value) < 0.0:
            value = tuple(-component for component in value)
        aligned.append((time, value))
        previous = value
    return aligned


def thin_keys(keys, interpolate, error_of, tolerance):
    """線形補間で再現できるキーを間引く（先頭と末尾は必ず残す）。

    keys は時間順のサンプル全部。消したキーの区間について、元のサンプル全部が
    残した両端のキーの補間で tolerance 以内になるように選ぶ。
    """
    if len(keys) <= 2:
        return list(keys)
    kept = [0]
    current = 0
    while current < len(keys) - 1:
        end = current + 1
        for candidate in range(current + 1, len(keys)):
            if _reproducible(keys, current, candidate, interpolate, error_of, tolerance):
                end = candidate
            else:
                break
        kept.append(end)
        current = end
    return [keys[index] for index in kept]


def lerp(first, second, weight):
    """3 つの数値の線形補間（gsVector3Lerp と同じ）。"""
    return tuple(first[index] + (second[index] - first[index]) * weight for index in range(3))


def slerp(first, second, weight):
    """四元数の球面線形補間（gsQuaternionSlerp と同じ。最短経路を取る）。"""
    cos_theta = _dot(first, second)
    if cos_theta < 0.0:
        cos_theta = -cos_theta
        second = tuple(-component for component in second)
    beta = 1.0 - weight
    if (1.0 - cos_theta) > 0.001:
        theta = math.acos(min(1.0, cos_theta))
        beta = math.sin(theta * beta) / math.sin(theta)
        weight = math.sin(theta * weight) / math.sin(theta)
    blended = tuple(beta * first[index] + weight * second[index] for index in range(4))
    return _normalize(blended)


def vector_error(first, second):
    """位置と拡大の誤差（成分差の最大値）。"""
    return max(abs(first[index] - second[index]) for index in range(3))


def rotation_error(first, second):
    """回転の誤差（内積の絶対値を 1 から引いたもの）。"""
    return 1.0 - abs(_dot(first, second))


def _reproducible(keys, start, end, interpolate, error_of, tolerance):
    """start と end のキーの間の元のサンプル全部が、両端の補間で再現できるか。"""
    first_time, first_value = keys[start]
    last_time, last_value = keys[end]
    for time, value in keys[start + 1:end]:
        weight = (time - first_time) / (last_time - first_time)
        if error_of(interpolate(first_value, last_value, weight), value) > tolerance:
            return False
    return True


def _dot(first, second):
    """四元数の内積。"""
    return sum(first[index] * second[index] for index in range(4))


def _normalize(quaternion):
    """四元数を正規化する（gsQuaternionNormalize と同じ。長さ 0 はそのまま）。"""
    squared = sum(component * component for component in quaternion)
    if squared <= 0.0:
        return quaternion
    scale = squared ** -0.5
    return tuple(component * scale for component in quaternion)
