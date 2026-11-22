"""書き出しの手順と外側（Blender・ファイル）をつなぐデータの定義。

application の手順は domain だけに依存する。メッシュの書き込み（write_mesh）、
オクツリーの書き込み（write_octree）、スケルトンの書き込み（write_skeleton）、
アニメーションの書き込み（write_animation）、.ind の書き込み（write_indirect）、
補助ライトの一覧の書き込み（write_aux_lights）、テクスチャの書き込み
（write_textures）、古いファイルの検出（exists）、画像のピクセルの読み取り
（read_pixels）は、blender 層が infrastructure と合わせて実装して渡す
（blender/operators.py の Writers）。
- SceneData は blender/scene_reader.py が作る。頂点・三角形・マテリアルの元データを持つ。
"""

from dataclasses import dataclass


@dataclass
class TexturePlanEntry:
    """テクスチャ 1 枚を書き出すための計画。画像の名前だけを持ち、ピクセルは後で埋める。

    内容（用途と元画像と合成に使う値の組）が同じ書き出しだが 1 つにまとまり、
    その内容の file_name が決まっている。
    """

    file_name: str
    kind: str                       # "diffuse" / "emissive" / "normal" / "specular"
    source_image: object = None     # diffuse / emissive / normal の元画像の名前（diffuse は無いこともある）
    alpha_image: object = None      # diffuse に合成するアルファ元画像の名前
    metallic_image: object = None   # specular のメタリック元画像の名前（無ければ scalar を使う）
    roughness_image: object = None  # specular のラフネス元画像の名前
    metallic: float = 0.0
    roughness: float = 0.0


@dataclass
class TextureRequest:
    """ピクセルが用意できたテクスチャ 1 枚の書き出し要求。

    pixels と alpha は (高さ, 幅, 4) の numpy float32 か None で、行は
    Blender と同じ下から上。metallic / roughness は numpy 配列または float
    （specular だけ使う）。is_float は元画像が float 画像かどうか。
    """

    file_name: str
    kind: str
    pixels: object = None
    alpha: object = None
    metallic: object = None
    roughness: object = None
    is_float: bool = False


@dataclass
class ExportOutcome:
    """書き出しの結果。"""

    mesh_path: str
    texture_paths: list
    warnings: list
    skeleton_path: str = None     # スキンメッシュの書き出しで .sklb/.skl を書いたとき
    animation_path: str = None    # スキンメッシュの書き出しで .anmb/.anm を書いたとき
    octree_path: str = None       # オクツリーの書き出しで .oct を書いたとき
    indirect_path: str = None     # インダイレクトの書き出しで .ind を書いたとき
