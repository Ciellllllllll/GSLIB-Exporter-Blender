"""描画用・衝突用オクツリーの分割と、面グループの並べ直し。

三角形は重心で 1 つの葉にだけ入る（重複させない）。分割はノードの中身の箱の
中心で行い、ファイルに書くノードの箱は中身（子孫の三角形）にぴったり合う
AABB なので、三角形が箱からはみ出さず、衝突判定で漏れない。面グループは葉
だけが持ち、葉の中ではキーごとにまとめてキーの順に並べる。メッシュ全体の
面グループは葉の順に連結するので、各葉の面グループのインデックス範囲は
連続になる。
"""

from . import mesh
from . import naming

# 葉あたりの三角形数と深さの上限（UI には出さない）
MAX_TRIANGLES_DRAW = 4096
MAX_DEPTH_DRAW = 6
MAX_TRIANGLES_COLLISION = 64
MAX_DEPTH_COLLISION = 10


class OctreeNode:
    """オクツリーのノード 1 つ。番号は配列の位置（根が 0、深さ優先）。"""

    def __init__(self, box_min, box_max):
        self.box_min = box_min
        self.box_max = box_max
        self.children = ()          # 子の番号 8 個。無い所は None（葉は空タプル）
        self.face_group_index = 0   # 葉の最初の面グループの番号（メッシュ全体での）
        self.num_face_groups = 0    # 葉が持つ面グループの数


class Octree:
    """ノードの配列と、並べ直した三角形の順番。"""

    def __init__(self, nodes, triangle_order, face_groups):
        self.nodes = nodes
        self.triangle_order = triangle_order  # 並べ直した後の三角形番号（葉の順）
        self.face_groups = face_groups        # (グループのキー, 先頭の三角形, 三角形数)


def build(triangles, group_keys, max_triangles, max_depth):
    """三角形を分けてオクツリーを作り、面グループを並べ直す。

    triangles は三角形ごとに 3 頂点の位置 ((x,y,z), (x,y,z), (x,y,z))、
    group_keys は三角形ごとの面グループのキー（比較できる値。同じキーの
    三角形を 1 つの面グループにまとめ、葉の中ではキーの順に並べる）。
    """
    if not triangles:
        raise mesh.ValidationError("オクツリーに入れる三角形が 1 つもありません")

    box = _box_of(triangles, range(len(triangles)))
    root = _TreeNode(box[0], box[1], list(range(len(triangles))))
    _split(root, triangles, max_triangles, max_depth, 0)

    triangle_order = []
    face_groups = []
    nodes = _flatten(root, triangle_order, face_groups, group_keys)
    return Octree(nodes, triangle_order, face_groups)


def validate_mesh_file_name(name):
    """.oct に書くメッシュのファイル名を確かめる（gfile.c の 1 語の規則）。"""
    problem = naming.check_file_name(name)
    if problem:
        raise mesh.ValidationError(problem)


class _TreeNode:
    """分割の途中で使うノード。中身（子孫の三角形）の箱と三角形の番号を持つ。"""

    def __init__(self, box_min, box_max, triangle_numbers):
        self.box_min = box_min
        self.box_max = box_max
        self.triangle_numbers = triangle_numbers
        self.children = ()


def _split(node, triangles, max_triangles, max_depth, depth):
    """三角形数か深さの上限に達するまで、中身の箱の中心で 8 分割する。"""
    if len(node.triangle_numbers) <= max_triangles or depth >= max_depth:
        return

    center = tuple((node.box_min[axis] + node.box_max[axis]) / 2.0 for axis in range(3))
    octants = [[] for _ in range(8)]
    for triangle_number in node.triangle_numbers:
        octants[_octant_of(triangles[triangle_number], center)].append(triangle_number)

    if sum(1 for octant in octants if octant) <= 1:
        # 全部の重心が 1 つの子に集まり分けられないので、この場で葉にする
        return

    children = []
    for members in octants:
        if not members:
            children.append(None)
            continue
        child_box = _box_of(triangles, members)
        child = _TreeNode(child_box[0], child_box[1], members)
        _split(child, triangles, max_triangles, max_depth, depth + 1)
        children.append(child)

    node.children = tuple(children)
    node.triangle_numbers = []


def _octant_of(triangle, center):
    """三角形の重心が入る 8 分割の 1 つ（0〜7）を返す。"""
    position = tuple((triangle[0][axis] + triangle[1][axis] + triangle[2][axis]) / 3.0
                     for axis in range(3))
    return ((1 if position[0] > center[0] else 0)
            | (2 if position[1] > center[1] else 0)
            | (4 if position[2] > center[2] else 0))


def _box_of(triangles, triangle_numbers):
    """三角形の頂点を全部含む AABB（ファイルに書くノードの箱）。"""
    minimum = [None] * 3
    maximum = [None] * 3
    for triangle_number in triangle_numbers:
        for corner in triangles[triangle_number]:
            for axis in range(3):
                value = corner[axis]
                if minimum[axis] is None or value < minimum[axis]:
                    minimum[axis] = value
                if maximum[axis] is None or value > maximum[axis]:
                    maximum[axis] = value
    return tuple(minimum), tuple(maximum)


def _flatten(root, triangle_order, face_groups, group_keys):
    """木を深さ優先でたどり、番号を付けて葉の面グループを並べる。"""
    order = []
    stack = [root]
    while stack:
        node = stack.pop()
        order.append(node)
        stack.extend(reversed([child for child in node.children if child is not None]))

    numbers = {node: number for number, node in enumerate(order)}
    nodes = []
    for node in order:
        final = OctreeNode(node.box_min, node.box_max)
        if node.children:
            final.children = tuple(numbers[child] if child is not None else None
                                   for child in node.children)
        else:
            # 葉: キーごとに三角形をまとめ、キーの順に並べる
            grouped = {}
            for triangle_number in node.triangle_numbers:
                grouped.setdefault(group_keys[triangle_number], []).append(triangle_number)
            final.face_group_index = len(face_groups)
            for key in sorted(grouped):
                members = grouped[key]
                face_groups.append((key, len(triangle_order), len(members)))
                triangle_order.extend(members)
            final.num_face_groups = len(grouped)
        nodes.append(final)
    return nodes
