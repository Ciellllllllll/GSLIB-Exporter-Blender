"""面グループを描画順に並べ替え、マテリアル単位で結合する。

GSLIB は面グループの StartIndices からインデックスを切り出すので、
並べ替えを先に決めてからインデックスを並べる。並べ替えは安定ソートで、
描画順が同じ要素の前後関係を変えない。
"""

from .mesh import FaceGroup

# 描画順。不透明 → カットオフ → 半透明
CATEGORY_OPAQUE = 0
CATEGORY_CUTOFF = 1
CATEGORY_TRANSPARENT = 2


def merge_and_sort(face_groups, indices, categories):
    """面グループを描画順に並べ替えて結合し、インデックスを作り直す。

    face_groups はマテリアル番号のRunごとに作られた元のグループ、
    categories はマテリアル番号ごとの描画順（0/1/2）。
    (新しい面グループ, 新しいインデックス) を返す。
    """
    # 各マテリアルが最初に現れた位置（同じ描画順の中での並びを保つ）
    first_seen = {}
    for position, group in enumerate(face_groups):
        if group.material_no not in first_seen:
            first_seen[group.material_no] = position

    # 描画順 → マテリアルの初出順 → 元の並び（開始位置）でソート
    sorted_groups = sorted(
        face_groups,
        key=lambda group: (categories[group.material_no],
                           first_seen[group.material_no],
                           group.start_indices))

    new_indices = []
    new_groups = []
    current = None
    for group in sorted_groups:
        piece = indices[group.start_indices:group.start_indices + group.num_indices]
        if current is not None and current.material_no == group.material_no:
            current.num_indices += group.num_indices
        else:
            current = FaceGroup(group.material_no, len(new_indices), group.num_indices)
            new_groups.append(current)
        new_indices.extend(piece)

    return new_groups, new_indices
