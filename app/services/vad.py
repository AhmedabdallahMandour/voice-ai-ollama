from __future__ import annotations
import wave
from pathlib import Path
import numpy as np
from app.config import Settings
from app.models.schemas import VadResult


class EnergyVad:
    """Simple no-download VAD for POC.

    This is intentionally simple. For production, replace with Silero VAD or WebRTC VAD.
    """

    def __init__(self, settings: Settings):
        self.settings = settings

    def analyze(self, wav_path: Path) -> VadResult:
        if not self.settings.vad_enabled:
            return VadResult(enabled=False, has_speech=True, reason='vad disabled')

        try:
            with wave.open(str(wav_path), 'rb') as wf:
                channels = wf.getnchannels()
                sample_width = wf.getsampwidth()
                frame_rate = wf.getframerate()
                frames = wf.readframes(wf.getnframes())
        except Exception as exc:
            return VadResult(enabled=True, has_speech=False, reason=f'failed to read wav: {exc}')

        if sample_width != 2:
            return VadResult(enabled=True, has_speech=True, reason='unsupported sample width; skipping strict VAD')

        samples = np.frombuffer(frames, dtype=np.int16)
        if channels > 1:
            samples = samples.reshape(-1, channels).mean(axis=1).astype(np.int16)

        if samples.size == 0:
            return VadResult(enabled=True, has_speech=False, rms=0.0, speech_duration_ms=0, reason='empty audio')

        # Estimate speech using frame-level RMS.
        frame_ms = 30
        frame_size = int(frame_rate * frame_ms / 1000)
        if frame_size <= 0:
            frame_size = 480

        speech_frames = 0
        rms_values: list[float] = []
        for start in range(0, samples.size, frame_size):
            chunk = samples[start:start + frame_size].astype(np.float32)
            if chunk.size == 0:
                continue
            rms = float(np.sqrt(np.mean(chunk * chunk)))
            rms_values.append(rms)
            if rms >= self.settings.vad_min_rms:
                speech_frames += 1

        avg_rms = float(np.mean(rms_values)) if rms_values else 0.0
        speech_duration_ms = speech_frames * frame_ms
        has_speech = speech_duration_ms >= self.settings.vad_min_speech_ms
        reason = None if has_speech else 'no clear speech detected'
        return VadResult(
            enabled=True,
            has_speech=has_speech,
            rms=round(avg_rms, 2),
            speech_duration_ms=speech_duration_ms,
            reason=reason,
        )
