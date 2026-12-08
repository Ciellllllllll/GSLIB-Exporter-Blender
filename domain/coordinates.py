"""Blender（右手系・Z が上）から GSLIB（右手系・Y が上）への座標変換。

向きは Blender の FBX を Unity に取り込んで元の Exporter で書き出したときと同じにする。
ステージ（静的メッシュ・オクツリー・インダイレクト・補助ライト）は GSLIB(x, y, z) = Blender(-x, z, y)、
キャラクター（スキンメッシュとスケルトン）は GSLIB(x, y, z) = Blender(x, z, -y)。
どちらも行列式 +1 の回転で、互いに Y 軸まわりに 180 度違う。
位置と接線はワールド行列そのもの、法線はワールド行列の逆転置で変換してから、
この軸の入れ替えを適用する。
"""

DEGENERATE_LIMIT = 0.0005


def to_gslib(x, y, z):
    """1点を Blender 座標からステージの GSLIB 座標へ変換する（Blender の -Y が GSLIB の -Z）。"""
    return (-x, z, y)


def to_gslib_character(x, y, z):
    """1点を Blender 座標からキャラクターの GSLIB 座標へ変換する（Blender の -Y が GSLIB の +Z）。"""
    return (x, z, -y)


def normal_matrix(world_matrix):
    """ワールド行列の左上 3x3 の逆転置行列を返す（法線の変換に使う）。

    world_matrix は 4x4 で world_matrix[行][列] で参照できるもの
    （mathutils.Matrix、numpy の 2 次元配列、リストのリストのどれでもよい）。
    逆行列が作れない（寸法 0 の）行列のときは None を返す。
    """
    # 余因子行列（これを行列式で割ったものがそのまま逆転置行列になる）
    cofactor_00 = world_matrix[1][1] * world_matrix[2][2] - world_matrix[1][2] * world_matrix[2][1]
    cofactor_01 = world_matrix[1][2] * world_matrix[2][0] - world_matrix[1][0] * world_matrix[2][2]
    cofactor_02 = world_matrix[1][0] * world_matrix[2][1] - world_matrix[1][1] * world_matrix[2][0]
    cofactor_10 = world_matrix[2][1] * world_matrix[0][2] - world_matrix[2][2] * world_matrix[0][1]
    cofactor_11 = world_matrix[2][2] * world_matrix[0][0] - world_matrix[2][0] * world_matrix[0][2]
    cofactor_12 = world_matrix[2][0] * world_matrix[0][1] - world_matrix[2][1] * world_matrix[0][0]
    cofactor_20 = world_matrix[0][1] * world_matrix[1][2] - world_matrix[0][2] * world_matrix[1][1]
    cofactor_21 = world_matrix[0][2] * world_matrix[1][0] - world_matrix[0][0] * world_matrix[1][2]
    cofactor_22 = world_matrix[0][0] * world_matrix[1][1] - world_matrix[0][1] * world_matrix[1][0]

    determinant = (world_matrix[0][0] * cofactor_00 + world_matrix[0][1] * cofactor_01
                   + world_matrix[0][2] * cofactor_02)
    if abs(determinant) < 1e-12:
        return None

    inverse_determinant = 1.0 / determinant
    return ((cofactor_00 * inverse_determinant,
             cofactor_01 * inverse_determinant,
             cofactor_02 * inverse_determinant),
            (cofactor_10 * inverse_determinant,
             cofactor_11 * inverse_determinant,
             cofactor_12 * inverse_determinant),
            (cofactor_20 * inverse_determinant,
             cofactor_21 * inverse_determinant,
             cofactor_22 * inverse_determinant))


def _cross(first, second):
    """3 次元ベクトルの外積。"""
    return (first[1] * second[2] - first[2] * second[1],
            first[2] * second[0] - first[0] * second[2],
            first[0] * second[1] - first[1] * second[0])


def _length_squared(vector):
    """3 次元ベクトルの長さの 2 乗。"""
    return vector[0] * vector[0] + vector[1] * vector[1] + vector[2] * vector[2]


def _normalize(vector):
    """3 次元ベクトルを正規化する。長さ 0 のときはそのまま返す。"""
    length_squared = _length_squared(vector)
    if length_squared < 1e-20:
        return vector
    scale = length_squared ** -0.5
    return (vector[0] * scale, vector[1] * scale, vector[2] * scale)


def binormal(normal, tangent, sign):
    """従法線 = sign × cross(N, T)。GSLIB 空間に変換済みの法線と接線から作る。"""
    crossed = _cross(normal, tangent)
    return _normalize((crossed[0] * sign, crossed[1] * sign, crossed[2] * sign))


def degenerate_frame(normal):
    """接線が使えない（UV が無い、長さがほぼ 0）とき、法線だけから接線と従法線を作る。

    GSLIB 空間の正規化済み法線を渡す。(接線, 従法線) を返す。
    このフレームは従法線が cross(N, T) の逆向き（sign = -1）になる。
    """
    tangent = _cross(normal, (0.0, 1.0, 0.0))
    if _length_squared(tangent) < DEGENERATE_LIMIT:
        tangent = _cross(normal, (0.0, 0.0, -1.0))
    binormal_vector = _normalize(_cross(tangent, normal))
    tangent = _normalize(_cross(normal, binormal_vector))
    return tangent, binormal_vector
