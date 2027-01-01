# Third-party licenses

Dhad is free software under the [GNU General Public License v3.0](LICENSE). It is built with the projects below,
each under its own license. The full license texts are in the packages themselves: in an installed copy of Dhad, look
in `resources/python/Lib/site-packages/*.dist-info`, and in `LICENSES.chromium.html` for Electron and Chromium.

## GPL components

| Component | License | Source |
|:---|:---|:---|
| [pyooz](https://github.com/zao/pyooz) 0.0.8 and [ooz](https://github.com/zao/ooz) | GPL-3.0-or-later | <https://pypi.org/project/pyooz/0.0.8/#files> |

pyooz unpacks Oodle data in the archives of Unreal Engine games. Only the small helper program
[`backend/taarib/files/unreal/oodle/unpack.py`](backend/taarib/files/unreal/oodle/unpack.py) uses it, in a process of
its own. The helper's source code and license are installed beside it.

## Fonts and models

| Component | License |
|:---|:---|
| Cairo, Tajawal, IBM Plex Sans Arabic | SIL Open Font License 1.1 |
| PP-OCR text recognition models (PaddleOCR, packed by RapidOCR) | Apache-2.0 |
| OPUS-MT English to Arabic model, University of Helsinki (downloaded only if you choose the offline engine) | CC BY 4.0 |

## The app

| Component | License |
|:---|:---|
| Electron, React | MIT |
| Chromium and its parts | BSD-3-Clause and others |
| Lucide icons | ISC |

## The translation service

| Component | License |
|:---|:---|
| Python | PSF-2.0 |
| UnityPy, tpk_ar, FastAPI, Pydantic, CTranslate2, ONNX Runtime, fontTools, Brotli, arabic-reshaper, deep-translator, keyring, windows-capture, pyclipper, PyYAML and others | MIT |
| Pillow | MIT-CMU |
| python-bidi | LGPL-3.0 |
| RapidOCR, OpenCV, SentencePiece, anthropic, openai, google-genai, google-auth, requests, FlatBuffers, OpenTelemetry API and others | Apache-2.0 |
| cryptography | Apache-2.0 or BSD-3-Clause |
| NumPy, Shapely, python-zstandard, python-lz4, fsspec, HTTPX, Starlette, Uvicorn, websockets, protobuf, OmegaConf and others | BSD |
| certifi, tqdm | MPL-2.0 |
| Microsoft Visual C++ Runtime | Microsoft Software License Terms (redistributable) |

Games, engines and services named in Dhad belong to their owners. Dhad is not affiliated with them.
