"""表示中のライトを補助ライトの一覧として書き出す手順。

対象はポイントライトとスポットライト。ライトが 0 個でも、数の 0 を書いた
ファイルを出す（GSLIB がライト数を読めない空のファイルを作らない）。
"""

import os

from ..domain import lights
from .ports import ExportOutcome


def run(light_sources, light_threshold, filepath, warnings, writers):
    """ライトの一覧を .txt に書き出す。戻り値は ExportOutcome。"""
    path = os.path.splitext(filepath)[0] + ".txt"
    warnings = list(warnings)
    if len(light_sources) > lights.MAX_AUX_LIGHTS:
        warnings.append(f"補助ライトが {len(light_sources)} 個あります。GSLIB は先頭の "
                        f"{lights.MAX_AUX_LIGHTS} 個だけを使います")

    converted = [lights.convert_light(source, light_threshold, warnings)
                 for source in light_sources]
    writers.write_aux_lights(path, converted)
    return ExportOutcome(mesh_path=path, texture_paths=[], warnings=warnings)
