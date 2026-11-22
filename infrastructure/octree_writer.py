"""オクツリー 1 つ分を GSLIB 形式のテキスト(.oct)に書き出す。

並びは GSoctree.c の gsOctreeLoadFile と同じ: OctreeInfo、メッシュの
ファイル名、ノードごとに bLeafNode・箱・面グループの範囲・子 8 個。
GSLIB にバイナリのオクツリーは無いので、テキストだけを書く。
"""

from ..domain import octree as octree_lib
from .format_writer import prepare_directory
from .text_writer import TextFile, format_float


def write_octree(path, mesh_file_name, octree):
    """Octree を .oct に書く。mesh_file_name は同じフォルダのメッシュのファイル名。"""
    octree_lib.validate_mesh_file_name(mesh_file_name)
    prepare_directory(path)

    with open(path, "w", encoding="ascii", newline="\n") as stream:
        text_file = TextFile(stream)

        text_file.comment("OctreeInfo")
        text_file.word("0")
        text_file.blank()

        text_file.comment("MeshFileName")
        text_file.word(mesh_file_name)
        text_file.blank()

        text_file.comment("NumNodes")
        text_file.word(str(len(octree.nodes)))
        text_file.blank()

        for number, node in enumerate(octree.nodes):
            text_file.comment(f"Node {number}")
            values = [str(0 if node.children else 1)]
            values.extend(format_float(value) for value in node.box_min)
            values.extend(format_float(value) for value in node.box_max)
            values.append(str(node.num_face_groups))
            values.append(str(node.face_group_index))
            for slot in range(8):
                child = node.children[slot] if slot < len(node.children) else None
                values.append(str(child) if child is not None else "-1")
            text_file.words(values)
        text_file.blank()
