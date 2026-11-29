import json
import re
import sys
import tempfile
import unicodedata
import urllib.parse
import urllib.request
from pathlib import Path

from fontTools import subset
from fontTools.ttLib import TTFont
from fontTools.varLib import instancer

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
FONTS_FOLDER = REPOSITORY_ROOT / "ColorPal/wwwroot/Fonts"
FONT_FACES_PATH = REPOSITORY_ROOT / "ColorPal/wwwroot/CSS/fonts.css"
DEFAULT_SOURCE_FOLDER = Path(tempfile.gettempdir()) / "colorpal-noto-sans"
SOURCE_URL_PREFIX = "https://raw.githubusercontent.com/google/fonts/main/ofl/"
FOLDER_EXCEPTION_MAP = {"nb": "no"}
COLOR_GRID_CELL_COUNT = 65 ** 3
COLOR_MAP_HEADER_BYTES = 8
WEIGHT_RANGE = (400, 700)
NORMAL_WIDTH = 100
PRINTABLE_ASCII = range(0x20, 0x7F)
NO_BREAK_SPACES = {chr(0x00A0), chr(0x202F)}
SHAPING_CHARACTERS = {chr(0x200C), chr(0x200D), chr(0x25CC)}
MAIN_FAMILY = "Noto Sans"
FONT_PLAN = [
    ("NotoSans", MAIN_FAMILY, None, "notosans/NotoSans[wdth,wght].ttf"),
    ("NotoSansArabic", MAIN_FAMILY, ["ar", "fa"], "notosansarabic/NotoSansArabic[wdth,wght].ttf"),
    ("NotoSansHebrew", MAIN_FAMILY, ["he"], "notosanshebrew/NotoSansHebrew[wdth,wght].ttf"),
    ("NotoSansBengali", MAIN_FAMILY, ["bn"], "notosansbengali/NotoSansBengali[wdth,wght].ttf"),
    ("NotoSansGujarati", MAIN_FAMILY, ["gu"], "notosansgujarati/NotoSansGujarati[wdth,wght].ttf"),
    ("NotoSansTamil", MAIN_FAMILY, ["ta"], "notosanstamil/NotoSansTamil[wdth,wght].ttf"),
    ("NotoSansTelugu", MAIN_FAMILY, ["te"], "notosanstelugu/NotoSansTelugu[wdth,wght].ttf"),
    ("NotoSansKannada", MAIN_FAMILY, ["kn"], "notosanskannada/NotoSansKannada[wdth,wght].ttf"),
    ("NotoSansMalayalam", MAIN_FAMILY, ["ml"], "notosansmalayalam/NotoSansMalayalam[wdth,wght].ttf"),
    ("NotoSansThai", MAIN_FAMILY, ["th"], "notosansthai/NotoSansThai[wdth,wght].ttf"),
    ("NotoSansEthiopic", MAIN_FAMILY, ["am"], "notosansethiopic/NotoSansEthiopic[wdth,wght].ttf"),
    ("NotoSansKR", MAIN_FAMILY, ["ko"], "notosanskr/NotoSansKR[wght].ttf"),
    ("NotoSansJP", "Noto Sans JP", ["ja"], "notosansjp/NotoSansJP[wght].ttf"),
    ("NotoSansSC", "Noto Sans SC", ["zh-CN"], "notosanssc/NotoSansSC[wght].ttf"),
    ("NotoSansTC", "Noto Sans TC", ["zh-TW"], "notosanstc/NotoSansTC[wght].ttf"),
]
MAIN_FILE = FONT_PLAN[0][0]


def folder_of(code):
    return FOLDER_EXCEPTION_MAP.get(code, code.replace("-", "_"))


def message_names():
    source = (REPOSITORY_ROOT / "ColorPal/Common/Enumerators.cs").read_text(encoding="utf-8")
    block = source[source.index("public enum MessageKey"):]
    return re.findall(r'\[Value\("([^"]+)"\)\]', block[: block.index("}")])


def language_options():
    source = (REPOSITORY_ROOT / "ColorPal/Services/LocalizationService.cs").read_text(encoding="utf-8")
    return re.findall(r'new\("([^"]+)", "([^"]+)"\)', source)


def messages_of(folder):
    path = REPOSITORY_ROOT / "ColorPal/wwwroot/_locales" / folder / "messages.json"
    return {name: entry["message"] for name, entry in json.loads(path.read_text(encoding="utf-8-sig")).items()}


def popup_text_map():
    names = message_names()
    english = messages_of("en")
    text_map = {}
    for code, language_name in language_options():
        texts = messages_of(folder_of(code))
        text_map[code] = "".join(texts.get(name, english[name]) for name in names) + language_name
    return text_map


def color_name_characters():
    data = (REPOSITORY_ROOT / "ColorPal/wwwroot/Data/colorNamesStep4.dat").read_bytes()
    return set(data[COLOR_MAP_HEADER_BYTES: len(data) - COLOR_GRID_CELL_COUNT * 2].decode("utf-8"))


def with_decompositions(characters, cmap):
    pending = list(characters)
    closed = set(characters)
    while pending:
        character = pending.pop()
        for part in unicodedata.decomposition(character).split():
            if part.startswith("<"):
                continue
            component = chr(int(part, 16))
            if component not in closed and ord(component) in cmap:
                closed.add(component)
                pending.append(component)
    return closed


def unicode_range(code_points):
    ranges = []
    for code_point in sorted(code_points):
        if ranges and code_point == ranges[-1][1] + 1:
            ranges[-1][1] = code_point
        else:
            ranges.append([code_point, code_point])
    return ", ".join(f"U+{start:X}" if start == end else f"U+{start:X}-{end:X}" for start, end in ranges)


def source_path(source_folder, source_name):
    path = source_folder / Path(source_name).name
    if not path.exists():
        source_folder.mkdir(parents=True, exist_ok=True)
        urllib.request.urlretrieve(SOURCE_URL_PREFIX + urllib.parse.quote(source_name), path)
    return path


def plan_characters(source_map):
    text_map = popup_text_map()
    shared = {chr(code_point) for code_point in PRINTABLE_ASCII} | color_name_characters() | NO_BREAK_SPACES
    everything = shared | {character for _, name in language_options() for character in name} | set("".join(text_map.values())) | SHAPING_CHARACTERS
    cmap_map = {file_name: set(TTFont(source_map[file_name], lazy=True).getBestCmap()) for file_name, _, _, _ in FONT_PLAN}
    main_characters = with_decompositions({character for character in everything if ord(character) in cmap_map[MAIN_FILE]}, cmap_map[MAIN_FILE])
    leftover_shared = {character for character in shared if not character.isspace() and character not in main_characters}
    character_map = {MAIN_FILE: main_characters}
    for file_name, family, codes, _ in FONT_PLAN[1:]:
        own = {character for code in codes for character in text_map[code]} | SHAPING_CHARACTERS
        if family == MAIN_FAMILY:
            own |= leftover_shared
        wanted = {character for character in own - main_characters if not character.isspace() and ord(character) in cmap_map[file_name]}
        wanted = {character for character in with_decompositions(wanted, cmap_map[file_name]) if family != MAIN_FAMILY or character not in main_characters}
        if family == MAIN_FAMILY:
            leftover_shared -= wanted
        character_map[file_name] = wanted
    return character_map, sorted(leftover_shared)


def name_default_as_regular(font):
    family = font["name"].getDebugName(1)
    if not family.endswith(" Thin"):
        return
    base_family = family.removesuffix(" Thin")
    postscript_base = font["name"].getDebugName(6).split("-")[0].removesuffix("Thin")
    replacements = {1: base_family, 2: "Regular", 4: f"{base_family} Regular", 6: f"{postscript_base}-Regular", 16: base_family, 17: "Regular"}
    for record in font["name"].names:
        if record.nameID in replacements:
            record.string = replacements[record.nameID]
        elif record.nameID == 3:
            record.string = record.toUnicode().replace("Thin", "Regular")


def build_font(path, code_points, output_path):
    font = TTFont(path)
    options = subset.Options()
    options.layout_features = ["*"]
    options.name_IDs = [0, 1, 2, 3, 4, 5, 6, 13, 14]
    options.notdef_outline = True
    subsetter = subset.Subsetter(options)
    subsetter.populate(unicodes=code_points)
    subsetter.subset(font)
    axis_limits = {"wght": WEIGHT_RANGE}
    if any(axis.axisTag == "wdth" for axis in font["fvar"].axes):
        axis_limits["wdth"] = NORMAL_WIDTH
    font = instancer.instantiateVariableFont(font, axis_limits, updateFontNames="STAT" in font)
    name_default_as_regular(font)
    font.recalcTimestamp = False
    font.flavor = "woff2"
    font.save(output_path)


def main():
    source_folder = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_SOURCE_FOLDER
    source_map = {file_name: source_path(source_folder, source_name) for file_name, _, _, source_name in FONT_PLAN}
    character_map, uncovered = plan_characters(source_map)
    if uncovered:
        sys.exit(f"No Noto Sans font has: {''.join(uncovered)}")
    FONTS_FOLDER.mkdir(parents=True, exist_ok=True)
    rules = []
    for file_name, family, _, _ in FONT_PLAN:
        code_points = {ord(character) for character in character_map[file_name]}
        build_font(source_map[file_name], code_points, FONTS_FOLDER / f"{file_name}.woff2")
        rules.append(f'@font-face {{\n    font-family: "{family}";\n    src: url("../Fonts/{file_name}.woff2") format("woff2");\n    font-weight: {WEIGHT_RANGE[0]} {WEIGHT_RANGE[1]};\n    unicode-range: {unicode_range(code_points)};\n}}')
        print(f"{file_name}.woff2: {len(code_points)} characters, {(FONTS_FOLDER / f'{file_name}.woff2').stat().st_size:,} B")
    FONT_FACES_PATH.write_text("\n\n".join(rules) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
