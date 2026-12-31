"""The offline translation model: downloads it once and compresses it for the CPU.

OPUS-MT "tc-big" English to Arabic, by the University of Helsinki (CC-BY 4.0). The official weights
are read directly, so nothing here needs PyTorch.
"""

import asyncio
import contextlib
import hashlib
import json
import math
import shutil
import threading
from collections.abc import Callable
from pathlib import Path

import httpx
import numpy as np

_REPO = "Helsinki-NLP/opus-mt-tc-big-en-ar"
_REVISION = "53f066fc65e67359551bc4c62e2e0b62fe727f2e"
URL = f"https://huggingface.co/{_REPO}/resolve/{_REVISION}/"
# Name: (bytes, SHA-256). A pinned version, so what runs is what was tested.
FILES = {
    "source.spm": (806_127, "0a9b220e324e29d4fbab530747ab82968a79d5408f1b3210f0f6d812d148b7d2"),
    "target.spm": (916_373, "db09c46631638384f2b13ccdececb1c88103f0e59c14d5def247975007e7eaac"),
    "vocab.json": (2_205_111, "960481e296cda090df4cd16f1917984ae128c3faded421927c2ad295fdf5dd69"),
    "model.safetensors": (478_300_630, "9c4fb5fba22fc64947213c1adc0c9ac7f018cda71a466eea08231054eecf9851"),
}
_SPACE_NEEDED = 1_000_000_000  # the download and the compressed copy exist side by side for a moment
_LAYERS, _HEADS, _WIDTH, _POSITIONS = 6, 16, 1024, 1024


class Stopped(Exception):
    pass


class OfflineModel:
    """The model's place on disk and the one download that may be running."""

    def __init__(self, folder: Path, on_installed: Callable[[], None]):
        self.folder = folder
        self._on_installed = on_installed
        self._stop: threading.Event | None = None  # exists while downloading
        self._discard = False
        self._progress = 0.0
        self._error: dict | None = None

    @property
    def ready(self) -> bool:
        return (self.folder / "model.bin").is_file()

    def state(self) -> dict:
        status = "downloading" if self._stop else "ready" if self.ready else "absent"
        return {"status": status, "progress": round(self._progress, 3), "error": self._error}

    def start(self) -> None:
        if self._stop or self.ready:
            return
        self._stop, self._progress, self._error = threading.Event(), 0.0, None
        self._discard = False
        # A daemon thread, because a slow connection must not keep the app from closing.
        work = (asyncio.get_running_loop(), self._stop)
        threading.Thread(target=self._run, args=work, name="offline-model", daemon=True).start()

    def stop(self) -> None:
        """Keeps what was downloaded, so the next attempt continues from there."""
        if self._stop:
            self._stop.set()

    def remove(self) -> None:
        if self._stop:
            self._discard = True  # the thread still has the files open, so it finishes first
            self._stop.set()
        else:
            remove(self.folder)
        self._error = None

    def _report(self, progress: float) -> None:
        self._progress = progress

    def _run(self, loop: asyncio.AbstractEventLoop, stop: threading.Event) -> None:
        error = None
        try:
            install(self.folder, self._report, stop)
        except Stopped:
            pass
        except httpx.HTTPError as problem:
            error = {"code": "connection", "message": str(problem)}
        except Exception as problem:  # the user must hear of any failure, not watch a stuck bar
            code = "disk_full" if str(problem) == "disk_full" else "download"
            error = {"code": code, "message": str(problem)}
        with contextlib.suppress(RuntimeError):  # the app is closing
            loop.call_soon_threadsafe(self._finished, error)

    def _finished(self, error: dict | None) -> None:
        self._stop = None
        if self._discard:
            remove(self.folder)
            return
        self._error = error
        if self.ready:
            self._on_installed()


def install(folder: Path, progress: Callable[[float], None], stop: threading.Event) -> None:
    """Blocks for a minute or more. `folder` appears only once complete; a stopped download can continue."""
    partial = folder.with_name(folder.name + ".download")
    partial.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(partial).free < _SPACE_NEEDED:
        raise OSError("disk_full")
    total, before = sum(size for size, _ in FILES.values()), 0
    with httpx.Client(timeout=30, follow_redirects=True) as client:
        for name, (size, digest) in FILES.items():
            _download(client, partial / name, size, digest, stop, lambda n: progress((before + n) / total))
            before += size
    ready = folder.with_name(folder.name + ".new")
    shutil.rmtree(ready, ignore_errors=True)
    convert(partial, ready)
    if stop.is_set():
        raise Stopped
    shutil.rmtree(folder, ignore_errors=True)
    ready.rename(folder)
    shutil.rmtree(partial, ignore_errors=True)


def remove(folder: Path) -> None:
    for suffix in ("", ".download", ".new"):
        shutil.rmtree(folder.with_name(folder.name + suffix), ignore_errors=True)


def _download(client, path: Path, size: int, digest: str, stop, progress) -> None:
    have = path.stat().st_size if path.exists() else 0
    if have < size:
        headers = {"Range": f"bytes={have}-"} if have else {}
        with client.stream("GET", URL + path.name, headers=headers) as reply:
            reply.raise_for_status()
            if reply.status_code != 206:  # the server starts over
                have = 0
            with path.open("ab" if have else "wb") as file:
                for block in reply.iter_bytes(1 << 20):
                    if stop.is_set():
                        raise Stopped
                    file.write(block)
                    have += len(block)
                    progress(have)
    with path.open("rb") as file:
        intact = hashlib.file_digest(file, "sha256").hexdigest() == digest
    if not intact:
        path.unlink()  # a retry must not continue from a damaged file
        raise ValueError("The downloaded file is damaged")


def convert(source: Path, target: Path) -> None:
    from ctranslate2.converters import utils
    from ctranslate2.specs import common_spec, transformer_spec

    weights = _read_safetensors(source / "model.safetensors")
    tokens = json.loads((source / "vocab.json").read_text(encoding="utf8"))
    tokens = sorted(tokens, key=tokens.get)
    assert tokens.pop() == "<pad>"  # only marks the start in Transformers; CTranslate2 needs none

    def linear(spec, name: str) -> None:
        spec.weight, spec.bias = weights[f"{name}.weight"], weights[f"{name}.bias"]

    def norm(spec, name: str) -> None:
        spec.gamma, spec.beta = weights[f"{name}.weight"], weights[f"{name}.bias"]

    def attention(spec, name: str, own: bool) -> None:
        parts = [common_spec.LinearSpec() for _ in range(3)]
        for part, letter in zip(parts, "qkv"):
            linear(part, f"{name}.{letter}_proj")
        if own:
            utils.fuse_linear(spec.linear[0], parts)
        else:
            utils.fuse_linear(spec.linear[0], parts[:1])
            utils.fuse_linear(spec.linear[1], parts[1:])
        linear(spec.linear[-1], f"{name}.out_proj")
        norm(spec.layer_norm, f"{name}_layer_norm")

    spec = transformer_spec.TransformerSpec.from_config(
        (_LAYERS, _LAYERS), _HEADS, pre_norm=False, activation=common_spec.Activation.RELU
    )
    words = weights["model.shared.weight"][:-1]
    for side, name in ((spec.encoder, "encoder"), (spec.decoder, "decoder")):
        side.scale_embeddings = math.sqrt(_WIDTH)
        side.position_encodings.encodings = _positions()
        table = side.embeddings[0] if isinstance(side.embeddings, list) else side.embeddings
        table.weight = words
        for n, layer in enumerate(side.layer):
            path = f"model.{name}.layers.{n}"
            attention(layer.self_attention, f"{path}.self_attn", own=True)
            if name == "decoder":
                attention(layer.attention, f"{path}.encoder_attn", own=False)
            linear(layer.ffn.linear_0, f"{path}.fc1")
            linear(layer.ffn.linear_1, f"{path}.fc2")
            norm(layer.ffn.layer_norm, f"{path}.final_layer_norm")
    spec.decoder.start_from_zero_embedding = True
    spec.decoder.projection.weight = words
    spec.decoder.projection.bias = weights["final_logits_bias"].squeeze()[:-1]
    spec.config.eos_token = spec.config.decoder_start_token = "</s>"
    spec.config.unk_token = "<unk>"
    spec.register_source_vocabulary(tokens)
    spec.register_target_vocabulary(tokens)
    spec.validate()
    spec.optimize(quantization="int8")

    target.mkdir(parents=True)
    for name in ("source.spm", "target.spm"):
        shutil.copy(source / name, target / name)
    spec.save(str(target))


def _read_safetensors(path: Path) -> dict[str, np.ndarray]:
    kinds = {"F16": np.float16, "F32": np.float32}
    with path.open("rb") as file:
        length = int.from_bytes(file.read(8), "little")
        header = json.loads(file.read(length))
    data = np.memmap(path, np.uint8, "r", offset=8 + length)
    result = {}
    for name, entry in header.items():
        if name != "__metadata__":
            start, end = entry["data_offsets"]
            raw = np.frombuffer(data[start:end].tobytes(), kinds[entry["dtype"]])
            result[name] = raw.reshape(entry["shape"]).astype(np.float32)
    return result


def _positions() -> np.ndarray:
    """Marian puts all sines first, then all cosines."""
    rates = 10000 ** (np.arange(0, _WIDTH, 2) / _WIDTH)
    angles = np.arange(_POSITIONS)[:, None] / rates
    return np.concatenate([np.sin(angles), np.cos(angles)], axis=1).astype(np.float32)
