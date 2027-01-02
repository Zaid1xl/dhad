"""The words of every game's menus, in the Arabic that players know from other games.

They are short and come without a sentence around them, so models guess: "Quit" became "take off" and
"Credits" became "confessions". A text that is exactly one of these is never sent to an engine. A term
in the user's own glossary goes first.

A few of them mean the same wherever they stand, and small models garble those inside sentences too. An
engine is told about such a word when a text has it. All of this is part of the app and not of anyone's
database, so an update brings new words to everybody and never touches a glossary.
"""

import re
import unicodedata

_TERMS = """
Play = لعب
Continue = متابعة
Continue Game = متابعة اللعبة
Resume = استئناف
Resume Game = استئناف اللعبة
New Game = لعبة جديدة
Start Game = بدء اللعبة
Load Game = تحميل لعبة
Save = حفظ
Save Game = حفظ اللعبة
Save and Quit | Save and Exit = حفظ وخروج
Main Menu = القائمة الرئيسية
Pause Menu = قائمة الإيقاف المؤقت
Pause = إيقاف مؤقت
Paused | Game Paused = اللعبة متوقفة مؤقتًا
Options | Settings = الإعدادات
Controls = التحكم
Graphics | Video = الرسوميات
Audio | Sound = الصوت
Music = الموسيقى
Language = اللغة
Accessibility = إمكانية الوصول
Gameplay = أسلوب اللعب
Difficulty = مستوى الصعوبة
Credits = طاقم العمل
Quit | Exit = خروج
Quit Game | Exit Game = الخروج من اللعبة
Quit to Menu | Exit to Menu | Return to Menu | Back to Menu = العودة للقائمة الرئيسية
Quit to Main Menu | Exit to Main Menu | Return to Main Menu | Back to Main Menu = العودة للقائمة الرئيسية
Quit to Desktop | Exit to Desktop = الخروج إلى سطح المكتب
Back | Go Back = رجوع
Next = التالي
Previous = السابق
Cancel = إلغاء
Confirm = تأكيد
Accept = قبول
Decline = رفض
OK | Okay = موافق
Apply = تطبيق
Apply Changes = تطبيق التغييرات
Keep Changes = الاحتفاظ بالتغييرات
Discard Changes = تجاهل التغييرات
Reset = إعادة ضبط
Reset to Default | Reset to Defaults | Restore Defaults = استعادة الإعدادات الافتراضية
Delete = حذف
Close = إغلاق
Yes = نعم
No = لا
On = تشغيل
Off = إيقاف
Enabled = مفعّل
Disabled = معطّل
Read more = اقرأ المزيد
Retry | Try Again = إعادة المحاولة
Loading = جارٍ التحميل
Saving = جارٍ الحفظ
Please wait = يرجى الانتظار
Are you sure = هل أنت متأكد
Game Over = انتهت اللعبة
Press any key | Press any button = اضغط أي زر
Inventory = المخزون
Achievements = الإنجازات
Singleplayer | Single Player | Play Singleplayer | Play Single Player = اللعب الفردي
New Singleplayer Game | New Single Player Game = لعبة فردية جديدة
Multiplayer = لعب جماعي
Tutorial = الشرح التعليمي
Fullscreen | Full Screen = ملء الشاشة
Windowed = وضع النافذة
Borderless | Borderless Window = نافذة بلا حدود
Resolution | Screen Resolution = دقة الشاشة
Brightness = السطوع
Subtitles = الترجمة النصية
VSync | V-Sync | Vertical Sync = المزامنة العمودية
Motion Blur = ضبابية الحركة
Field of View = مجال الرؤية
Master Volume = مستوى الصوت العام
Music Volume = مستوى الموسيقى
Sound Effects = المؤثرات الصوتية
Mouse Sensitivity = حساسية الفأرة
Key Bindings | Keybindings | Keybinds = تخصيص المفاتيح
Keyboard = لوحة المفاتيح
Controller | Gamepad = يد التحكم
Move Forward = التحرك للأمام
Move Backward | Move Back = التحرك للخلف
Move Left = التحرك لليسار
Move Right = التحرك لليمين
Look Up = النظر لأعلى
Look Down = النظر لأسفل
Look Left = النظر لليسار
Look Right = النظر لليمين
Jump = القفز
Sprint = الركض السريع
Crouch = الانحناء
Interact = تفاعل
Reload = إعادة التلقيم
Left Stick = العصا اليسرى
Left Stick Up = العصا اليسرى لأعلى
Left Stick Down = العصا اليسرى لأسفل
Left Stick Left = العصا اليسرى لليسار
Left Stick Right = العصا اليسرى لليمين
Left Stick Click | Left Stick Press = ضغط العصا اليسرى
Right Stick = العصا اليمنى
Right Stick Up = العصا اليمنى لأعلى
Right Stick Down = العصا اليمنى لأسفل
Right Stick Left = العصا اليمنى لليسار
Right Stick Right = العصا اليمنى لليمين
Right Stick Click | Right Stick Press = ضغط العصا اليمنى
Left Mouse Button = زر الفأرة الأيسر
Right Mouse Button = زر الفأرة الأيمن
Middle Mouse Button = زر الفأرة الأوسط
Start = بدء
Start a New Game = بدء لعبة جديدة
Load = تحميل
Saved Games = الألعاب المحفوظة
Saving Game = جارٍ حفظ اللعبة
Loading Game = جارٍ تحميل اللعبة
Game Saved = تم حفظ اللعبة
Game Not Saved = لم تُحفظ اللعبة
Autosave | Auto Save = الحفظ التلقائي
Autosaving = جارٍ الحفظ التلقائي
Quick Save | Quicksave = حفظ سريع
Quick Load | Quickload = تحميل سريع
Save Slot = خانة الحفظ
Empty Slot | Slot Empty = خانة فارغة
Slot 1 = الخانة 1
Slot 2 = الخانة 2
Slot 3 = الخانة 3
Slot 4 = الخانة 4
Slot 5 = الخانة 5
Overwrite = استبدال
Overwrite Save = استبدال الحفظ
Save and Quit to Desktop = حفظ وخروج إلى سطح المكتب
Back to Game | Return to Game = العودة إلى اللعبة
Checkpoint = نقطة حفظ
Load Checkpoint | Load Last Checkpoint = تحميل آخر نقطة حفظ
Restart Checkpoint = الإعادة من نقطة الحفظ
Restart = إعادة التشغيل
Restart Level = إعادة المرحلة
Respawn = العودة للحياة
You Died = لقد مت
Discard = تجاهل
Revert | Revert Changes = تراجع عن التغييرات
Unsaved Changes = تغييرات غير محفوظة
Dismiss = تجاهل
Keep = احتفاظ
Submit | Send = إرسال
Sending = جارٍ الإرسال
Warning = تحذير
Help = المساعدة
Feedback = الملاحظات
Troubleshooting = حل المشكلات
Early Access = الوصول المبكر
HUD = واجهة اللعب
Show HUD = إظهار واجهة اللعب
Crosshair | Reticle = مؤشر التصويب
General = عام
Display = العرض
Advanced = متقدم
Preset = الإعداد المسبق
Custom = مخصص
Automatic | Auto = تلقائي
Default = افتراضي
Very Low = منخفض جدًا
Low = منخفض
Medium = متوسط
High = عالٍ
Very High = عالٍ جدًا
Ultra = فائق
Easy = سهل
Normal = عادي
Hard = صعب
Very Hard = صعب جدًا
Creative = إبداعي
Hardcore = هاردكور
Quality = الجودة
High Quality = جودة عالية
Graphics Quality = جودة الرسوميات
Graphics Settings | Video Settings = إعدادات الرسوميات
Audio Settings | Sound Settings = إعدادات الصوت
Display Settings = إعدادات العرض
Game Settings = إعدادات اللعبة
Display Mode | Window Mode = وضع العرض
Borderless Fullscreen | Fullscreen Borderless | Borderless Windowed | Fullscreen Windowed | Windowed Fullscreen = ملء الشاشة بلا حدود
Aspect Ratio = نسبة العرض إلى الارتفاع
Refresh Rate = معدل التحديث
Frame Rate | Framerate | FPS = معدل الإطارات
High Framerate | High Frame Rate = معدل إطارات عالٍ
Frame Rate Limit | Framerate Limit | FPS Limit | FPS Cap | Max FPS | Max Frame Rate = حد معدل الإطارات
Show FPS = إظهار معدل الإطارات
Gamma = جاما
Contrast = التباين
FOV = مجال الرؤية
Motion Blur Quality = جودة ضبابية الحركة
Anti-Aliasing | Antialiasing = تنعيم الحواف
Anti-Aliasing Quality = جودة تنعيم الحواف
Anisotropic Filtering = الترشيح متباين الخواص
Shadows = الظلال
Shadow Quality = جودة الظلال
Textures = الخامات
Texture Quality = جودة الخامات
Effects Quality = جودة المؤثرات
Water Quality = جودة المياه
Lighting = الإضاءة
Reflections = الانعكاسات
Screen Space Reflections = انعكاسات مساحة الشاشة
Ambient Occlusion = الإطباق المحيطي
Depth of Field = عمق المجال
Bloom = التوهج
Lens Flare = توهج العدسة
Lens Dirt = اتساخ العدسة
Film Grain = حبيبات الفيلم
Color Grading = تدريج الألوان
Chromatic Aberration = الزيغ اللوني
View Distance | Draw Distance = مسافة الرؤية
Level of Detail = مستوى التفاصيل
Render Scale | Resolution Scale = مقياس دقة العرض
VR Render Scale = مقياس دقة عرض VR
UI Scale = حجم الواجهة
HUD Scale = حجم واجهة اللعب
Ray Tracing = تتبع الأشعة
Colorblind Mode | Color Blind Mode = وضع عمى الألوان
Camera Shake | Screen Shake = اهتزاز الشاشة
Volume = مستوى الصوت
SFX = المؤثرات الصوتية
SFX Volume | Effects Volume | Sound Effects Volume = مستوى المؤثرات الصوتية
Voice | Voices = الأصوات
Voice Volume = مستوى الأصوات
Voice Chat = الدردشة الصوتية
Dialogue Volume | Dialog Volume = مستوى الحوار
Ambient Volume | Ambience Volume = مستوى الأصوات المحيطة
Mute = كتم الصوت
Unmute = إلغاء كتم الصوت
Input = الإدخال
Mouse = الفأرة
Bindings = تخصيص المفاتيح
Primary = أساسي
Secondary = ثانوي
No Input Assigned | Unbound | Not Bound = غير معيّن
Press Button | Press a Button = اضغط الزر
Sensitivity = الحساسية
Look Sensitivity = حساسية النظر
Camera Sensitivity = حساسية الكاميرا
Controller Sensitivity | Gamepad Sensitivity = حساسية يد التحكم
Aim Sensitivity = حساسية التصويب
Horizontal Sensitivity = الحساسية الأفقية
Vertical Sensitivity = الحساسية العمودية
Invert Y | Invert Y-Axis = عكس المحور الرأسي
Invert X | Invert X-Axis = عكس المحور الأفقي
Invert Look = عكس اتجاه النظر
Invert Look Axis = عكس محور النظر
Invert Mouse = عكس الفأرة
Deadzone | Dead Zone = المنطقة الميتة
Sticks Min Deadzone = الحد الأدنى للمنطقة الميتة للعصوين
Sticks Max Deadzone = الحد الأقصى للمنطقة الميتة للعصوين
Vibration | Controller Vibration = الاهتزاز
Aim Assist = مساعدة التصويب
Enable Controller | Enable Gamepad = تفعيل يد التحكم
Controller Disconnected = انقطع اتصال يد التحكم
Toggle = تبديل
Hold = ضغط مطوّل
Press to Toggle = اضغط للتبديل
Hold to Run = اضغط مطولًا للركض
Hold to Walk = اضغط مطولًا للمشي
Move = التحرك
Look = النظر
Move Up = التحرك لأعلى
Move Down = التحرك لأسفل
Auto Move = التحرك التلقائي
Run = الركض
Walk = المشي
Climb = التسلق
Climb Up = التسلق لأعلى
Climb Down = النزول
Prone = الانبطاح
Aim = التصويب
Shoot = إطلاق النار
Attack = الهجوم
Use = استخدام
Drop = إسقاط
Equip = تجهيز
Unequip = إلغاء التجهيز
Pick Up = التقاط
Take Item = أخذ العنصر
Take Picture = التقاط صورة
Repair = إصلاح
Repair Tool = أداة الإصلاح
Cycle Next = الانتقال إلى التالي
Cycle Previous = الانتقال إلى السابق
Rotate Item Left = تدوير العنصر لليسار
Rotate Item Right = تدوير العنصر لليمين
Inventory Full = المخزون ممتلئ
Map = الخريطة
Compass = البوصلة
Furniture and Decor = الأثاث والديكور
Farming = الزراعة
Hatch = فتحة دخول
Moonpool | Moon Pool = حوض القمر
Divisional = فواصل داخلية
Nook = ركن
Standard Elements = عناصر أساسية
Mouse Wheel Up = عجلة الفأرة لأعلى
Mouse Wheel Down = عجلة الفأرة لأسفل
Left Shift = مفتاح Shift الأيسر
Right Shift = مفتاح Shift الأيمن
Left Control | Left Ctrl = مفتاح التحكم الأيسر
Right Control | Right Ctrl = مفتاح التحكم الأيمن
Left Bracket = القوس الأيسر
Right Bracket = القوس الأيمن
A Button = زر A
B Button = زر B
X Button = زر X
Y Button = زر Y
L Button = زر L
R Button = زر R
Left Bumper = الزر العلوي الأيسر
Right Bumper = الزر العلوي الأيمن
Left Trigger = الزناد الأيسر
Right Trigger = الزناد الأيمن
D-Pad = أزرار الاتجاهات
D-Pad Up = زر الاتجاه لأعلى
D-Pad Down = زر الاتجاه لأسفل
D-Pad Left = زر الاتجاه لليسار
D-Pad Right = زر الاتجاه لليمين
Up Button = الزر العلوي
Down Button = الزر السفلي
Left Button = الزر الأيسر
Right Button = الزر الأيمن
Back Button = زر الرجوع
Start Button = زر البدء
Menu Button = زر القائمة
Cross Button = زر الإكس
Circle Button = زر الدائرة
Triangle Button = زر المثلث
Square Button = زر المربع
Shaders = المظلّلات
Shader = مظلّل
Shading = التظليل
Host Multiplayer = استضافة لعب جماعي
Co-op = اللعب التعاوني
Viral = فيروسي
"""

# These keep their meaning inside a sentence. Not "Checkpoint", which guards also have, "Shading", which
# trees do, or "FPS", which is not a rate in "60 FPS".
_ANYWHERE = """
Shaders, Shader, Early Access, Singleplayer, Single Player, Multiplayer, Host Multiplayer, Co-op, Viral,
Anti-Aliasing, Antialiasing, Ray Tracing, Motion Blur, VSync, V-Sync, Field of View, Frame Rate, Framerate,
Autosave, Respawn, Subtitles
"""


def _key(text: str) -> str:
    """"Save&Quit", "SAVE & QUIT" and "Save and quit" are one label, and so are "Décor" and "Decor"."""
    text = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    return re.sub(r"[\s\-]+", " ", text.replace("’", "'").replace("&", " and ")).strip().casefold()


TERMS = {
    _key(name): arabic.strip()
    for line in _TERMS.strip().splitlines()
    for names, arabic in [line.split(" = ")]
    for name in names.split("|")
}
_COMMON = [  # the longest first, so that "Host Multiplayer" is not "Multiplayer"
    (re.compile(rf"(?<!\w){re.sub(' ', r'[\\s-]+', key)}(?!\w)", re.IGNORECASE), TERMS[key])
    for key in sorted(map(_key, _ANYWHERE.split(",")), key=len, reverse=True)
]
_SIGNS = {"?": "؟", "؟": "؟"}
_LABEL = re.compile(r"(?P<text>.*?)(?P<sign>\s*(?:\.{1,3}|[…:!?]))?", re.DOTALL)
# Around a label, markup such as <b> may stay where it is. A variable is part of a sentence.
_AROUND = re.compile(r"((?:⟦\d+⟧|\s)*)(.*?)((?:⟦\d+⟧|\s)*)", re.DOTALL)


def label(text: str, tokens: tuple[str, ...] = (), glossary: list[dict] = ()) -> str | None:
    """The Arabic for a text that is nothing but a menu label, or None. `text` has markers for `tokens`."""
    before, core, after = _AROUND.fullmatch(text).groups()
    if any(tokens[int(n)][0] not in "<[\n\r\\" for n in re.findall(r"⟦(\d+)⟧", before + after)):
        return None
    found = _LABEL.fullmatch(core)
    if (key := _key(found["text"])) not in TERMS:
        return None
    own = {_key(t["source"]): t["target"] for t in glossary}
    if _key(core) in own:
        return before + own[_key(core)] + after
    sign = (found["sign"] or "").strip()
    if key in own:
        arabic = own[key]
    elif any(re.search(rf"(?<!\w){re.escape(term)}(?!\w)", key) for term in own):
        return None  # the user has a word of their own for a part of it
    else:
        arabic = TERMS[key]
    return before + arabic + _SIGNS.get(sign, sign) + after


def common(text: str, glossary: list[dict] = ()) -> list[dict]:
    """The words in a text that have the same Arabic everywhere, as glossary terms. Whatever the user's own
    glossary says about a part of the text goes first."""
    for term in glossary:
        text = re.sub(rf"(?<!\w){re.escape(term['source'])}(?!\w)", "|", text, flags=re.IGNORECASE)
    found = []
    for pattern, arabic in _COMMON:
        if match := pattern.search(text):
            source = " ".join(match[0].split())
            found.append({"id": source.casefold(), "source": source, "target": arabic, "kind": "", "gender": "", "notes": ""})
            text = pattern.sub("|", text)
    return found


# What the name of a string says about it, the surest first
_KINDS = (
    ({"button", "btn"}, "the text on a button"),
    ({"option", "options", "setting", "settings", "toggle", "slider", "dropdown", "checkbox"}, "a setting in the options menu"),
    ({"keybind", "keybinding", "keybindings", "binding", "hotkey"}, "an action in the list of controls"),
    ({"menu", "mainmenu", "pausemenu", "submenu"}, "a label in a menu"),
    ({"hud"}, "a short label on the screen during play"),
    ({"tab"}, "the title of a tab"),
    ({"achievement", "achievements", "trophy"}, "the name or text of an achievement"),
)  # fmt: skip


def hint(key: str, text: str) -> str:
    """What kind of label a short text is, if its name in the game's file says so. The name itself is
    never passed on, as a small model might copy it."""
    if not 1 <= len(re.findall(r"[^\W_]+", re.sub(r"⟦\d+⟧", " ", text))) <= 3:
        return ""
    parts = re.sub(r"([a-z\d])([A-Z])|([A-Z])([A-Z][a-z])", r"\1\3 \2\4", key)
    words = {word.casefold() for word in re.findall(r"[^\W\d_]+", parts)}
    if words & {"controller", "gamepad", "joystick"} and words & {"button", "stick", "trigger", "bumper"}:
        return "the name of a button or stick on a game controller"
    return next((kind for names, kind in _KINDS if names & words), "")
