"""Automatic transcripts of broadcast team radio.

The timing feed gives recordings only. This runs a speech-recognition model
on this machine (faster-whisper, an optional dependency) to turn each clip
into text. Radio audio is compressed, noisy and full of jargon, so the text
is a best effort: clips the model is not confident about are left without a
transcript rather than guessed at, and the site always keeps the recording
next to the words.

Install with:  pip install -e ".[transcribe]"
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

import requests

from .config import CACHE_DIR

MODEL = "small.en"
AUDIO_DIR = CACHE_DIR / "radio"
# Words the model would otherwise mishear; a prompt biases it towards them.
VOCABULARY = (
    "Formula 1 team radio between a race engineer and a driver. Box, box. Copy. Understood. Tyres, front left, "
    "graining, degradation, undercut, overcut, pit window, safety car, virtual safety car, yellow flag, blue flags, "
    "gap, delta, lift and coast, brake balance, diff, strat mode, overtake mode, battery, harvesting, deployment, "
    "plan A, plan B, mediums, hards, softs, inters, track limits, P1, P2, DRS."
)
_FILLER = {"thank you.", "thanks for watching.", "you", ".", "thank you for watching.", "bye.", "music"}

_model = None
errors: list[str] = []  # why clips were left without a transcript, for the build log


def available() -> bool:
    try:
        import faster_whisper  # noqa: F401
    except ImportError:
        return False
    return True


def _load():
    global _model
    if _model is None:
        from faster_whisper import WhisperModel

        _model = WhisperModel(MODEL, device="cpu", compute_type="int8")
    return _model


def _fetch(url: str) -> Path | None:
    AUDIO_DIR.mkdir(parents=True, exist_ok=True)
    path = AUDIO_DIR / (hashlib.sha1(url.encode()).hexdigest() + ".mp3")
    if path.exists() and path.stat().st_size > 1000:
        return path
    try:
        resp = requests.get(url, timeout=60, headers={"User-Agent": "f1ai/0.1"})
    except requests.RequestException as exc:
        errors.append(f"recording not downloaded: {type(exc).__name__}")
        return None
    if resp.status_code != 200 or len(resp.content) < 1000:
        errors.append(f"recording not downloaded: HTTP {resp.status_code}")
        return None
    path.write_bytes(resp.content)
    return path


def _decode(path: Path):
    """An audio file as 16 kHz mono floats, which is what the model takes.
    Done here rather than by the library so it does not depend on which
    version of the audio decoder is installed."""
    import av
    import numpy as np

    chunks = []
    with av.open(str(path)) as container:
        resampler = av.AudioResampler(format="s16", layout="mono", rate=16000)
        for frame in container.decode(container.streams.audio[0]):
            chunks += [out.to_ndarray().reshape(-1) for out in resampler.resample(frame)]
        chunks += [out.to_ndarray().reshape(-1) for out in resampler.resample(None)]
    return np.concatenate(chunks).astype(np.float32) / 32768.0


def tidy(text: str) -> str:
    """Normalise spacing; drop the stock phrases the model invents over noise."""
    text = re.sub(r"\s+", " ", text or "").strip()
    return "" if text.lower() in _FILLER else text


def keep(segments: list[dict]) -> str:
    """Join the segments the model was confident about. Each segment has
    text, avg_logprob (higher is surer) and no_speech_prob."""
    good = [s["text"] for s in segments if s["no_speech_prob"] < 0.6 and s["avg_logprob"] > -1.0]
    return tidy(" ".join(good))


def transcribe(url: str) -> str | None:
    """Text of one clip, "" when nothing could be made out with confidence,
    None when it could not be fetched or decoded."""
    path = _fetch(url)
    if path is None:
        return None
    try:
        segments, _ = _load().transcribe(_decode(path), language="en", beam_size=5, initial_prompt=VOCABULARY,
                                         condition_on_previous_text=False, vad_filter=False)
        rows = [{"text": s.text, "avg_logprob": s.avg_logprob, "no_speech_prob": s.no_speech_prob} for s in segments]
    except Exception as exc:  # a clip the decoder cannot read is not worth failing a build over
        errors.append(f"{type(exc).__name__}: {exc}"[:240])
        return None
    return keep(rows)


def transcribe_all(urls: list[str], known: dict[str, str] | None = None, progress=None) -> dict[str, str]:
    """url -> text for every clip, reusing `known` transcripts. Empty when
    speech recognition is not installed."""
    out = dict(known or {})
    todo = [u for u in dict.fromkeys(urls) if u not in out]
    if not todo or not available():
        return {u: out[u] for u in urls if u in out}
    for i, url in enumerate(todo, start=1):
        text = transcribe(url)
        if text is not None:
            out[url] = text
        if progress:
            progress(i, len(todo))
    return {u: out[u] for u in urls if u in out}
