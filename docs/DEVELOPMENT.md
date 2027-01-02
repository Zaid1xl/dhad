# Developing Dhad

How to run, build and release the app, and how it works inside. For downloading and using it, see the
[README](../README.md).

## Release a new version

```
npm version patch --no-git-tag-version    # 1.0.0 becomes 1.0.1. Or edit "version" in package.json
npm test
npm run build:exe                         # writes dist/Dhad-Setup-1.0.1.exe, in a few minutes
```

Running the new installer over the old version updates it and keeps all data.

### Let people update from inside the app

The app asks GitHub for the newest release about 5 seconds after it starts and every 6 hours, unless that is turned
off in Settings. A newer one shows a banner and a dot on "About", where its installer can be downloaded. A failed
automatic check says nothing. "Check for updates" on the same page asks at once.

1. The repository is `GITHUB_REPO` in `app/app-links.ts`. It must be public. A fork that publishes its own versions
   should change it.
2. For each version, push the code, then copy `docs/release-notes-template.md`, replace `VERSION`, write what is new,
   and publish with the installer attached. Drafts and pre-releases are not offered.

   ```
   gh release create v1.3.2 dist/Dhad-Setup-1.3.2.exe --title "Dhad 1.3.2 · ضاد" --notes-file notes.md
   ```

   In the notes, keep the Arabic inside `<div dir="rtl">` with a blank line after it and before `</div>`, or GitHub
   shows it left to right. Put English words in backticks, and never attach `و` to them.
   Put `أو` between English words in a row: with only commas between them, browsers reverse their order.

A release without an attached installer opens its page in the browser instead. The app
downloads only from the same repository, and compares the file with the size and SHA-256 that GitHub reports.

When you add a package, add its license to `THIRD_PARTY_LICENSES.md`. It must be compatible with the GPL 3.

`build:exe` builds the interface, puts Python and every package into `dist/python`
(`build/make_backend.py`), checks that they work alone, and packs everything with the settings in
`electron-builder.yml`. Never change `appId` there, or Windows treats the next version as another program.

To change the logo, replace `build/logo.png` and run `npm run icons`. The positions at the top of
`build/make_icons.py` belong to the current picture.

## Run it from source

Needs [Node.js](https://nodejs.org) 22.12 or later and [uv](https://docs.astral.sh/uv/) (`winget install astral-sh.uv`).
uv fetches Python itself.

```
npm run setup     # once: Node packages, Electron, Python and its packages
npm run dev       # development, with live reload of the interface
npm start         # production build, run locally
npm run demo      # a pretend game, for trying the live overlay
npm run sample    # a tiny game with real files, for trying the file patcher
npm test          # all tests: test:app for the update checker, test:backend for the service
npm run typecheck
npm run build:exe # the Windows installer
```

It translates right away with the free engine. Settings also offers a free offline engine, which has
no limits after one download. For the best quality, open Settings, choose
"Professional", paste a key (or pick Ollama, which needs none) and press "Connect". The free engine
stays in use until the other one works. After pulling new code, run `npm run setup` again.

## Engines

| | Free instant | Free offline | Professional (Claude, OpenAI, Gemini, Ollama) |
|---|---|---|---|
| Needs | Internet | One 482 MB download, 250 MB on disk | An API key, or Ollama |
| Source language | English | English | Any Latin-script language |
| Uses | Tags, glossary, saved translations | The same | Also style, speaker, game notes and conversation memory |
| Limits | Those of Google Translate and MyMemory | None | Those of your account |
| Game text goes to | Google or MyMemory | Nowhere | The vendor, or nowhere with Ollama |

The free engine asks Google Translate, through `deep-translator`, and MyMemory when Google declines.
Neither is guaranteed: Google blocks some networks altogether, and MyMemory allows about 5,000
characters a day (50,000 with an email, under Settings, Advanced). A service that declines is left
alone for 10 to 60 minutes. Game text is sent to these services.

The offline engine runs [OPUS-MT tc-big en-ar](https://huggingface.co/Helsinki-NLP/opus-mt-tc-big-en-ar)
by the University of Helsinki (CC BY 4.0) on 4 processor threads, and uses roughly 300 MB of memory. A stopped
download continues where it left off. It translates one sentence at a time, so it guesses gender, and
short interface words can come out wrong ("HP"). Put those in the glossary.

### Ollama

Choose Ollama under "Professional". The page installs it if it is missing (with winget, in a window you can
watch), starts it, and offers models in two tiers with their size: light ones for live translation, larger ones for
files. Choosing one that is not there yet shows a
download button, and the model is used as soon as it is ready. "Custom model" takes any name from
[ollama.com/library](https://ollama.com/library). The list is `CATALOG` in `backend/taarib/ollama_setup.py`, and
its descriptions are the `model_*` strings.

If Dhad started Ollama, it stops it when it closes. One that was already running is left alone.

**Speed.** Ollama answers one request at a time unless it was started with `OLLAMA_NUM_PARALLEL`. For more than about
1,500 letters, Dhad therefore starts a second, temporary Ollama with 4 slots on a private port of this PC
(`ollama_fast.py`), unloads the model from the first one, and ends the second one after the batch. It uses the normal
Ollama instead if the model does not fit in graphics memory with 4 slots, if the address is another PC, or if anything
goes wrong. Live translation comes first: starting it ends the second Ollama. 6 slots were no faster than 4.

Up to 12 short texts (60 letters each, 400 together) go into one request, and each answer is held to a pattern of
Arabic letters, its own markers and the abbreviations of the original. Lists of 16, or with longer texts, were faster
still, but answers changed places or lost a sentence. The brief and the examples stand first and never change, so Ollama
reads them only once.

**Long texts.** A small model gets each paragraph on its own (`parts.py`), and the line breaks and heading numbers
between them never reach it. Only a paragraph that failed is asked for again, then in parts of a few sentences, then
sentence by sentence. If one still fails, the others are kept until Dhad closes, so the next try is short.

Short lines without tags go 6 to a request. A wrong reply for such a list is not repaired: each line is asked again
alone. Texts over 40 letters are held to a pattern that allows Arabic, the tags, and the names and signs of the
original, but no diacritics. The last attempt is always free of the pattern. `quality.py` refuses replies that repeat
themselves, pile up diacritics, contain letters of a third language, or leave out most of a text.

## Live overlay

1. Run the game in **windowed or borderless** mode. Nothing can be drawn over exclusive full screen.
   For Xbox, open Remote Play in the Xbox app, or your capture card's preview window.
2. In "Live translation", choose the window, and what to translate. "Full screen" labels every English text in the
   window. "Selected region" reads one box, which is faster. "Draw box" marks where the subtitles are, and is
   remembered for each program. Without one, the lower part of the window is read.
3. Press "Start", or `Alt+L` in the game.

| Hotkey | Does |
|---|---|
| `Alt+L` | Start or stop live translation, on the last window used or else the one in front |
| `Alt+P` | Pause or resume |
| `Alt+F` | Read and translate the current line again, ignoring the saved translation (your own edits stay) |
| `Alt+T` | Snapshot: translate all text in the window in front. `Alt+T` or `Esc` closes it |
| `Alt+B` | Draw the subtitle region on the window in front |

All can be changed under Advanced. Pause and force are only taken from other programs while live mode runs. If the
game runs as administrator, Dhad must too.

### Try it without a game

Run `npm start`, and in a second terminal `npm run demo`. Choose "Dhad Demo Game" and start. Lines
change every 5 seconds; `Space` holds one, `M` opens a menu for `Alt+T`, `F11` is full screen.

Most of the wait for a subtitle is the engine's reply. If lines arrive late, choose a faster model.

## Game files

1. In "Game files", choose the game's folder. Files with text for the player are found and ticked.
2. Check the estimate and press "Start translating". "Review and edit" shows English and Arabic side by side.
3. "Install and share" puts the Arabic in the game, restores the originals, or exports a .zip for friends.

| Format | Notes |
|---|---|
| `.json` | Also with comments, several languages in one file, and Unreal `.archive` |
| `.csv`, `.tsv` | Columns are recognised and can be changed. Covers Unreal string tables and UnrealLocres exports |
| `.xml`, `.resx` | Text, text attributes, CDATA |
| `.ini`, `.cfg`, `.properties`, `.lang` | `key=value` |
| `.po`, `.pot` | gettext and Unreal's localization export, plurals included |
| `.srt`, `.vtt` | Timing and tags stay |
| `.txt` | Unity: UABEA text dumps and XUnity.AutoTranslator files |
| `.locres` | Unreal, versions 0 to 3, loose or inside a `.pak` |

### Unreal archives

Dhad reads `.pak` versions 1 to 12 with Zlib, Gzip, Zstd, LZ4 or Oodle compression. Installing never changes the game's
archives. It adds `Content/Paks/~mods/Dhad_Arabic_P.pak`, which the engine loads last, and restoring deletes it.

- **Encrypted archives** need the game's AES key (hex or Base64). It is kept in Dhad's database on this PC.
- **Version 12** names files in UTF-8 without a closing zero, while folders keep theirs. Checked against Subnautica 2,
  whose path hashes also match ours. A game with version 12 gets a version 12 patch.
- **Signed archives** (`.sig`) and games with their own checks may ignore the patch. Dhad warns about `.sig` files.
- **Games with IoStore** skip a `.pak` without a `.utoc` and `.ucas` of the same name, so Dhad adds an empty pair
  (`unreal/iostore.py`). Only for tables of version 8 and later; what older Unreal 5 games want is not checked.
- **Assets in IoStore** (`.utoc`, `.ucas`) and text inside Unity's `.assets` cannot be changed. Dhad says so and points to live translation.
- **Oodle** is unpacked by `files/unreal/oodle/unpack.py`, a separate program under the GPL 3 (see `LICENSE.txt` beside
  it), because it uses pyooz. Never import it or `ooz` from the app. `make_backend.py` keeps its source in the package.

**Fonts.** Installing also looks for `.ufont`, `.ttf` and `.otf` files in the archives that have English letters but no
Arabic ones, and adds them to the patch with Arabic letters (`unreal/fonts.py`). The letters come from the game's font
of the nearest weight that has them, or from Cairo. English letters and line height stay. Fonts of the engine, for
emoji and for symbols are left out, and so are `.otf` outlines and variable fonts, which Dhad names on the Install tab.
A shared zip never holds these fonts, since they belong to the game.

### Unity fonts

The "Fonts" tab lists the fonts inside `.assets` files, AssetBundles and `data.unity3d`, and replaces them with
[UnityPy](https://github.com/K0lb3/UnityPy). Each file is rebuilt from its backup, so restoring gives the original bytes.

- **Unity Font** holds a whole `.ttf` or `.otf`, which is exchanged.
- **TMP Dynamic** draws letters from a Unity Font as the game runs. Its tables name letters by their place in the old
  font, so both change together: the tables are emptied and the texture grows to 2048 x 2048.
- **TMP SDF** (static) has only the letters drawn in advance. They stay, and Basic Latin, Arabic and its presentation
  forms are drawn into space added to the texture, with the same padding and distance range.
- Most games do not describe TextMeshPro's classes, so `layouts.py` does. A layout is used only if it reads an asset to
  its last byte and writes the same bytes again. After writing, every other object must be unchanged.
- Addressables can check a CRC-32 of a bundle. `checksum.py` keeps the old one, using unused bytes between objects.
- UnityPy's libraries for sound and packed pictures are left out in `pyproject.toml`. FMOD is not free software.
- Not possible: fonts drawn as pictures, encrypted bundles, files over 1.5 GB, and games that check their own files.

**Arabic looks wrong?** Empty boxes: replace the font on the "Fonts" tab. Separate, reversed letters: turn on
"Legacy engine Arabic fix" and install again. If long sentences then show their lines in the wrong
order, set "Longest line".

### Try it on the sample

`npm run sample` opens a tiny game that draws text like an old engine and reloads when its files change.
In Dhad, choose the `sample-game` folder, add the files, translate, and install: the game shows boxes. Replace
the font: reversed letters. Turn on the legacy fix and update: correct Arabic. "Restore all originals" brings
back the English.

## Stack

| Part | Choice | Why |
|---|---|---|
| Shell and UI | Electron, React, TypeScript | Reliable transparent, always-on-top, click-through windows and global hotkeys on Windows |
| Service | Python, FastAPI | The OCR, screen capture and Arabic shaping libraries for phases 2 and 3 are Python |
| Storage | SQLite (WAL) | One file, no server |
| API keys | Windows Credential Manager | Never in the database, a file or the interface |

## Structure

```
app/
  app-links.ts  The GitHub repository and developer's name
  main/         Electron main process: window, starts the Python service, relays requests
    update-watch.ts  Checks for a new version in the background
    updates.ts  Finds, downloads and checks a new version
    about.ts    What the About page can ask the shell to do
    live.ts     Hotkeys, and which overlay is open
    overlay.ts  One transparent window placed over a game
  preload/      The only bridge between the interface and the main process
  renderer/     React interface
    src/pages/  One file per screen
    src/overlay/  What the overlay windows show: live line, full screen labels, snapshot, region drawing
    src/strings.ts   All Arabic and English text
backend/
  taarib/
    protect.py      Locks variables and tags, verifies them afterwards
    translator.py   Pipeline: protect, look up, translate, verify, remember
    prompts.py      Localization brief and style presets
    providers/      One file per engine. machine.py is shared by the two free ones
    quality.py      Is this a translation at all? Finds repeats, foreign letters, stray diacritics
                    Also finds texts a game garbled on purpose and compass directions (N, SW), which are left
                    as they are
    parts.py        Splits long texts for small models
    ui_terms.py     Fixed Arabic for menu labels, used without an engine, a few words with the same Arabic in every
                    sentence ("Shaders"), sent along only with texts that have them, and what a key says about a label.
                    Part of the app, never written to a glossary, so updates reach everyone and overwrite nothing
    ollama_setup.py   Finds, installs and starts Ollama, and downloads its models
    ollama_fast.py    A second, temporary Ollama that translates 4 texts at once
    offline_model.py  Downloads and converts the offline model
    store.py        SQLite: settings, games, glossaries, translation memory, usage
    api.py          HTTP routes
    live/
      windows.py    Finds windows and their position (Win32)
      capture.py    Reads one window's picture (Windows Graphics Capture)
      diff.py       Has the picture changed? Has the text?
      ocr.py        Reads text (RapidOCR, offline), groups it into blocks
      context.py    The last 4 lines
      watch.py      The loop both live modes share
      session.py    Selected region: one line at a time
      screen.py     Full screen: a label for each text
      service.py    Start, stop, snapshot, events for the shell
      routes.py     HTTP routes under /api/live
    files/
      unreal/       Reads .pak and .locres, and writes the patch
      pace.py       Time left, by letters, from the last 25 strings
      formats/      One parser per format. Each records where a string is, so only that is replaced
      scan.py       Finds files with text in a game's folder
      records.py    Projects, files, strings and patches in SQLite
      service.py    Translate, edit, install, restore, export
      workspace.py  The only code that writes to a game's folder. Backups
      estimate.py   Tokens and cost before a batch
      shaping.py    The legacy engine fix
      fonts.py      Finds, checks and replaces fonts. bundled_fonts/ holds Cairo and Tajawal (OFL)
      unity/        Fonts inside the files of Unity games
      export.py     The .zip with its README
      routes.py     HTTP routes under /api/files
  demo_game.py      The pretend game
  tests/
  tests/sample_game/  A copy of sample-game that stays untouched
sample-game/        The tiny game with real files
build/
  logo.png          The original logo
  make_icons.py     Makes every icon from it
  make_backend.py   Python and its packages for the installer
  installer.nsh     Removes the shortcuts of version 1.0.0
electron-builder.yml  Installer settings
```

## How it behaves

- **Tags.** Every `{0}`, `%s`, `<color=#fff>`, `\n`, `[Button_A]` becomes a numbered marker before
  the text leaves the PC. A reply with a missing, extra or badly nested marker is retried once, then
  reported as an error with the original text. It is never saved. Markup that only one game uses
  can be added as a regular expression on that game.
- **Bracketed words.** `[Button_A]`, `[E]` and `[Space]` are locked. Subtitle cues such as
  `[door opens]` are translated.
- **ICU plurals** (`{n, plural, ...}`) are locked whole, so the words inside stay in English.
- **Cache.** A saved line is reused when the game, text, speaker, context, style, model and the
  glossary terms *in that line* are the same. A line you edited wins over any model or glossary
  change until you translate it again with "Ignore saved translations". Changing "About the game"
  does not discard saved lines.
- **Live loop.** Only the chosen window is captured, so the overlay never reads itself. The region is
  read when its picture changes, and sent to the engine only when its text changes and has stood still
  for 0.08 s (0.2 s without a final full stop), so moving backgrounds and typed-out text cost nothing. Live lines
  always use low effort and a short brief.
- **Only the newest line counts.** A new line cancels the translation of the one before, and a line that left the
  screen takes its Arabic along. `GET /api/live/timing` tells how long recent lines took.
- **Full screen.** Only the part that changed is read again. Each text is translated once and then remembered, and
  numbers in counters are left out. Paid engines get up to 4 texts per request. A scene that moves everywhere is the
  slow case: reading it takes around 0.4 s.
- **Conversation memory.** The last 4 translated lines go along as read-only context. A line is cached
  together with the lines before it, because its pronouns may depend on them: replaying a scene is
  free, but the same line after another conversation is translated again. The memory clears when the
  window or game changes, or when it is switched off.
- **Snapshot.** Text blocks are translated in one request (large screens are split at 30 blocks).
- **OCR** runs on 4 processor threads, not the graphics card, and is set up for Latin-script games.
- **Free engine and tags.** If a service loses a marker, the text around the markers is translated
  piece by piece, so tags always survive. Glossary terms are sent as markers too.
- **Offline model.** `offline_model.py` downloads a fixed version, checks its SHA-256, and converts the
  official weights to CTranslate2 (8-bit) itself, so PyTorch is not needed.
- **Default engine.** Until you choose one: the first AI engine with a key and a model, else the offline
  one if installed, else the free one.
- **Cost.** Shown for the Claude models priced in `providers/claude.py`. Other engines show tokens only.
- **Estimate.** Token counts are approximate. AI models think before they answer and bill it as output, so
  the first estimate is a range. After a finished batch it uses the ratio measured with that model.
  Prices are known for Claude; for other models, type the price in.
- **Game files.** A file is backed up, and the backup verified, before its first change. Every install starts
  from the original, is read back by the same parser before it is written, and replaces the file in one step.
  Everything around the translated strings stays byte for byte. Untranslated strings stay in English.
- **Game updates.** If a file changed since it was installed, nothing overwrites it until you choose
  the new version (Text tab) or restore anyway.
- **Codes.** Values such as `sword_01`, `ui/icon.png` or `true` are left out. Filter by "Left out" to add one.
- **Refusals.** On Opus, Sonnet and Fable, if Claude's safety filter declines a line, the API retries
  it on another Claude model, billed at that model's rate.
- **Security.** The service listens on 127.0.0.1 only, on a random port, and requires a token created
  at each launch. It exits with the app, even after a crash.

Data is in `%APPDATA%\Dhad\taarib.db`, original game files in `%APPDATA%\Dhad\backups`. The app was first called
Taarib, and up to version 1.3.1 the folder was `%APPDATA%\taarib`. `app/main/data-folder.ts` renames it at the start,
before anything in it is open. If Windows refuses, Dhad uses the old folder and tries again at the next start. The
database file, the `taarib` Python package and the saved keys keep the old name, so nothing is lost.

## Add an engine

Subclass `Provider` in `backend/taarib/providers/`, register it in `providers/__init__.py`, and add its
name to `ProviderName` in `api.py`, `DEFAULT_SETTINGS` in `store.py`, and `Provider`, `PROS` in
`Settings.tsx` and the `provider_*` and `engine_*` strings in the interface.

## Roadmap

1. Shell in Arabic and English, settings, glossaries, translation memory, engines, tag protection.
2. **Done.** Live overlay: window and region capture, frame diffing, OCR, click-through overlay,
   conversation memory, snapshot translate, hotkeys.
3. **Done.** Game file patcher: parsers, batches with cost estimate, side-by-side editor, legacy engine fix,
   fonts, backup and restore, patch export.
4. **Done.** Named ضاد (Dhad), with its own look and a Windows installer.
5. **Done.** Guided Ollama setup, an About page and updates from GitHub.
