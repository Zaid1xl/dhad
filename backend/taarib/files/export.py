"""The .zip a translator sends to friends."""

import zipfile
from pathlib import Path

from . import fonts
from .text import FileError

_FOLDER = "Game files"

_README = """\
{name} - الترجمة العربية
========================================

طريقة التثبيت
1. أغلق اللعبة.
2. افتح مجلد اللعبة، وهو المجلد الذي توجد داخله هذه الملفات:
{files}
   في Steam: انقر على اللعبة بالزر الأيمن، ثم إدارة، ثم تصفح الملفات المحلية.
{steps_ar}

بعد تحديث اللعبة قد تحتاج إلى نسخة أحدث من هذه الترجمة.
{fonts_ar}
تُرجم {done} من {total} نصًا بواسطة ضاد.


{name} - Arabic translation
========================================

Install
1. Close the game.
2. Open the game's folder, the one that contains these files:
{files}
   In Steam: right-click the game, Manage, Browse local files.
{steps_en}

After a game update you may need a newer version of this translation.
{fonts_en}
{done} of {total} strings translated with Dhad.
"""

_REPLACE_AR = """\
3. انسخ هذه الملفات إلى مكان آمن حتى تستطيع الرجوع إليها.
4. انسخ محتويات مجلد "{folder}" إلى مجلد اللعبة، ووافق على استبدال الملفات.

الإزالة
أعد الملفات التي نسختها في الخطوة 3. في Steam يمكنك بدلًا من ذلك التحقق من سلامة ملفات اللعبة."""
_REPLACE_EN = """\
3. Copy those files somewhere safe, so you can go back.
4. Copy what is inside "{folder}" into the game's folder and agree to replace the files.

Remove
Put back the files you copied in step 3. In Steam you can verify the game's files instead."""
# An Unreal patch is a new file, so nothing of the game is replaced.
_ADD_AR = """\
3. انسخ محتويات مجلد "{folder}" إلى مجلد اللعبة. لا يُستبدل أي ملف من ملفات اللعبة.

الإزالة
احذف ما يلي من مجلد اللعبة:
{added}"""
_ADD_EN = """\
3. Copy what is inside "{folder}" into the game's folder. None of the game's own files are replaced.

Remove
Delete the following from the game's folder:
{added}"""
_ALSO_AR = "\nواحذف ما يلي، فهو لم يكن في اللعبة:\n{added}"
_ALSO_EN = "\nAlso delete the following, which the game did not have:\n{added}"


def _steps(replace: str, add: str, also: str, replaces: bool, added: list[str]) -> str:
    text = replace + (also if added else "") if replaces else add
    return text.format(folder=_FOLDER, added="\n".join(f"   - {p}" for p in added))


def write_zip(
    target: Path, name: str, texts: dict[str, bytes], replaced: dict[str, tuple[str, bytes]],
    done: int, total: int, added: dict[str, bytes] | None = None,
) -> None:  # fmt: skip
    """`replaced` holds the patched fonts: {path: (ids of bundled fonts in it, file)}. `added` are files
    that the game does not have."""
    added = added or {}
    paths = sorted([*texts, *replaced]) or sorted({p.split("/~mods/")[0] + "/" for p in added})
    licences = sorted({c for choice, _ in replaced.values() for c in choice.split() if c in fonts.BUNDLED})
    names = ", ".join(fonts.BUNDLED[c]["name"] for c in licences)
    note_ar = f"الخطوط المضمّنة ({names}) مرخّصة برخصة SIL Open Font License.\n" if names else ""
    note_en = f"The included fonts ({names}) use the SIL Open Font License.\n" if names else ""
    readme = _README.format(
        name=name,
        steps_ar=_steps(_REPLACE_AR, _ADD_AR, _ALSO_AR, bool(texts or replaced), sorted(added)),
        steps_en=_steps(_REPLACE_EN, _ADD_EN, _ALSO_EN, bool(texts or replaced), sorted(added)),
        files="\n".join(f"   - {p}" for p in paths),
        fonts_ar=note_ar,
        fonts_en=note_en,
        done=done,
        total=total,
    )
    draft = target.with_name(target.name + ".taarib-new")
    try:
        with zipfile.ZipFile(draft, "w", zipfile.ZIP_DEFLATED) as archive:
            # The mark and line ends are for Notepad.
            archive.writestr("README.txt", ("\ufeff" + readme.replace("\n", "\r\n")).encode())
            for path, data in {**texts, **added}.items():
                archive.writestr(f"{_FOLDER}/{path}", data)
            for path, (_, data) in replaced.items():
                archive.writestr(f"{_FOLDER}/{path}", data)
            for choice in licences:
                file = fonts.BUNDLED[choice]["license"]
                archive.writestr(f"Font licences/{file}", fonts.license_text(choice))
        draft.replace(target)
    except OSError as error:
        raise FileError("write_failed", str(error))
    finally:
        draft.unlink(missing_ok=True)
