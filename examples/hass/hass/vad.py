from __future__ import annotations

from dataclasses import dataclass

try:
    import webrtcvad
except Exception:
    webrtcvad = None


@dataclass(frozen=True)
class VadConfig:
    aggressiveness: int = 2
    min_silence_ms: int = 800
    max_utterance_ms: int = 15000
    sample_rate: int = 16000
    energy_threshold: int = 450


class VadSegmenter:
    def __init__(self, config: VadConfig) -> None:
        self._config = config
        self._vad = webrtcvad.Vad(int(config.aggressiveness)) if webrtcvad else None
        self._frame_ms = 20
        self._frame_bytes = int(config.sample_rate * self._frame_ms / 1000) * 2
        self._buffer = bytearray()
        self._in_speech = False
        self._speech = bytearray()
        self._silence_ms = 0
        self._speech_ms = 0

    def feed(self, pcm: bytes) -> list[bytes]:
        if not pcm:
            return []

        self._buffer.extend(pcm)
        utterances: list[bytes] = []

        while len(self._buffer) >= self._frame_bytes:
            frame = bytes(self._buffer[: self._frame_bytes])
            del self._buffer[: self._frame_bytes]

            if self._vad is not None:
                is_speech = self._vad.is_speech(frame, self._config.sample_rate)
            else:
                samples = memoryview(frame).cast("h")
                avg = sum(abs(x) for x in samples) / max(1, len(samples))
                is_speech = avg >= self._config.energy_threshold
            if is_speech:
                if not self._in_speech:
                    self._in_speech = True
                    self._speech.clear()
                    self._silence_ms = 0
                    self._speech_ms = 0
                self._speech.extend(frame)
                self._speech_ms += self._frame_ms
                self._silence_ms = 0
            else:
                if self._in_speech:
                    self._speech.extend(frame)
                    self._speech_ms += self._frame_ms
                    self._silence_ms += self._frame_ms

            if self._in_speech and (
                self._silence_ms >= self._config.min_silence_ms
                or self._speech_ms >= self._config.max_utterance_ms
            ):
                utterances.append(bytes(self._speech))
                self._in_speech = False
                self._speech.clear()
                self._silence_ms = 0
                self._speech_ms = 0

        return utterances

    def flush(self) -> list[bytes]:
        if not self._in_speech or not self._speech:
            return []
        utterance = bytes(self._speech)
        self._in_speech = False
        self._speech.clear()
        self._silence_ms = 0
        self._speech_ms = 0
        return [utterance]
