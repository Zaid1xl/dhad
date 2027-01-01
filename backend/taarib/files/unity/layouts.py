"""How TextMeshPro stores a font, for games that do not say so themselves.

Most games leave the description of their own classes out of their files. These are those of
TMP_FontAsset in every generation of TextMeshPro. Which one fits is found by trying: only the right one
reads an asset to its very last byte, and writes the same bytes again.

One line for each field: type, name, and for a list "[]" after the type. "!" aligns to 4 bytes after.
"""

from functools import lru_cache
from struct import Struct
from struct import error as StructError

_START = """
PPtr m_GameObject
UInt8 m_Enabled !
PPtr m_Script
string m_Name
"""
_ASSET = """
int hashCode
PPtr material
int materialHashCode
"""
_FACE = """
int m_FaceIndex
string m_FamilyName
string m_StyleName
{size} m_PointSize
float m_Scale
{units}
float m_LineHeight
float m_AscentLine
float m_CapLine
float m_MeanLine
float m_Baseline
float m_DescentLine
float m_SuperscriptOffset
float m_SuperscriptSize
float m_SubscriptOffset
float m_SubscriptSize
float m_UnderlineOffset
float m_UnderlineThickness
float m_StrikethroughOffset
float m_StrikethroughThickness
float m_TabWidth
"""
_STRUCTS = {
    "PPtr": "int m_FileID\nSInt64 m_PathID",
    "GlyphMetrics": "float m_Width\nfloat m_Height\nfloat m_HorizontalBearingX\nfloat m_HorizontalBearingY\nfloat m_HorizontalAdvance",
    "GlyphRect": "int m_X\nint m_Y\nint m_Width\nint m_Height",
    "Glyph": "unsigned int m_Index\nGlyphMetrics m_Metrics\nGlyphRect m_GlyphRect\nfloat m_Scale\nint m_AtlasIndex",
    "TypedGlyph": "unsigned int m_Index\nGlyphMetrics m_Metrics\nGlyphRect m_GlyphRect\nfloat m_Scale\nint m_AtlasIndex\nint m_ClassDefinitionType",
    "TMP_Character": "UInt8 m_ElementType !\nunsigned int m_Unicode\nunsigned int m_GlyphIndex\nfloat m_Scale",
    "FaceInfo": _FACE.format(size="int", units=""),
    "FaceInfo3": _FACE.format(size="int", units="int m_UnitsPerEM"),
    "FaceInfo6": _FACE.format(size="float", units="int m_UnitsPerEM"),
    "FaceInfo_Legacy": "string Name\n" + "\n".join(
        f"{'int' if n == 'CharacterCount' else 'float'} {n}" for n in (
            "PointSize Scale CharacterCount LineHeight Baseline Ascender CapHeight Descender CenterLine "
            "SuperscriptOffset SubscriptOffset SubSize Underline UnderlineThickness strikethrough "
            "strikethroughThickness TabWidth Padding AtlasWidth AtlasHeight").split()),
    "TMP_Glyph": "int id\nfloat x\nfloat y\nfloat width\nfloat height\nfloat xOffset\nfloat yOffset\nfloat xAdvance\nfloat scale",
    "ValueRecord_Legacy": "float xPlacement\nfloat yPlacement\nfloat xAdvance\nfloat yAdvance",
    "KerningPair": "unsigned int m_FirstGlyph\nValueRecord_Legacy m_FirstGlyphAdjustments\nunsigned int m_SecondGlyph\n"
                   "ValueRecord_Legacy m_SecondGlyphAdjustments\nfloat xOffset\nUInt8 m_IgnoreSpacingAdjustments !",
    "KerningPair1": "unsigned int m_FirstGlyph\nValueRecord_Legacy m_FirstGlyphAdjustments\nunsigned int m_SecondGlyph\n"
                    "ValueRecord_Legacy m_SecondGlyphAdjustments\nfloat xOffset",
    "KerningTable": "KerningPair[] kerningPairs",
    "KerningTable1": "KerningPair1[] kerningPairs",
    "ValueRecord": "float m_XPlacement\nfloat m_YPlacement\nfloat m_XAdvance\nfloat m_YAdvance",
    "AdjustmentRecord": "unsigned int m_GlyphIndex\nValueRecord m_GlyphValueRecord",
    "PairRecord": "AdjustmentRecord m_FirstAdjustmentRecord\nAdjustmentRecord m_SecondAdjustmentRecord\nint m_FeatureLookupFlags",
    "FeatureTable": "PairRecord[] m_GlyphPairAdjustmentRecords",
    "Multiple": "unsigned int m_TargetGlyphID\nunsigned int[] m_SubstituteGlyphIDs",
    "Ligature": "unsigned int[] m_ComponentGlyphIDs\nunsigned int m_LigatureGlyphID",
    "Anchor": "float m_XCoordinate\nfloat m_YCoordinate",
    "Mark": "float m_XPositionAdjustment\nfloat m_YPositionAdjustment",
    "MarkToBase": "unsigned int m_BaseGlyphID\nAnchor m_BaseGlyphAnchorPoint\nunsigned int m_MarkGlyphID\nMark m_MarkPositionAdjustment",
    "MarkToMark": "unsigned int m_BaseMarkGlyphID\nAnchor m_BaseMarkGlyphAnchorPoint\nunsigned int m_CombiningMarkGlyphID\n"
                  "Mark m_CombiningMarkPositionAdjustment",
    "FeatureTable6": "Multiple[] m_MultipleSubstitutionRecords\nLigature[] m_LigatureSubstitutionRecords\n"
                     "PairRecord[] m_GlyphPairAdjustmentRecords\nMarkToBase[] m_MarkToBaseAdjustmentRecords\n"
                     "MarkToMark[] m_MarkToMarkAdjustmentRecords",
    "Creation": "string sourceFontFileName\nstring sourceFontFileGUID\nint pointSizeSamplingMode\nint pointSize\nint padding\n"
                "int packingMode\nint atlasWidth\nint atlasHeight\nint characterSetSelectionMode\nstring characterSequence\n"
                "string referencedFontAssetGUID\nstring referencedTextAssetGUID\nint fontStyle\nfloat fontStyleModifier\n"
                "int renderMode\nUInt8 includeFontFeatures !",
    "Creation6": "string sourceFontFileName\nstring sourceFontFileGUID\nint faceIndex\nint pointSizeSamplingMode\nint pointSize\n"
                 "int padding\nint paddingMode\nint packingMode\nint atlasWidth\nint atlasHeight\nint characterSetSelectionMode\n"
                 "string characterSequence\nstring referencedFontAssetGUID\nstring referencedTextAssetGUID\nint fontStyle\n"
                 "float fontStyleModifier\nint renderMode\nUInt8 includeFontFeatures !",
    "WeightPair": "PPtr regularTypeface\nPPtr italicTypeface",
}  # fmt: skip
_STYLES = """
float normalStyle
float normalSpacingOffset
float boldStyle
float boldSpacing
UInt8 italicStyle !
UInt8 tabSize !
"""
_ATLAS_SIZE = """
int m_AtlasWidth
int m_AtlasHeight
int m_AtlasPadding
int m_AtlasRenderMode
"""


def _version_2(face: str, glyph: str, clear: bool, multi: bool) -> str:
    return f"""{_START}{_ASSET}
string m_Version
string m_SourceFontFileGUID
PPtr m_SourceFontFile
int m_AtlasPopulationMode
{face} m_FaceInfo
{glyph}[] m_GlyphTable
TMP_Character[] m_CharacterTable
PPtr[] m_AtlasTextures
int m_AtlasTextureIndex
{"UInt8 m_IsMultiAtlasTexturesEnabled !" if multi else ""}
{"UInt8 m_ClearDynamicDataOnBuild !" if clear else ""}
GlyphRect[] m_UsedGlyphRects
GlyphRect[] m_FreeGlyphRects
FaceInfo_Legacy m_fontInfo
PPtr atlas
{_ATLAS_SIZE}
TMP_Glyph[] m_glyphInfoList
KerningTable m_KerningTable
FeatureTable m_FontFeatureTable
PPtr[] fallbackFontAssets
PPtr[] m_FallbackFontAssetTable
Creation m_CreationSettings
WeightPair[] m_FontWeightTable
WeightPair[] fontWeights
{_STYLES}"""


_VERSION_6 = f"""{_START}
string m_Version
FaceInfo6 m_FaceInfo
PPtr m_Material
string m_SourceFontFileGUID
Creation6 m_CreationSettings
PPtr m_SourceFontFile
string m_SourceFontFilePath
int m_AtlasPopulationMode
UInt8 InternalDynamicOS !
TypedGlyph[] m_GlyphTable
TMP_Character[] m_CharacterTable
PPtr[] m_AtlasTextures
int m_AtlasTextureIndex
UInt8 m_IsMultiAtlasTexturesEnabled !
UInt8 m_GetFontFeatures !
UInt8 m_ClearDynamicDataOnBuild !
{_ATLAS_SIZE}
GlyphRect[] m_UsedGlyphRects
GlyphRect[] m_FreeGlyphRects
FeatureTable6 m_FontFeatureTable
UInt8 m_ShouldReimportFontFeatures !
PPtr[] m_FallbackFontAssetTable
WeightPair[] m_FontWeightTable
WeightPair[] fontWeights
{_STYLES}
FaceInfo_Legacy m_fontInfo
TMP_Glyph[] m_glyphInfoList
KerningTable m_KerningTable
PPtr[] fallbackFontAssets
PPtr atlas
"""
# Before Unity 2018.3 or so: the table of glyphs is also that of characters.
_VERSION_1 = f"""{_START}{_ASSET}
int fontAssetType
FaceInfo_Legacy m_fontInfo
PPtr atlas
TMP_Glyph[] m_glyphInfoList
KerningTable1 m_kerningInfo
KerningPair1 m_kerningPair
PPtr[] fallbackFontAssets
@@
WeightPair[] fontWeights
{_STYLES}"""
_CREATION_1 = (
    "string sourceFontFileName\nstring sourceFontFileGUID\nint pointSizeSamplingMode\nint pointSize\nint padding\n"
    "int packingMode\nint atlasWidth\nint atlasHeight\nint characterSetSelectionMode\nstring characterSequence\n"
    "string referencedFontAssetGUID\nstring referencedTextAssetGUID\nint fontStyle\nfloat fontStyleModifier\n"
    "int renderMode\nUInt8 includeFontFeatures !"
)
_STRUCTS["Creation1"] = _CREATION_1
_STRUCTS["Creation0"] = (
    "string fontSourcePath\nint fontSizingMode\nint fontSize\nint fontPadding\nint fontPackingMode\nint fontAtlasWidth\n"
    "int fontAtlasHeight\nint fontCharacterSet\nint fontStyle\nfloat fontStlyeModifier\nint fontRenderMode\nUInt8 fontKerning !"
)
_STRUCTS["KerningPair0"] = "int AscII_Left\nint AscII_Right\nfloat XadvanceOffset"
_STRUCTS["KerningTable0"] = "KerningPair0[] kerningPairs"

LAYOUTS = (
    _VERSION_6,
    _version_2("FaceInfo3", "TypedGlyph", clear=True, multi=True),
    _version_2("FaceInfo", "Glyph", clear=True, multi=True),
    _version_2("FaceInfo", "Glyph", clear=False, multi=True),
    _version_2("FaceInfo", "Glyph", clear=False, multi=False),
    _VERSION_1.replace("@@", "Creation1 m_CreationSettings"),
    _VERSION_1.replace("KerningTable1", "KerningTable0").replace("KerningPair1", "KerningPair0")
    .replace("@@", "Creation0 m_CreationSettings"),
)


_NUMBERS = {
    "UInt8": Struct("<B"), "int": Struct("<i"), "unsigned int": Struct("<I"), "SInt64": Struct("<q"),
    "float": Struct("<f"),
}  # fmt: skip


@lru_cache(None)
def _fields(text: str) -> tuple[tuple[str, str, bool], ...]:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return tuple(
        (*line.removesuffix("!").strip().rsplit(" ", 1), line.endswith("!"))
        for line in lines
    )  # fmt: skip


class _Reader:
    def __init__(self, data: bytes):
        self.data, self.at = data, 0

    def value(self, kind: str):
        if kind.endswith("[]"):
            return [self.value(kind[:-2]) for _ in range(self._size())]
        if kind == "string":
            size = self._size()
            text = self.data[self.at : self.at + size]
            self.at += size
            self._align()
            return text.decode("utf-8", "surrogateescape")
        if kind in _STRUCTS:
            return self.fields(_STRUCTS[kind])
        number = _NUMBERS[kind]
        self.at += number.size
        return number.unpack_from(self.data, self.at - number.size)[0]

    def fields(self, text: str) -> dict:
        found = {}
        for kind, name, align in _fields(text):
            found[name] = self.value(kind)
            if align:
                self._align()
        return found

    def _size(self) -> int:
        size = self.value("int")
        if not 0 <= size <= len(self.data) - self.at:
            raise ValueError("not this layout")
        return size

    def _align(self) -> None:
        self.at = (self.at + 3) & ~3


def _write(out: bytearray, kind: str, value) -> None:
    if kind.endswith("[]"):
        out += _NUMBERS["int"].pack(len(value))
        for item in value:
            _write(out, kind[:-2], item)
    elif kind == "string":
        data = value.encode("utf-8", "surrogateescape")
        out += _NUMBERS["int"].pack(len(data)) + data
        out += bytes(-len(out) % 4)
    elif kind in _STRUCTS:
        _write_fields(out, _STRUCTS[kind], value)
    else:
        out += _NUMBERS[kind].pack(value)


def _write_fields(out: bytearray, text: str, values: dict) -> None:
    for kind, name, align in _fields(text):
        _write(out, kind, values[name])
        if align:
            out += bytes(-len(out) % 4)


def read(data: bytes) -> tuple[dict, str] | None:
    """A TMP_FontAsset and its layout, or None if no layout fits exactly."""
    for layout in LAYOUTS:
        reader = _Reader(data)
        try:
            found = reader.fields(layout)
        except (ValueError, StructError):
            continue
        if reader.at == len(data) and write(found, layout) == data:
            return found, layout
    return None


def write(values: dict, layout: str) -> bytes:
    out = bytearray()
    _write_fields(out, layout, values)
    return bytes(out)
