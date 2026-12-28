"""Microphone recording and the optional wake phrase. Audio stays in memory."""

import io
import threading
import time
import wave

import numpy as np

RATE = 16000
BLOCK = 1280  # 80 ms, the step the wake phrase model expects
MAX_SECONDS = 60


class VoiceError(Exception):
    pass


def to_wav(samples: np.ndarray) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(RATE)
        f.writeframes(samples.astype("<i2").tobytes())
    return out.getvalue()


def loudness(block: np.ndarray) -> float:
    """0 for silence, 1 for loud speech."""
    rms = float(np.sqrt(np.mean(np.square(block.astype(np.float64))))) if len(block) else 0.0
    return min(1.0, rms / 4000)


class EndOfSpeech:
    """Decides when someone has finished: speech was heard, followed by a pause."""

    def __init__(self, pause: float = 1.2, patience: float = 6.0):
        self.pause, self.patience = pause, patience
        self.floor, self.spoke, self.quiet, self.elapsed = 0.02, False, 0.0, 0.0

    def feed(self, level: float, seconds: float) -> bool:
        self.elapsed += seconds
        loud = level > max(0.05, self.floor * 2.5)
        if loud:
            self.spoke, self.quiet = True, 0.0
        else:
            self.floor = 0.95 * self.floor + 0.05 * level
            self.quiet += seconds
        return self.quiet >= self.pause if self.spoke else self.elapsed >= self.patience


def open_stream(callback, device=None):
    try:
        import sounddevice

        stream = sounddevice.InputStream(
            samplerate=RATE,
            channels=1,
            dtype="int16",
            blocksize=BLOCK,
            device=device,
            callback=lambda data, *_: callback(data[:, 0].copy()),
        )
        stream.start()
        return stream
    except (ImportError, OSError) as exc:
        raise VoiceError("Audio support is missing on this computer.") from exc
    except Exception as exc:
        raise VoiceError(
            "The microphone could not be opened. Connect one, and allow desktop apps to use it in "
            "Windows Settings, Privacy and security, Microphone."
        ) from exc


class Recorder:
    def __init__(
        self,
        device=None,
        on_level=lambda level: None,
        on_finished=lambda: None,
        stop_on_pause=False,
        opener=open_stream,
    ):
        self.blocks: list[np.ndarray] = []
        self.on_level, self.on_finished = on_level, on_finished
        self.ending = EndOfSpeech() if stop_on_pause else None
        self.signalled = False
        self.stream = opener(self._block, device)

    def _block(self, block: np.ndarray) -> None:
        if self.signalled:
            return
        self.blocks.append(block)
        level = loudness(block)
        self.on_level(level)
        ended = self.ending and self.ending.feed(level, len(block) / RATE)
        if ended or sum(map(len, self.blocks)) > RATE * MAX_SECONDS:
            self.signalled = True
            self.on_finished()

    def stop(self) -> bytes:
        self.stream.stop()
        self.stream.close()
        if not self.blocks:
            raise VoiceError("Nothing was recorded.")
        return to_wav(np.concatenate(self.blocks))


class WakeListener:
    """Listens on this computer for “Hey Jarvis”. Sound is checked in memory and thrown away."""

    THRESHOLD = 0.6

    def __init__(self, on_wake, device=None, opener=open_stream, model=None):
        self.on_wake = on_wake
        self.model = model or self._load()
        self.last = 0.0
        self.lock = threading.Lock()
        self.stream = opener(self._block, device)

    @staticmethod
    def installed() -> bool:
        try:
            import openwakeword  # noqa: F401
        except ImportError:
            return False
        return True

    @staticmethod
    def _load():
        try:
            from openwakeword import utils
            from openwakeword.model import Model
        except ImportError as exc:
            raise VoiceError("The wake phrase component is not part of this installation.") from exc
        try:
            utils.download_models(["hey_jarvis"])
            return Model(wakeword_models=["hey_jarvis"], inference_framework="onnx")
        except Exception as exc:
            raise VoiceError("The wake phrase model could not be downloaded.") from exc

    def _block(self, block: np.ndarray) -> None:
        with self.lock:
            score = max(self.model.predict(block).values(), default=0)
        if score >= self.THRESHOLD and time.monotonic() - self.last > 3:
            self.last = time.monotonic()
            self.on_wake()

    def stop(self) -> None:
        self.stream.stop()
        self.stream.close()
