<div align="center">

<img src="build/logo.png" alt="Dhad ضاد" width="150">

# ضاد · Dhad

**ألعابك بالعربية: ترجمة مباشرة على الشاشة، وترجمة ملفات اللعبة نفسها.**

Play your games in Arabic: live on-screen translation, and a patcher for the game's own files.

[![Download](https://img.shields.io/github/v/release/Zaid1xl/dhad?label=%D8%AA%D8%AD%D9%85%D9%8A%D9%84%20%7C%20Download&style=for-the-badge&color=d6c5b0&labelColor=1f1d1a)](https://github.com/Zaid1xl/dhad/releases/latest)

![Windows 10/11](https://img.shields.io/badge/Windows-10%20%7C%2011-36322d?style=flat-square)
![Version](https://img.shields.io/github/package-json/v/Zaid1xl/dhad?style=flat-square&color=36322d&label=version)
![Downloads](https://img.shields.io/github/downloads/Zaid1xl/dhad/total?style=flat-square&color=36322d)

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
- **ترجمة ملفات اللعبة:** تترجم ملفات النصوص (<span dir="ltr">`JSON`</span>، <span dir="ltr">`CSV`</span>، <span dir="ltr">`XML`</span>، <span dir="ltr">`INI`</span>، <span dir="ltr">`PO`</span>، <span dir="ltr">`SRT`</span>، وغيرها)، وتراجعها جنبًا إلى جنب، ثم تثبّتها. تُحفظ نسخة أصلية من كل ملف قبل تغييره، ويمكنك استعادتها متى شئت.
- **إصلاح الخطوط:** يستبدل خطوط اللعبة التي لا تدعم العربية، ويصلح الحروف المقطّعة والمعكوسة في المحركات القديمة.
- **تصدير ملف `ZIP`:** شارك التعريب مع أصدقائك في ملف واحد.
- **المحرك الذي يناسبك:** مجاني فوري، أو مجاني دون إنترنت، أو `Ollama` على جهازك، أو بمفتاحك من `Claude` أو `OpenAI` أو `Gemini`.
- **ألعاب `Xbox`:** افتح اللعب عن بُعد (`Remote Play`) في تطبيق `Xbox`، ثم اختر نافذته.
- **حماية أكواد اللعبة:** تبقى الرموز مثل `{0}` أو `<color>` كما هي، ومعها قاموس لأسماء الشخصيات والأماكن.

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
- النصوص المضغوطة داخل ملفات `Unity` أو `Unreal` تحتاج إلى استخراجها أولًا بأداة مثل `UABEA` أو `UnrealLocres`.
- عدّل ملفات الألعاب التي تملكها فقط، وتجنّب ذلك في الألعاب الجماعية المحمية من الغش.

### المطوّر

**زيد درويش** · [GitHub](https://github.com/Zaid1xl)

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
- **Game file patcher.** Translates text files (JSON, CSV, XML, INI, PO, SRT and more), lets you review them side by
  side, and installs them. Every original is backed up first and can be restored.
- **Font patcher.** Replaces fonts that have no Arabic, and fixes separated or reversed letters in older engines.
- **ZIP export.** Share a finished translation as one file.
- **Your choice of engine.** Instant free, free offline, Ollama on your PC, or Claude, OpenAI and Gemini with your key.
- **Xbox games.** Open Remote Play in the Xbox app and choose its window.
- **Safe with game code.** Tags such as `{0}` and `<color>` are kept intact, and a glossary keeps names consistent.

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
- Text packed inside Unity or Unreal archives must be exported first with a tool such as UABEA or UnrealLocres.
- Only change files of games you own, and avoid it in multiplayer games with anti-cheat.

### For developers

Electron, React and TypeScript, with a Python (FastAPI) service. How to run, build and release it, and how it works
inside: [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md).

### Credits

Made by **Zaid Darweesh** · [GitHub](https://github.com/Zaid1xl)

Built with [RapidOCR](https://github.com/RapidAI/RapidOCR), [OPUS-MT](https://github.com/Helsinki-NLP/Opus-MT)
(University of Helsinki, CC BY 4.0), [CTranslate2](https://github.com/OpenNMT/CTranslate2), and the fonts Cairo, Tajawal
and IBM Plex Sans Arabic (SIL OFL). Game screenshots show the demo game included in this repository.
