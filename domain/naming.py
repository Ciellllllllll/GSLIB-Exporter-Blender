"""書き出す名前（テクスチャ、ボーン、メッシュのファイル名）を GSLIB の読み込み規則に合わせる。

テキスト形式では名前が 1 語として読まれ（区切り文字は空白・改行・タブ・カンマ、
行頭の # はコメント）、1 語は 255 バイトまで。バイナリ形式ではテクスチャ名が
128 バイト固定長（終端の 0 込み）なので、名前は 127 バイトまで。どちらの形式
でも読めるように、出力名は ASCII・区切り文字なし・# 始まり禁止に揃える。
ボーン名も同じ規則で正規化する（domain/skeleton.py）。
"""

import os

MAX_NAME_BYTES = 127

# メッシュのファイル名（.oct と .ind に書く 1 語）の上限
MAX_FILE_NAME_BYTES = 255

# 名前に含められない文字。区切り文字（空白・タブ・カンマ・改行）と
# ファイルシステムで扱いにくい記号。# は行頭だけ禁止なので置換対象に入れない
_FORBIDDEN_CHARS = " \t,\n\r/\\:*?\"<>|"

# メッシュのファイル名に含められない区切り文字（gfile.c DELIMITER）
_FILE_NAME_DELIMITERS = " \n\r\t,"

# 元の名前から取り除く画像の拡張子（自分で付け直すので）
_IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".bmp", ".dds", ".tga",
                     ".tif", ".tiff", ".exr", ".hdr", ".webp")


def _strip_image_extension(source):
    """元の名前から画像の拡張子を取り除く（無ければそのまま）。"""
    stem, extension = os.path.splitext(source)
    if extension.lower() in _IMAGE_EXTENSIONS:
        return stem
    return source


def sanitize(base):
    """使えない文字を _ に置き換え、空になった名前に代替を返す。"""
    chars = []
    for char in base:
        code = ord(char)
        if 33 <= code <= 126 and char not in _FORBIDDEN_CHARS:
            chars.append(char)
        else:
            chars.append("_")
    name = "".join(chars)
    if name.startswith("#"):
        name = "_" + name[1:]
    if not name:
        name = "texture"
    return name


def check_output_name(name):
    """GSLIB に書ける名前か確かめる。問題があれば説明を返す。"""
    if not name:
        return "テクスチャ名が空です"
    try:
        data = name.encode("ascii")
    except UnicodeEncodeError:
        return f"テクスチャ名 {name!r} に ASCII 外の文字があります"
    if len(data) > MAX_NAME_BYTES:
        return f"テクスチャ名 {name!r} が {MAX_NAME_BYTES} バイトを超えます"
    for char in _FORBIDDEN_CHARS:
        if char in name:
            return f"テクスチャ名 {name!r} に使えない文字が含まれます"
    if name.startswith("#"):
        return f"テクスチャ名 {name!r} が # で始まっています"
    return None


def check_file_name(name):
    """オクツリーとインダイレクトが書く、メッシュのファイル名を確かめる（gfile.c の 1 語の規則）。

    問題があれば説明を返す。
    """
    if not name:
        return "メッシュのファイル名が空です"
    try:
        data = name.encode("ascii")
    except UnicodeEncodeError:
        return f"メッシュのファイル名 {name!r} に ASCII 外の文字があります"
    if len(data) > MAX_FILE_NAME_BYTES:
        return f"メッシュのファイル名 {name!r} が {MAX_FILE_NAME_BYTES} バイトを超えます"
    for char in _FILE_NAME_DELIMITERS:
        if char in name:
            return f"メッシュのファイル名 {name!r} に区切り文字が含まれます"
    if name.startswith("#"):
        return f"メッシュのファイル名 {name!r} が # で始まっています"
    return None


def assign_unique_output_names(primary_names, extension):
    """書き出す内容ごとの主画像名に、重複しない出力ファイル名を割り当てる。

    主画像名のリストと同じ長さの名前のリストを返す。同じ主画像名が 2 回
    来たら（内容が違う 2 つの書き出しが同じ画像を主にしている）、2 つ目に
    _1 を付けて別名にする。大文字小文字の違いは同じファイルとみなす
    （Windows のファイルシステムでは衝突するため）。
    """
    used = set()
    names = []
    extension_with_dot = "." + extension
    for primary in primary_names:
        base = sanitize(_strip_image_extension(primary))
        name = _compose(base, "", extension_with_dot, MAX_NAME_BYTES)
        serial = 0
        while name.lower() in used:
            serial += 1
            name = _compose(base, f"_{serial}", extension_with_dot, MAX_NAME_BYTES)
        used.add(name.lower())
        names.append(name)
    return names


def _compose(base, suffix, extension_with_dot, limit):
    """名前 + 連番 + 拡張子 の全体で limit バイト以内になるように組み立てる。"""
    max_base = limit - len(extension_with_dot) - len(suffix)
    return base[:max_base] + suffix + extension_with_dot
