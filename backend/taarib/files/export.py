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
3. انسخ هذه الملفات إلى مكان آمن حتى تستطيع الرجوع إليها.
4. انسخ محتويات مجلد "{folder}" إلى مجلد اللعبة، ووافق على استبدال الملفات.

الإزالة
أعد الملفات التي نسختها في الخطوة 3. في Steam يمكنك بدلًا من ذلك التحقق من سلامة ملفات اللعبة.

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
3. Copy those files somewhere safe, so you can go back.
4. Copy what is inside "{folder}" into the game's folder and agree to replace the files.

Remove
Put back the files you copied in step 3. In Steam you can verify the game's files instead.

After a game update you may need a newer version of this translation.
{fonts_en}
{done} of {total} strings translated with Dhad.
"""


def write_zip(
    target: Path, name: str, texts: dict[str, bytes], replaced: dict[str, tuple[str, bytes]],
    done: int, total: int,
) -> None:  # fmt: skip
    """`replaced` holds the patched fonts: {path: (bundled id or "", font file)}."""
    paths = sorted([*texts, *replaced])
    licences = sorted({choice for choice, _ in replaced.values() if choice in fonts.BUNDLED})
    names = ", ".join(fonts.BUNDLED[c]["name"] for c in licences)
    note_ar = f"الخطوط المضمّنة ({names}) مرخّصة برخصة SIL Open Font License.\n" if names else ""
    note_en = f"The included fonts ({names}) use the SIL Open Font License.\n" if names else ""
    readme = _README.format(
        name=name,
        folder=_FOLDER,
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
            for path, data in texts.items():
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
