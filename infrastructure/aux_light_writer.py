"""補助ライトの一覧を GSLIB のテキスト形式で書き出す。

GSaux_light.c の gsLoadAuxLight が読む並び。ライトが 0 個でも数の 0 を書く
（ライトが無いと分からない空のファイルは、GSLIB がライト数を読めない）。
GSLIB は渡されたファイル名をそのまま開く。
"""

from .format_writer import prepare_directory
from .text_writer import TextFile, format_float


def write(path, lights):
    """補助ライトの一覧をテキストで書く。"""
    prepare_directory(path)
    with open(path, "w", encoding="ascii", newline="\n") as stream:
        text_file = TextFile(stream)

        text_file.comment("AuxLights")
        text_file.word(str(len(lights)))
        for number, light in enumerate(lights):
            text_file.comment(f"no {number}")
            text_file.word(str(light.kind))
            text_file.words([format_float(value) for value in light.color])
            text_file.words([format_float(value) for value in light.position])
            text_file.words([format_float(light.light_range), format_float(light.culling)])
            if light.direction is not None:
                text_file.words([format_float(value) for value in light.direction])
                text_file.words([format_float(light.outer_angle), format_float(light.inner_angle)])
            text_file.blank()
