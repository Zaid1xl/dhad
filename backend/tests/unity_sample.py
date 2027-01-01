"""Makes small files like those of a Unity game, as real ones cannot be part of this project."""

import struct

import lz4.block
from UnityPy.helpers.Tpk import get_typetree_node
from UnityPy.helpers.TypeTreeHelper import write_typetree
from UnityPy.helpers.UnityVersion import UnityVersion
from UnityPy.streams import EndianBinaryWriter

from taarib.files.unity import layouts

VERSION = "2019.4.36f1"
TMP_SCRIPT = bytes.fromhex("95a18f96f4201d2d26ded9ca2123d2ad")
FONT, TEXTURE, MATERIAL, BEHAVIOUR = 128, 28, 21, 114
NOTHING = {"m_FileID": 0, "m_PathID": 0}


def to(number: int) -> dict:
    return {"m_FileID": 0, "m_PathID": number}


def _blank(node):
    """A value of this type with nothing in it."""
    if node.m_Type == "string":
        return ""
    if node.m_Type == "TypelessData":
        return b""
    if node.m_Children and node.m_Children[0].m_Type == "Array" or node.m_Type == "Array":
        return []
    if node.m_Children:
        return {child.m_Name: _blank(child) for child in node.m_Children}
    return 0.0 if node.m_Type == "float" else False if node.m_Type == "bool" else 0


def thing(kind: int, **values) -> tuple[int, bytes]:
    node = get_typetree_node(kind, UnityVersion.from_str(VERSION))
    out = EndianBinaryWriter(endian="<")
    write_typetree(_blank(node) | values, node, out)
    return kind, bytes(out.bytes)


def font(name: str, data: bytes) -> tuple[int, bytes]:
    return thing(FONT, m_Name=name, m_FontNames=[name], m_FontData=list(data), m_ConvertCase=-2, m_FontSize=16.0)


def texture(name: str, width: int, height: int, **values) -> tuple[int, bytes]:
    pixels = {"image data": bytes([9]) * (width * height), "m_CompleteImageSize": width * height}
    return thing(
        TEXTURE, m_Name=name, m_Width=width, m_Height=height, m_TextureFormat=1, m_MipCount=1, m_ImageCount=1,
        m_TextureDimension=2, m_IsReadable=True, **pixels | values,
    )  # fmt: skip


def material(name: str, atlas: int, width: int, height: int) -> tuple[int, bytes]:
    picture = {"m_Texture": to(atlas), "m_Scale": {"x": 1.0, "y": 1.0}, "m_Offset": {"x": 0.0, "y": 0.0}}
    floats = [("_GradientScale", 6.0), ("_TextureHeight", float(height)), ("_TextureWidth", float(width))]
    saved = {"m_TexEnvs": [("_MainTex", picture)], "m_Floats": floats, "m_Colors": []}
    return thing(MATERIAL, m_Name=name, m_SavedProperties=saved)


def blank_layout(layout: str) -> dict:
    def value(kind: str):
        if kind.endswith("[]"):
            return []
        if kind == "string":
            return ""
        if kind in layouts._STRUCTS:
            return fields(layouts._STRUCTS[kind])
        return 0.0 if kind == "float" else 0

    def fields(text: str) -> dict:
        return {name: value(kind) for kind, name, _ in layouts._fields(text)}

    return fields(layout)


def tmp(name: str, atlas: int, size: int, source: int = 0, mode: int = 4165, which: int = 2) -> tuple[int, bytes]:
    """A TMP_FontAsset with the letter A at (8, 8) in its texture."""
    layout = layouts.LAYOUTS[which]
    values = blank_layout(layout) | {"m_Name": name, "m_Enabled": 1}
    values["m_Script"] = {"m_FileID": 1, "m_PathID": 77}
    if "m_GlyphTable" not in values:
        values["fontAssetType"], values["atlas"], values["material"] = 1, to(atlas), NOTHING
        values["m_fontInfo"] |= {"PointSize": 32.0, "Padding": 5.0, "AtlasWidth": float(size)}
        glyph = dict.fromkeys(("x", "y", "xOffset", "yOffset", "width", "height", "xAdvance"), 8.0)
        values["m_glyphInfoList"] = [{"id": 65, "scale": 1.0, **glyph}]
        return BEHAVIOUR, layouts.write(values, layout)
    values |= {
        "m_Version": "1.1.0", "m_AtlasPopulationMode": int(bool(source)), "m_SourceFontFile": to(source),
        "m_AtlasTextures": [to(atlas)], "m_AtlasWidth": size, "m_AtlasHeight": size, "m_AtlasPadding": 5,
        "m_AtlasRenderMode": mode,
    }  # fmt: skip
    values["m_FaceInfo"] |= {"m_PointSize": 32, "m_Scale": 1.0, "m_LineHeight": 40.0}
    extra = {"m_ClassDefinitionType": 0} if "m_UnitsPerEM" in values["m_FaceInfo"] else {}
    values["m_GlyphTable"] = [{
        "m_Index": 36, "m_Metrics": {"m_Width": 8.0, "m_Height": 8.0, "m_HorizontalBearingX": 0.0,
        "m_HorizontalBearingY": 8.0, "m_HorizontalAdvance": 9.0},
        "m_GlyphRect": {"m_X": 8, "m_Y": 8, "m_Width": 8, "m_Height": 8}, "m_Scale": 1.0, "m_AtlasIndex": 0, **extra,
    }]  # fmt: skip
    values["m_CharacterTable"] = [{"m_ElementType": 1, "m_Unicode": 65, "m_GlyphIndex": 36, "m_Scale": 1.0}]
    return BEHAVIOUR, layouts.write(values, layout)


def serialized(objects: dict[int, tuple[int, bytes]], version: str = VERSION) -> bytes:
    """A .assets file, as Unity 2020 and later write them (format 22), without descriptions of types."""
    kinds = sorted({kind for kind, _ in objects.values()})
    meta = version.encode() + b"\0" + struct.pack("<i?i", 19, False, len(kinds))
    for kind in kinds:
        meta += struct.pack("<i?h", kind, False, 0 if kind == BEHAVIOUR else -1)
        meta += (TMP_SCRIPT if kind == BEHAVIOUR else b"") + bytes(16)
    meta += struct.pack("<i", len(objects))
    data = b""
    for number, (kind, raw) in sorted(objects.items()):
        meta += bytes(-(48 + len(meta)) % 4)
        data += bytes(-len(data) % 16)
        meta += struct.pack("<qqIi", number, len(data), len(raw), kinds.index(kind))
        data += raw
    meta += struct.pack("<iii", 0, 0, 0) + b"\0"  # scripts, other files, referenced types, user's text
    start = (48 + len(meta) + 15) & ~15
    head = struct.pack(">IIII", 0, 0, 22, 0) + bytes(4)
    head += struct.pack(">IqqQ", len(meta), start + len(data), start, 0)
    return head + meta + bytes(start - 48 - len(meta)) + data


def bundle(files: dict[str, bytes], version: str = VERSION) -> bytes:
    """An AssetBundle packed with LZ4."""
    content, blocks, table = b"".join(files.values()), b"", b""
    packed = b""
    parts = [content[at : at + (1 << 17)] for at in range(0, len(content), 1 << 17)]
    for part in parts:
        small = lz4.block.compress(part, store_size=False)
        packed += small
        blocks += struct.pack(">IIH", len(part), len(small), 2)
    at = 0
    for name, data in files.items():
        table += struct.pack(">qqI", at, len(data), 4 if "." not in name else 0) + name.encode() + b"\0"
        at += len(data)
    info = bytes(16) + struct.pack(">I", len(parts)) + blocks + struct.pack(">I", len(files)) + table
    small = lz4.block.compress(info, store_size=False)
    head = b"UnityFS\0" + struct.pack(">I", 7) + b"5.x.x\0" + version.encode() + b"\0"
    size = (len(head) + 20 + 15 & ~15) + len(small) + len(packed)
    head += struct.pack(">qIII", size, len(small), len(info), 0x42)
    return head + bytes(-len(head) % 16) + small + packed
