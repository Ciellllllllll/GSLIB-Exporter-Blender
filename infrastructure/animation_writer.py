"""アニメーションを GSLIB 形式のテキスト(.anm)とバイナリ(.anmb)に書き出す。

スケルトンの skeleton_writer と同じく、テキストとバイナリの書き出し関数を
並べる。1 つのアニメーションはボーンごとのキーフレーム（KeyFrameInfo と、
拡大・回転・位置のキー。マトリクスキーは常に 0 個）で、バイナリだけボーン名を
64 バイト固定長で書き、テキストはコメントでアクション名とボーン名を書く。
"""

from ..domain import naming
from .binary_writer import BinaryFile
from .format_writer import prepare_directory
from .text_writer import TextFile, format_float, format_hex

# マトリクスキーは現在使わないので常に 0 を書く
_NUM_MATRIX_KEYS = 0


def write_animation(path, animations, bone_names, binary):
    """拡張子に合わせてテキストかバイナリで書く。bone_names はボーン順の出力名。"""
    if binary:
        write_binary(path, animations, bone_names)
    else:
        write_text(path, animations, bone_names)


def write_text(path, animations, bone_names):
    """テキスト形式(.anm)で書く。"""
    prepare_directory(path)
    with open(path, "w", encoding="ascii", newline="\n") as stream:
        text_file = TextFile(stream)
        text_file.comment("numAnimations")
        text_file.word(str(len(animations)))
        text_file.blank()

        for animation_no, animation in enumerate(animations):
            # テキストは ASCII しか書けないので、名前は正規化してコメントに書く
            text_file.comment(f"Animation {animation_no} ({naming.sanitize(animation.name)})")
            text_file.comment("numBoneFrames")
            text_file.word(str(len(animation.bone_frames)))
            text_file.blank()
            for bone_no, frame in enumerate(animation.bone_frames):
                text_file.comment(f"Bone {bone_no} ({bone_names[bone_no]})")
                _write_bone_frame_text(text_file, frame)


def write_binary(path, animations, bone_names):
    """バイナリ形式(.anmb)で書く。"""
    prepare_directory(path)
    with open(path, "wb") as stream:
        binary_file = BinaryFile(stream)
        binary_file.uint(len(animations))
        for animation in animations:
            binary_file.uint(len(animation.bone_frames))
            for bone_no, frame in enumerate(animation.bone_frames):
                binary_file.name64(bone_names[bone_no])
                _write_bone_frame_binary(binary_file, frame)


def _write_bone_frame_text(text_file, frame):
    """ボーン 1 本分のキーをテキストで書く。"""
    text_file.comment("KeyFrameInfo")
    text_file.word(format_hex(frame.key_frame_info))
    text_file.comment("ScaleKeys RotateKeys PositionKeys MatrixKeys")
    text_file.words([str(len(frame.scale_keys)), str(len(frame.rotate_keys)),
                     str(len(frame.position_keys)), str(_NUM_MATRIX_KEYS)])
    _write_keys_text(text_file, frame.scale_keys)
    _write_keys_text(text_file, frame.rotate_keys)
    _write_keys_text(text_file, frame.position_keys)
    text_file.blank()


def _write_keys_text(text_file, keys):
    """キーの並びを 1 キー 1 行（時刻と値）で書く。"""
    for time, value in keys:
        text_file.words([str(time)] + [format_float(component) for component in value])


def _write_bone_frame_binary(binary_file, frame):
    """ボーン 1 本分のキーをバイナリで書く。"""
    binary_file.uint(frame.key_frame_info)
    binary_file.uint(len(frame.scale_keys))
    binary_file.uint(len(frame.rotate_keys))
    binary_file.uint(len(frame.position_keys))
    binary_file.uint(_NUM_MATRIX_KEYS)
    _write_keys_binary(binary_file, frame.scale_keys)
    _write_keys_binary(binary_file, frame.rotate_keys)
    _write_keys_binary(binary_file, frame.position_keys)


def _write_keys_binary(binary_file, keys):
    """キーの並びをバイナリで書く。"""
    for time, value in keys:
        binary_file.uint(time)
        for component in value:
            binary_file.float(component)
