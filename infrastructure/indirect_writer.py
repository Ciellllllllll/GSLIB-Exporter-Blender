"""インダイレクトメッシュの .ind を GSLIB のテキスト形式で書き出す。

GSindirect_mesh.c の gsIndirectMeshLoadFileEx が読む並び。ヘッダは 0
（LOD 情報なし）。描画命令のフラグは Scale・Rotation・Position・
BoundingSphere・IndicesRange を常に立てる（bit4 と bit5 が無いと描画されない
／カリングされる）。Lightmap と LOD は書かない。
"""

from ..domain.indirect import PARAM_FLAGS
from .format_writer import prepare_directory
from .text_writer import TextFile, format_float, format_hex


def write(path, indirect_mesh, mesh_file_name):
    """インダイレクトメッシュをテキストで書く。

    mesh_file_name は同じフォルダにあるメッシュのファイル名（拡張子付き）。
    """
    prepare_directory(path)
    with open(path, "w", encoding="ascii", newline="\n") as stream:
        text_file = TextFile(stream)

        text_file.comment("IndirectMesh")
        text_file.word(format_hex(0))
        text_file.comment("MeshFileName")
        text_file.word(mesh_file_name)
        text_file.blank()

        text_file.comment("NumCommandInfo")
        text_file.word(str(len(indirect_mesh.command_infos)))
        for command_info in indirect_mesh.command_infos:
            text_file.comment("MaterialIndex IndirectCommandIndex numIndirectCommandIndex")
            text_file.words([str(command_info.material_index), str(command_info.start),
                             str(command_info.count)])
        text_file.blank()

        text_file.comment("NumIndirectParams")
        text_file.word(str(len(indirect_mesh.instances)))
        for instance in indirect_mesh.instances:
            text_file.comment("Flag")
            text_file.word(format_hex(PARAM_FLAGS))
            text_file.comment("Scale")
            text_file.words([format_float(value) for value in instance.scale])
            text_file.comment("Rotation (degrees, x=pitch y=yaw z=roll)")
            text_file.words([format_float(value) for value in instance.rotation_degrees])
            text_file.comment("Position")
            text_file.words([format_float(value) for value in instance.position])
            text_file.comment("BoundingSphere")
            text_file.words([format_float(value) for value in instance.bounding_sphere])
            text_file.comment("IndicesRange (firstIndex count)")
            text_file.words([str(instance.first_index), str(instance.num_indices)])
            text_file.blank()
