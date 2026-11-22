"""補助ライトの値の換算。

GSLIB のシェーダーは `色 × NdL × π × smoothstep(range, 0, 距離)` を拡散に足す。
Blender のポイントライトは距離 d で放射照度 P / (4π d²) を与え、拡散の出力は
albedo × E / π。距離 1m で一致するように、色を
`ライトの色（線形） × 明るさ / (4π²)` にする。明るさは energy × 2^exposure。
GSLIB は逆二乗で減らないので、1m 以外の距離では一致しない。
"""

import math

# ライトのタイプ（GSaux_light.c が読む値）
TYPE_POINT = 1
TYPE_SPOT = 2

# GSLIB はこの数を越えるライトを切り捨てる（GSaux_light.c の GS_AUX_LIGHT_MAX）
MAX_AUX_LIGHTS = 1024

# ライトのしきい値。0 のままだと影響範囲が無限大になるので下限を置く
_MIN_LIGHT_THRESHOLD = 1e-4

# smoothstep は cos(inner) > cos(outer) でないと未定義になる。spot_blend が 0
# のときも内側の角を少しだけ狭めて、定義された式にする
_MIN_INNER_GAP = 1e-4

# スポットの外側の角の下限（度）。0 にすると cos(inner) の補正が 1 を越える
_MIN_OUTER_DEGREES = 0.01


class AuxLight:
    """補助ライト 1 つ分（.txt に書く値）。方向はスポットだけが持つ。"""

    def __init__(self, kind, color, position, light_range, culling,
                 direction=None, outer_angle=None, inner_angle=None):
        self.kind = kind
        self.color = color
        self.position = position
        self.light_range = light_range
        self.culling = culling
        self.direction = direction
        self.outer_angle = outer_angle
        self.inner_angle = inner_angle


def convert_light(source, light_threshold, warnings):
    """Blender のライトの値を補助ライト 1 つの値に換算する。

    source は blender 層が集めたライトの値（GSLIB 座標に変換済みの数値）。
    light_threshold は EEVEE の light_threshold。警告は warnings に足す。
    """
    if source.use_temperature:
        warnings.append(f"{source.name}: 色温度は反映されません（ライトの色だけを使います）")

    rgb = tuple(component * source.brightness / (4.0 * math.pi ** 2)
                for component in source.color_linear)
    color = rgb + (1.0,)

    if source.use_custom_distance:
        light_range = source.cutoff_distance
    else:
        # EEVEE と同じ明るさの下限で影響範囲を決める（距離 1m の明るさが max(rgb)）。
        # エネルギーが負のライトは明るさが 0 にしかならないので、範囲は 0 にして警告する
        threshold = max(light_threshold, _MIN_LIGHT_THRESHOLD)
        light_range = math.sqrt(max(0.0, max(rgb)) / threshold)
        if max(rgb) < 0.0:
            warnings.append(f"{source.name}: エネルギーが負のライトは影響範囲を決められないため、"
                            "範囲 0 で書きます")

    if source.kind == "SPOT":
        outer_angle, inner_angle = _spot_angles(source.spot_size, source.spot_blend)
        return AuxLight(TYPE_SPOT, color, source.position, light_range, light_range,
                        source.direction, outer_angle, inner_angle)
    return AuxLight(TYPE_POINT, color, source.position, light_range, light_range)


def _spot_angles(spot_size, spot_blend):
    """スポットの外側と内側の角（度）。どちらも中心軸からの半角。"""
    outer_angle = max(math.degrees(spot_size / 2.0), _MIN_OUTER_DEGREES)
    cos_outer = math.cos(math.radians(outer_angle))
    cos_inner = cos_outer + (1.0 - cos_outer) * spot_blend
    cos_inner = min(max(cos_inner, cos_outer + _MIN_INNER_GAP), 1.0)
    return outer_angle, math.degrees(math.acos(cos_inner))
