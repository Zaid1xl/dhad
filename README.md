<div align="center">

<img src="build/logo.png" alt="Dhad ضاد" width="150">

# ضاد · Dhad

**ألعابك بالعربية: ترجمة مباشرة على الشاشة، وترجمة ملفات اللعبة نفسها.**

Play your games in Arabic: live on-screen translation, and a patcher for the game's own files.

[![Download](https://img.shields.io/github/v/release/Zaid1xl/dhad?label=%D8%AA%D8%AD%D9%85%D9%8A%D9%84%20%7C%20Download&style=for-the-badge&color=d6c5b0&labelColor=1f1d1a)](https://github.com/Zaid1xl/dhad/releases/latest)

[![Total downloads](https://img.shields.io/github/downloads/Zaid1xl/dhad/total?label=%D8%A7%D9%84%D8%AA%D8%AD%D9%85%D9%8A%D9%84%D8%A7%D8%AA%20%7C%20Downloads&style=for-the-badge&color=aec48f&labelColor=1f1d1a)](https://github.com/Zaid1xl/dhad/releases)

![Windows 10/11](https://img.shields.io/badge/Windows-10%20%7C%2011-36322d?style=flat-square)
![Version](https://img.shields.io/github/package-json/v/Zaid1xl/dhad?style=flat-square&color=36322d&label=version)

[العربية](#العربية) · [English](#english)

<img src="docs/screenshots/overlay.png" alt="ترجمة عربية مباشرة فوق لعبة · Live Arabic subtitles over a game" width="820">

</div>

<div dir="rtl">

## العربية

**ضاد** برنامج مجاني لنظام `Windows` يترجم الألعاب من الإنجليزية إلى العربية. يعمل فور تثبيته، دون حساب أو مفتاح.

### المزايا

- **ترجمة مباشرة على الشاشة:** اختر نافذة اللعبة، فتظهر الترجمة العربية فوق الحوار أثناء اللعب.
- **وضع كامل الشاشة:** يترجم كل نص إنجليزي في نافذة اللعبة باستمرار، ويضع كل ترجمة فوق نصها. للحوارات السريعة اختر "منطقة محددة".
- **لقطة كاملة بضغطة `Alt+T`:** تترجم كل ما على الشاشة، مثل القوائم والمهارات والرسائل.
- **ترجمة ملفات اللعبة** (`Game File Localization`)**:** تترجم ملفات النصوص (<span dir="ltr">`JSON`</span>، <span dir="ltr">`CSV`</span>، <span dir="ltr">`XML`</span>، <span dir="ltr">`INI`</span>، <span dir="ltr">`PO`</span>، <span dir="ltr">`SRT`</span>، <span dir="ltr">`TXT`</span>، وغيرها)، وتراجعها جنبًا إلى جنب، ثم تثبّتها. تُحفظ نسخة أصلية من كل ملف قبل تغييره، ويمكنك استعادتها متى شئت.
- **ألعاب `Unreal Engine`:** يقرأ ضاد ملفات <span dir="ltr">`.locres`</span> حتى داخل أرشيف <span dir="ltr">`.pak`</span>، ويضيف الترجمة في ملف <span dir="ltr">`_P.pak`</span> منفصل دون المساس بملفات اللعبة الأصلية. ويضيف الحروف العربية تلقائيًا إلى خطوط اللعبة التي تفتقر إليها. لا تحتاج إلى أي أداة أخرى.
- **وصل الحروف واتجاه النص** (`Arabic Reshaping & BiDi/RTL`)**:** يصل الحروف المقطّعة ويصحح النص المعكوس في المحركات القديمة التي لا تدعم العربية.
- **مصحح الخطوط** (`Font Patcher`)**:** يستبدل خطوط اللعبة التي تفتقر إلى الحروف العربية، سواء كانت ملفات مستقلة أو داخل ملفات ألعاب `Unity`، بما فيها خطوط `TextMeshPro`. تُحفظ نسخة من كل ملف قبل تغييره.
- **تصدير ملف `ZIP`:** شارك التعريب مع أصدقائك في ملف واحد.
- **المحرك الذي يناسبك:** مجاني فوري، أو مجاني دون إنترنت، أو `Ollama` على جهازك، أو بمفتاحك من `Claude` أو `OpenAI` أو `Gemini`.
- **المحاكيات** (`Emulators`)**:** ترجمة مباشرة لألعاب `Nintendo` أو `PlayStation` أو غيرها داخل أي محاكي، في وضع النافذة أو النافذة بلا حدود (`Windowed / Borderless`).
- **ألعاب `Xbox`:** افتح اللعب عن بُعد (`Remote Play`) في تطبيق `Xbox`، ثم اختر نافذته.
- **حماية أكواد اللعبة:** تبقى الرموز مثل `{0}` أو `<color>` كما هي، ومعها قاموس لأسماء الشخصيات والأماكن.

### استهلاك الجهاز

| الاستخدام | المحرك المناسب | ذاكرة كرت الشاشة (`VRAM`) |
|:---|:---|:---|
| الترجمة المباشرة أثناء اللعب | المجاني الفوري أو المجاني دون إنترنت | لا يستهلك منها شيئًا |
| الترجمة المباشرة بنموذج على جهازك | نموذج `Ollama` خفيف مثل `qwen2.5:3b` أو `gemma2:2b` | نحو 2 إلى 3 غيغابايت |
| ترجمة ملفات اللعبة قبل اللعب | نموذج `Ollama` أكبر مثل `qwen2.5:7b` | نحو 5 غيغابايت أو أكثر |

### لقطات من البرنامج

| الترجمة المباشرة | ملفات اللعبة |
|:---:|:---:|
| <img src="docs/screenshots/live-ar.png" alt="شاشة الترجمة المباشرة"> | <img src="docs/screenshots/editor-ar.png" alt="محرر ترجمة ملفات اللعبة"> |
| **نماذج `Ollama`** | **حول البرنامج** |
| <img src="docs/screenshots/ollama-ar.png" alt="اختيار نموذج Ollama"> | <img src="docs/screenshots/about-ar.png" alt="صفحة حول"> |

**لقطة `Alt+T` لقائمة كاملة:**

<img src="docs/screenshots/snapshot.png" alt="ترجمة قائمة كاملة بضغطة واحدة">

### التحميل والتثبيت

1. افتح [صفحة أحدث إصدار](https://github.com/Zaid1xl/dhad/releases/latest) ثم حمّل ملف التثبيت `Dhad-Setup`.
2. شغّل الملف واتبع الخطوات. لا يحتاج إلى صلاحيات المسؤول ولا إلى برامج أخرى.
3. افتح ضاد، واختر نافذة اللعبة، ثم اضغط زر البدء.

> ⚠️ **قد تظهر رسالة `Windows protected your PC`.** سببها أن المُثبّت غير موقّع رقميًا بعد. اضغط `More info` (مزيد من المعلومات)، ثم `Run anyway` (تشغيل على أي حال). حمّل البرنامج من هذه الصفحة فقط.

**التحديثات:** يخبرك ضاد عند صدور إصدار جديد، ولا يُحمّل شيئًا حتى تختار ذلك. يمكنك إيقاف التحقق التلقائي من الإعدادات.

### قبل أن تبدأ

- شغّل اللعبة في وضع **النافذة** أو **النافذة بلا حدود**، فلا يمكن الرسم فوق وضع ملء الشاشة الحصري.
- المحرك المجاني الفوري يرسل نصوص اللعبة إلى `Google Translate` أو `MyMemory`، وله حد يومي. لإبقاء النص على جهازك اختر المحرك دون إنترنت أو `Ollama`.
- بعض الألعاب تحفظ نصوصها داخل أرشيف لا يمكن تعديله، مثل ملفات <span dir="ltr">`.assets`</span> في `Unity` أو <span dir="ltr">`.utoc`</span> في `Unreal`. يخبرك ضاد بذلك، والحل هو الترجمة المباشرة.
- إذا ظهرت العربية داخل اللعبة على شكل <span dir="ltr">`???`</span> أو مربعات، فخط اللعبة لا يحتوي على حروف عربية، وليست الترجمة فاشلة. استبدله من تبويب **الخطوط**.
- عدّل ملفات الألعاب التي تملكها فقط، وتجنّب ذلك في الألعاب الجماعية المحمية من الغش.

### المطوّر

**زيد درويش** · [GitHub](https://github.com/Zaid1xl)

**الرخصة:** ضاد برنامج حر مفتوح المصدر برخصة [`GPL-3.0`](LICENSE). تراخيص المكونات الأخرى في [هذا الملف](THIRD_PARTY_LICENSES.md).

أعجبك ضاد؟ ادعمه بنجمة ⭐ أو [أبلغ عن مشكلة](https://github.com/Zaid1xl/dhad/issues/new).

</div>

---

## English

**Dhad** is a free Windows app that translates games from English into Arabic. It works right after installing,
with no account and no key.

### Features

- **Live screen translation.** Choose the game's window, and Arabic subtitles appear over the dialogue as you play.
- **Full Screen mode.** Keeps translating all English text in the game window, each label over its own text. For fast
  dialogue, choose Selected region.
- **Snapshot with `Alt+T`.** Translates everything on screen at once: menus, skills, letters.
- **Game file patcher.** Translates text files (JSON, XML, CSV, INI, PO, SRT, TXT and more), lets you review them side by
  side, and installs them. Every original is backed up first and can be restored.
- **Unreal Engine support.** Reads `.locres` text, also inside `.pak` archives, and adds the Arabic as a separate
  `_P.pak` patch. The game's own archives are never changed, and no other tool is needed. Fonts
  of the game without Arabic letters get them automatically.
- **Arabic reshaping and BiDi/RTL support.** Joins disconnected letters and corrects reversed text in older engines
  that cannot display Arabic.
- **Font patcher.** Replaces the game's fonts that have no Arabic letters, as separate files or inside the files of
  Unity games, TextMeshPro fonts included. Every file is backed up before it is changed.
- **ZIP export.** Share a finished translation as one file.
- **Your choice of engine.** Instant free, free offline, Ollama on your PC, or Claude, OpenAI and Gemini with your key.
- **Emulators.** Live translation for Nintendo, PlayStation and other games in any emulator that runs windowed or
  borderless.
- **Xbox games.** Open Remote Play in the Xbox app and choose its window.
- **Safe with game code.** Tags such as `{0}` and `<color>` are kept intact, and a glossary keeps names consistent.

### What it uses

| For | Engine | Graphics memory (VRAM) |
|:---|:---|:---|
| Live translation while you play | Instant free or free offline | None |
| Live translation with a model on your PC | A light Ollama model such as `qwen2.5:3b` or `gemma2:2b` | About 2 to 3 GB |
| Translating game files before you play | A larger Ollama model such as `qwen2.5:7b` | About 5 GB or more |

### Screenshots

| Live translation | Game files |
|:---:|:---:|
| <img src="docs/screenshots/live-en.png" alt="Live translation screen"> | <img src="docs/screenshots/editor-en.png" alt="Side-by-side editor for game files"> |
| **Ollama models** | **About** |
| <img src="docs/screenshots/ollama-en.png" alt="Choosing an Ollama model"> | <img src="docs/screenshots/about-en.png" alt="About page"> |

### Download and install

1. Open the [latest release](https://github.com/Zaid1xl/dhad/releases/latest) and download the `Dhad-Setup` `.exe`.
2. Run it and follow the steps. It needs no administrator rights and nothing else installed.
3. Open Dhad, choose the game's window and press Start.

> [!IMPORTANT]
> **Windows may show "Windows protected your PC"**, because the installer is not digitally signed yet. Choose
> **More info**, then **Run anyway**. Only download Dhad from this page.

**Updates:** Dhad tells you when a new version is out, and downloads nothing until you choose to. The automatic check
can be turned off in Settings.

### Good to know

- Run the game **windowed** or **borderless**. Nothing can be drawn over exclusive full screen.
- The instant free engine sends game text to Google Translate or MyMemory, and has a daily limit. To keep text on
  your PC, use the offline engine or Ollama.
- Some games keep their text in archives that cannot be changed, such as Unity's `.assets` or Unreal's `.utoc`. Dhad
  tells you when that is the case. Use live translation for them.
- If Arabic shows as `???` or boxes inside the game, the game's font has no Arabic letters. The translation is fine.
  Replace the font on the **Fonts** tab.
- Only change files of games you own, and avoid it in multiplayer games with anti-cheat.

### For developers

Electron, React and TypeScript, with a Python (FastAPI) service. How to run, build and release it, and how it works
inside: [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md).

### Credits

Made by **Zaid Darweesh** · [GitHub](https://github.com/Zaid1xl)

Built with [RapidOCR](https://github.com/RapidAI/RapidOCR), [OPUS-MT](https://github.com/Helsinki-NLP/Opus-MT)
(University of Helsinki, CC BY 4.0), [CTranslate2](https://github.com/OpenNMT/CTranslate2), and the fonts Cairo, Tajawal
and IBM Plex Sans Arabic (SIL OFL). Game screenshots show the demo game included in this repository.

### License

Dhad is free software under the [GNU General Public License v3.0](LICENSE). Bundled components keep their own licenses:
see [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md).
