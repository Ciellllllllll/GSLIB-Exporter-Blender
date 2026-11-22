"""GSLIB のテクスチャ配置とピクセル値の規則。

pixels は numpy の float32 配列 (高さ, 幅, 4)。
行は Blender の画像と同じ「下から上」の順で、書き込み層もこの順を前提にする。
"""

import numpy as np


def as_pixels(pixels):
    """(高さ, 幅, 4) の float32 配列として検査して返す。"""
    array = np.asarray(pixels, dtype=np.float32)
    if array.ndim != 3 or array.shape[2] != 4:
        raise ValueError(f"pixels は (高さ, 幅, 4) であること。実際: {array.shape}")
    if array.shape[0] < 1 or array.shape[1] < 1:
        raise ValueError(f"pixels の高さと幅は 1 以上。実際: {array.shape}")
    return array


def quantize_rgba8(pixels):
    """0〜1 にクランプして 0〜255 に四捨五入した uint8 (高さ, 幅, 4) を返す。"""
    values = np.nan_to_num(pixels, nan=0.0, posinf=1.0, neginf=0.0)
    values = np.clip(values, 0.0, 1.0)

    return np.floor(values * 255.0 + 0.5).astype(np.uint8)


def pack_normal_dxt5nm(pixels):
    """法線画像を、GSLIB 標準シェーダーが読める配置に詰め直す。

    GSLIB の法線展開は 2 通りある (GSstandard_mesh_shader.h):
    DXT5nm は xy = 色.wy * 2 - 1、BC5 は x *= w の後に xy = xy * 2 - 1。
    R を 1.0 にしておくと、どちらの展開でも x = A * 2 - 1 で一致する。
    そこで A=X、G=Y、R=B=1.0 にする。Blender の法線画像は R=X、G=Y、
    B=Z の OpenGL 形式なので、X は入力の R から取る。入力の配列は書き換えない。
    """
    packed = as_pixels(pixels).copy()
    packed[..., 3] = packed[..., 0]
    packed[..., 0] = 1.0
    packed[..., 2] = 1.0

    return packed


def combine_diffuse(base, alpha):
    """Diffuse テクスチャを 1 枚に合成する。

    RGB は base 画像（無ければ白 1,1,1）。A は alpha 画像があればその値、
    無ければ base 画像自身のアルファ、それも無ければ 1。
    base と alpha は (高さ, 幅, 4) か None。大きさが違うときは大きい方に
    最近傍で合わせる。入力の配列は書き換えない。
    """
    base_array = None if base is None else as_pixels(base)
    alpha_array = None if alpha is None else as_pixels(alpha)
    if base_array is None and alpha_array is None:
        raise ValueError("合成する画像がどちらもありません")

    height, width = _pair_size(base_array, alpha_array)

    combined = np.empty((height, width, 4), dtype=np.float32)
    if base_array is None:
        combined[..., :3] = 1.0
    else:
        combined[..., :3] = _stretched(base_array[..., :3], height, width)
    if alpha_array is not None:
        combined[..., 3] = _stretched(alpha_array[..., 3], height, width)
    elif base_array is not None:
        combined[..., 3] = _stretched(base_array[..., 3], height, width)
    else:
        combined[..., 3] = 1.0

    return combined


def linear_rgb_to_srgb(pixels):
    """float 画像のリニアの RGB を sRGB の値に変換する（A はそのまま）。

    GSLIB の標準シェーダーは Diffuse・Emissive とカラーテクスチャを sRGB として
    受け取り 2.2 乗で戻す。float 画像 (EXR など) の値はリニアなので、
    書く前に 1/2.2 乗しておく。8bit 画像の値はすでに sRGB なので変換しない。
    """
    array = as_pixels(pixels).copy()
    # 負は 0、NaN も 0 にしてから 1/2.2 乗する（べき乗の警告と NaN の混入を防ぐ）
    rgb = np.nan_to_num(np.clip(array[..., :3], 0.0, None), nan=0.0)
    array[..., :3] = (rgb ** (1.0 / 2.2)).astype(np.float32)

    return array


def pack_metallic_smoothness(metallic, roughness):
    """メタリックとラフネスを、SpecularTexture 用の 1 枚に合成する。

    GSLIB 標準シェーダーは r=メタリック、a=スムースネスで読むので、
    出力は R=G=B=メタリック、A=1-ラフネス。
    metallic と roughness は、(高さ, 幅, 4) の配列 (R チャンネルを使う) か、数値。
    """
    metal = _red_channel_or_scalar(metallic)
    smooth = _red_channel_or_scalar(roughness)
    height, width = _resolve_size(metal, smooth)

    metal_field = _to_field(metal, height, width)
    smooth_field = _to_field(smooth, height, width)

    packed = np.empty((height, width, 4), dtype=np.float32)
    packed[..., 0] = metal_field
    packed[..., 1] = metal_field
    packed[..., 2] = metal_field
    packed[..., 3] = 1.0 - smooth_field

    return packed


def _red_channel_or_scalar(value):
    """配列なら R チャンネル (高さ, 幅) を、数値ならその値を返す。"""
    if np.ndim(value) == 0:
        return float(value)

    array = np.asarray(value, dtype=np.float32)
    if array.ndim != 3 or array.shape[2] != 4:
        raise ValueError(f"テクスチャは (高さ, 幅, 4) か数値であること。実際: {array.shape}")
    return array[..., 0]


def _resolve_size(first, second):
    """両方とも数値なら (1, 1)。配列があれば、ピクセル数の大きい方の (高さ, 幅) を返す。"""
    if np.ndim(first) == 0 and np.ndim(second) == 0:
        return 1, 1
    if np.ndim(second) == 0:
        return first.shape[0], first.shape[1]
    if np.ndim(first) == 0:
        return second.shape[0], second.shape[1]
    if first.shape[0] * first.shape[1] >= second.shape[0] * second.shape[1]:
        return first.shape[0], first.shape[1]
    return second.shape[0], second.shape[1]


def _pair_size(first, second):
    """None を許す 2 つの配列から、ピクセル数の大きい方の (高さ, 幅) を返す。"""
    shapes = [array.shape[:2] for array in (first, second) if array is not None]
    if not shapes:
        raise ValueError("大きさの基準になる配列がありません")
    if len(shapes) == 1:
        return shapes[0]
    first_shape, second_shape = shapes
    if first_shape[0] * first_shape[1] >= second_shape[0] * second_shape[1]:
        return first_shape
    return second_shape


def _stretched(channels, height, width):
    """(高さ, 幅) のチャンネル配列を指定の大きさに最近傍で合わせる。"""
    source_height, source_width = channels.shape[:2]
    if (source_height, source_width) == (height, width):
        return channels
    rows = np.arange(height) * source_height // height
    cols = np.arange(width) * source_width // width

    return np.asarray(channels[rows][:, cols], dtype=np.float32)


def _to_field(value, height, width):
    """数値か (高さ, 幅) の配列を、指定の大きさの (高さ, 幅) に揃える。

    大きさが違う配列は最近傍で合わせる。
    """
    if np.ndim(value) == 0:
        return np.full((height, width), value, dtype=np.float32)
    if value.shape == (height, width):
        return value

    rows = np.arange(height) * value.shape[0] // height
    cols = np.arange(width) * value.shape[1] // width

    return np.asarray(value[rows][:, cols], dtype=np.float32)
