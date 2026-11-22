"""スケルトン 1 つ分を GSLIB 形式のテキスト(.skl)とバイナリ(.sklb)に書き出す。

メッシュの format_writer と同じく、並びの規則（numBones、ボーンごとの
BoneID・ParentBoneID・ParentBoneOffset・matBoneOffset）を 1 か所で守り、
テキストとバイナリの書き出し関数を並べる。バイナリだけボーン名を 64 バイト
固定長で書き、テキストはコメントで名前を書く（GSLIB は自動で Bone%u を付ける）。
"""

from .binary_writer import BinaryFile
from .format_writer import prepare_directory
from .text_writer import TextFile, format_float


def write_skeleton(path, skeleton, binary):
    """拡張子に合わせてテキストかバイナリで書く。"""
    if binary:
        write_binary(path, skeleton)
    else:
        write_text(path, skeleton)


def write_text(path, skeleton):
    """テキスト形式(.skl)で書く。"""
    prepare_directory(path)
    with open(path, "w", encoding="ascii", newline="\n") as stream:
        text_file = TextFile(stream)
        text_file.comment("numBones")
        text_file.word(str(skeleton.num_bones))
        text_file.blank()

        for bone in skeleton.bones:
            text_file.comment(f"Bone {bone.bone_id} ({_name_comment(bone)})")
            text_file.comment("BoneID ParentBoneID")
            text_file.words([str(bone.bone_id), str(bone.parent_id)])
            text_file.comment("ParentBoneOffset")
            text_file.words([format_float(value) for value in bone.parent_offset])
            text_file.comment("matBoneOffset")
            _write_matrix_rows(text_file, bone.bone_offset)
            text_file.blank()


def write_binary(path, skeleton):
    """バイナリ形式(.sklb)で書く。"""
    prepare_directory(path)
    with open(path, "wb") as stream:
        binary_file = BinaryFile(stream)
        binary_file.uint(skeleton.num_bones)
        for bone in skeleton.bones:
            binary_file.name64(bone.output_name)
            binary_file.uint(bone.bone_id)
            binary_file.int(bone.parent_id)
            for value in bone.parent_offset:
                binary_file.float(value)
            for value in bone.bone_offset:
                binary_file.float(value)


def _name_comment(bone):
    """コメントに書く名前（テキストは ASCII しか書けないので正規化後の名前）。"""
    if bone.original_name is None:
        return "dummy"
    return bone.output_name


def _write_matrix_rows(text_file, values):
    """matBoneOffset を 1 行 4 個で書く。"""
    for row in range(4):
        text_file.words([format_float(value) for value in values[row * 4:(row + 1) * 4]])
