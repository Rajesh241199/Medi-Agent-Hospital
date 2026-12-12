"""Bounded, local-only transcription for the synthetic intake demo."""
import os
import threading
from functools import lru_cache
from io import BytesIO
from pathlib import Path

from fastapi import HTTPException

MAX_AUDIO_BYTES = 2 * 1024 * 1024
MAX_SECONDS = 25
MODEL_LOCK = threading.Lock()


@lru_cache(maxsize=1)
def load_model():
    from faster_whisper import WhisperModel

    model_dir = Path(os.environ.get("MEDIAGENT_WHISPER_DIR", "")).expanduser()
    if not (model_dir / "model.bin").is_file():
        raise RuntimeError("Offline whisper model is not installed")
    return WhisperModel(str(model_dir.resolve()), device="cpu", compute_type="int8", local_files_only=True)


def transcribe_demo_audio(audio: bytes) -> str:
    if not audio or len(audio) > MAX_AUDIO_BYTES:
        raise HTTPException(413, "Record a shorter clip, up to 20 seconds.")
    if not MODEL_LOCK.acquire(blocking=False):
        raise HTTPException(429, "Voice is busy. Retry or type your response.")
    try:
        try:
            model = load_model()
        except Exception:
            raise HTTPException(503, "Offline voice model unavailable. Check setup or type your response.") from None
        try:
            # Decode bounded packets so an oversized or malformed recording never
            # reaches inference. The browser stops its recording at 20 seconds.
            import av
            import numpy as np

            frame_seconds = 0.0
            chunks = []
            resampler = av.AudioResampler(format="fltp", layout="mono", rate=16000)
            with av.open(BytesIO(audio), mode="r") as container:
                for frame in container.decode(audio=0):
                    frame_seconds += frame.samples / frame.sample_rate
                    if frame_seconds > MAX_SECONDS:
                        raise HTTPException(413, "Record a shorter clip, up to 20 seconds.")
                    chunks.extend(part.to_ndarray().reshape(-1) for part in resampler.resample(frame))
            chunks.extend(part.to_ndarray().reshape(-1) for part in resampler.resample(None))
            if not chunks:
                raise HTTPException(422, "No audio was detected. Try again or type your response.")
            samples = np.concatenate(chunks)
            segments, _ = model.transcribe(samples, beam_size=1)
            return " ".join(segment.text.strip() for segment in segments).strip()[:1000]
        except HTTPException:
            raise
        except Exception:
            raise HTTPException(422, "Could not transcribe this clip. Try again or type your response.") from None
    finally:
        MODEL_LOCK.release()