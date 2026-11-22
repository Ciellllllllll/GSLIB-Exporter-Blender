"""インダイレクトメッシュの形状とインスタンスの組み立て。

同じメッシュデータ・同じマテリアルの並び・行列式の符号を持つモディファイア無しの
オブジェクトを 1 つの形状にまとめ、それぞれのオブジェクトのワールド行列を
GSLIB の TRS（Scale × Rotate(ZXY) × Translate。行ベクトル）に分解する。
描画命令はマテリアルの描画順（不透明 → カットオフ → 半透明）に並べる。
"""

import math

FLAG_SCALE = 1 << 0
FLAG_ROTATION = 1 << 1
FLAG_POSITION = 1 << 2
FLAG_BOUNDING_SPHERE = 1 << 4
FLAG_INDICES_RANGE = 1 << 5

# Scale・Rotation・Position・BoundingSphere・IndicesRange は常に立てる
# （bit4 が無いと境界球が半径 0 になりカリングされ、bit5 が無いと描画されない）
PARAM_FLAGS = (FLAG_SCALE | FLAG_ROTATION | FLAG_POSITION
               | FLAG_BOUNDING_SPHERE | FLAG_INDICES_RANGE)

# Blender（右手系・Z が上）→ GSLIB（右手系・Y が上）の基底変換 (x, y, z) → (x, z, -y)。
# 行列式 +1 の回転なので、ワールド行列は G · World · G⁻¹ で変換できる
_BASE_MATRIX = ((1.0, 0.0, 0.0, 0.0),
                (0.0, 0.0, 1.0, 0.0),
                (0.0, -1.0, 0.0, 0.0),
                (0.0, 0.0, 0.0, 1.0))
_BASE_INVERSE = ((1.0, 0.0, 0.0, 0.0),
                 (0.0, 0.0, -1.0, 0.0),
                 (0.0, 1.0, 0.0, 0.0),
                 (0.0, 0.0, 0.0, 1.0))

# 拡大率がこれより小さい軸があると、GSLIB が法線用の逆行列を作れない
_MIN_SCALE = 1e-12


class InstanceError(Exception):
    """TRS に分解できない変換（拡大率 0 など）。"""


class Instance:
    """描画命令 1 つ分（インスタンス × 形状の面グループ）。"""

    def __init__(self, material_no, scale, rotation_degrees, position,
                 bounding_sphere, first_index, num_indices):
        self.material_no = material_no
        self.scale = scale
        self.rotation_degrees = rotation_degrees
        self.position = position
        self.bounding_sphere = bounding_sphere
        self.first_index = first_index
        self.num_indices = num_indices


class CommandInfo:
    """同じマテリアルの描画命令の連続した範囲。"""

    def __init__(self, material_index, start, count):
        self.material_index = material_index
        self.start = start
        self.count = count


class IndirectMesh:
    """.ind に書く内容。"""

    def __init__(self, command_infos, instances):
        self.command_infos = command_infos
        self.instances = instances


def shape_bounding_sphere(vertices):
    """形状の頂点から、AABB の中心と中心から最も遠い頂点までの距離を返す。"""
    minimum = [float("inf")] * 3
    maximum = [float("-inf")] * 3
    for vertex in vertices:
        for axis in range(3):
            value = vertex[axis]
            if value < minimum[axis]:
                minimum[axis] = value
            if value > maximum[axis]:
                maximum[axis] = value

    center = tuple((minimum[axis] + maximum[axis]) / 2.0 for axis in range(3))
    radius = 0.0
    for vertex in vertices:
        distance = math.sqrt(sum((vertex[axis] - center[axis]) ** 2 for axis in range(3)))
        if distance > radius:
            radius = distance
    return center, radius


def build_instances(world_matrices, sphere, face_groups, warnings):
    """形状の球とインスタンスのワールド行列から、描画命令を作る。

    world_matrices は Blender のワールド行列（行優先の数値 4x4）のリスト、
    sphere は形状の (中心, 半径)、face_groups はメッシュ全体での面グループ。
    戻り値は Instance のリスト（インスタンス順 → 面グループ順）。
    """
    center, radius = sphere
    instances = []
    for world_matrix in world_matrices:
        scale, rotation_degrees, position, matrix = _decompose_transform(world_matrix, warnings)
        largest_scale = max(abs(scale[0]), abs(scale[1]), abs(scale[2]))
        instance_center = _multiply_point(matrix, center)
        bounding_sphere = instance_center + (radius * largest_scale,)

        for group in face_groups:
            instances.append(Instance(group.material_no, scale, rotation_degrees, position,
                                      bounding_sphere, group.start_indices, group.num_indices))
    return instances


def arrange_instances(shape_instance_lists, categories):
    """形状ごとのインスタンスを、マテリアルの描画順に 1 つのリストに並べる。

    命令はマテリアルの描画順（不透明 → カットオフ → 半透明）、同じマテリアルの
    中では形状・インスタンスの順に並べる（安定ソートで順序を保つ）。
    categories はマテリアル番号 → 描画順（0 / 1 / 2）。
    """
    instances = []
    for shape_instances in shape_instance_lists:
        instances.extend(shape_instances)
    return sorted(instances, key=lambda instance: (categories[instance.material_no],
                                                   instance.material_no))


def build_command_infos(instances):
    """同じマテリアルの描画命令の連続した範囲を作る。"""
    command_infos = []
    for position, instance in enumerate(instances):
        if command_infos and command_infos[-1].material_index == instance.material_no:
            command_infos[-1].count += 1
        else:
            command_infos.append(CommandInfo(instance.material_no, position, 1))
    return command_infos


def _decompose_transform(world_matrix, warnings):
    """Blender のワールド行列を GSLIB 用の TRS に分解する。

    M = G · World · G⁻¹ を (拡大, 回転, 位置) に分解する。行列式が負のときは
    X 軸を反転して分解し、拡大の x を負にする。回転は 'ZXY' 順のオイラー角
    （x=ピッチ、y=ヨー、z=ロール）の度。書く値から組み立て直した行列と元の
    行列の差が大きい（せん断などで TRS に表せない）ときは警告する。
    戻り値は (拡大, 回転の度, 位置, GSLIB 座標の行列)。
    """
    matrix = _multiply_matrix(_BASE_MATRIX, _multiply_matrix(_as_matrix(world_matrix), _BASE_INVERSE))
    columns = [(matrix[0][axis], matrix[1][axis], matrix[2][axis]) for axis in range(3)]

    negative = _determinant_3x3(matrix) < 0.0
    if negative:
        # 行列式が負のときは X 軸を反転してから分解し、後で拡大の x を負に戻す
        columns[0] = tuple(-value for value in columns[0])

    scale = tuple(_length(column) for column in columns)
    if min(scale) < _MIN_SCALE:
        raise InstanceError("拡大率が 0 の軸があるオブジェクトは書き出せません")

    rotation = tuple(tuple(columns[axis][row] / scale[axis] for axis in range(3)) for row in range(3))
    rotation_degrees = _rotation_to_euler_zxy_degrees(rotation)
    if negative:
        scale = (-scale[0], scale[1], scale[2])
    position = (matrix[0][3], matrix[1][3], matrix[2][3])

    if _rebuild_error(scale, rotation_degrees, matrix) > 1e-4:
        warnings.append("変換にせん断が含まれるため、拡大・回転・位置だけで置いた "
                        "インスタンスの形がずれます")
    return scale, rotation_degrees, position, matrix


def _as_matrix(values):
    """行優先の 4x4 の数値の並びをタプルのタプルにする。"""
    return tuple(tuple(float(value) for value in row) for row in values)


def _multiply_matrix(first, second):
    """4x4 の行列同士の積（列ベクトル形式）。"""
    return tuple(tuple(sum(first[row][index] * second[index][column] for index in range(4))
                       for column in range(4)) for row in range(4))


def _multiply_point(matrix, point):
    """4x4 の行列で 3 次元の点を変換する（列ベクトル形式）。"""
    return tuple(matrix[row][0] * point[0] + matrix[row][1] * point[1]
                 + matrix[row][2] * point[2] + matrix[row][3] for row in range(3))


def _determinant_3x3(matrix):
    """左上 3x3 の行列式。"""
    return (matrix[0][0] * (matrix[1][1] * matrix[2][2] - matrix[1][2] * matrix[2][1])
            + matrix[0][1] * (matrix[1][2] * matrix[2][0] - matrix[1][0] * matrix[2][2])
            + matrix[0][2] * (matrix[1][0] * matrix[2][1] - matrix[1][1] * matrix[2][0]))


def _length(vector):
    """3 次元ベクトルの長さ。"""
    return math.sqrt(vector[0] * vector[0] + vector[1] * vector[1] + vector[2] * vector[2])


def _rotation_to_euler_zxy_degrees(rotation):
    """列ベクトル形式の回転行列 R = Ry·Rx·Rz を ('ZXY' 順の) 度のオイラー角にする。"""
    pitch = math.asin(_clamp(-rotation[1][2], -1.0, 1.0))
    if abs(rotation[1][2]) < 1.0 - 1e-9:
        yaw = math.atan2(rotation[0][2], rotation[2][2])
        roll = math.atan2(rotation[1][0], rotation[1][1])
    else:
        # ジンバルロック（x = ±90°）。y を 0 にして z を残りの成分から求める
        yaw = 0.0
        roll = math.atan2(-rotation[0][1], rotation[0][0])
    return tuple(math.degrees(angle) for angle in (pitch, yaw, roll))


def _rebuild_error(scale, rotation_degrees, matrix):
    """書く値から GSLIB と同じ方法で組み立てた行列と、元の行列の差の最大値。"""
    pitch, yaw, roll = (math.radians(angle) for angle in rotation_degrees)
    rotation = _multiply_matrix_3x3(_rotation_y(yaw),
                                    _multiply_matrix_3x3(_rotation_x(pitch), _rotation_z(roll)))
    largest = 0.0
    for row in range(3):
        for column in range(3):
            value = rotation[row][column] * scale[column]
            largest = max(largest, abs(value - matrix[row][column]))
    return largest


def _rotation_x(angle):
    """x 軸まわりの回転（列ベクトル形式の 3x3）。"""
    cosine = math.cos(angle)
    sine = math.sin(angle)
    return ((1.0, 0.0, 0.0), (0.0, cosine, -sine), (0.0, sine, cosine))


def _rotation_y(angle):
    """y 軸まわりの回転（列ベクトル形式の 3x3）。"""
    cosine = math.cos(angle)
    sine = math.sin(angle)
    return ((cosine, 0.0, sine), (0.0, 1.0, 0.0), (-sine, 0.0, cosine))


def _rotation_z(angle):
    """z 軸まわりの回転（列ベクトル形式の 3x3）。"""
    cosine = math.cos(angle)
    sine = math.sin(angle)
    return ((cosine, -sine, 0.0), (sine, cosine, 0.0), (0.0, 0.0, 1.0))


def _multiply_matrix_3x3(first, second):
    """3x3 の行列同士の積（列ベクトル形式）。"""
    return tuple(tuple(sum(first[row][index] * second[index][column] for index in range(3))
                       for column in range(3)) for row in range(3))


def _clamp(value, minimum, maximum):
    """値を範囲に収める。"""
    return max(minimum, min(maximum, value))
