import io
import threading
import wave

import httpx
import numpy as np
import pytest

from jarvis_desktop.api import Api, ApiError
from jarvis_desktop.voice import (
    RATE,
    EndOfSpeech,
    Recorder,
    VoiceError,
    WakeListener,
    loudness,
    to_wav,
)


def tokens(n):
    return {"access_token": f"a{n}", "refresh_token": f"r{n}", "expires_in": 900}


def test_refreshes_once_across_threads(store):
    store.token, seen = "r0", []

    def answer(request):
        seen.append(request.url.path)
        if "refresh" in request.url.path:
            assert request.headers["x-client"] == "desktop"
            return httpx.Response(200, json=tokens(1))
        assert request.headers["authorization"] == "Bearer a1"
        return httpx.Response(200, json=[])

    api = Api("https://x.test", store, httpx.MockTransport(answer))
    threads = [threading.Thread(target=api.get, args=("/api/tasks",)) for _ in range(5)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert seen.count("/api/auth/refresh") == 1 and store.token == "r1"


def test_ended_session_and_lost_network(store):
    store.token = "r0"
    api = Api(
        "https://x.test",
        store,
        httpx.MockTransport(lambda r: httpx.Response(401, json={"detail": "Ended."})),
    )
    with pytest.raises(ApiError, match="Ended") as e:
        api.get("/api/me")
    assert e.value.status == 401 and store.token is None

    def down(request):
        raise httpx.ConnectError("x")

    store.token = "r0"
    with pytest.raises(ApiError, match="can't be reached"):
        Api("https://x.test", store, httpx.MockTransport(down)).get("/api/me")
    assert store.token == "r0"


def tone(level, seconds=0.08):
    t = np.arange(int(RATE * seconds))
    return (np.sin(t * 0.2) * level).astype(np.int16)


class Stream:
    def stop(self): ...
    def close(self): ...


def test_recording_becomes_a_wav_and_stops_after_a_pause():
    finished, held = [], {}
    recorder = Recorder(
        on_finished=lambda: finished.append(1),
        stop_on_pause=True,
        opener=lambda cb, device: held.update(cb=cb) or Stream(),
    )
    for level, blocks in ((10, 5), (9000, 15), (10, 14)):
        for _ in range(blocks):
            held["cb"](tone(level))
        if level == 9000:
            assert not finished
    assert not finished
    for _ in range(3):
        held["cb"](tone(10))
    assert finished == [1]
    with wave.open(io.BytesIO(recorder.stop())) as f:
        assert (f.getframerate(), f.getnchannels()) == (RATE, 1) and f.getnframes() > RATE


def test_silence_gives_up():
    ending = EndOfSpeech()
    assert sum(1 for _ in range(200) if ending.feed(0.0, 0.08)) and not ending.spoke
    assert loudness(tone(0)) == 0 and loudness(tone(30000)) == 1
    assert to_wav(tone(5))[:4] == b"RIFF"


def test_empty_recording_is_an_error():
    with pytest.raises(VoiceError):
        Recorder(opener=lambda cb, device: Stream()).stop()


def test_wake_phrase_fires_once_per_utterance():
    held, woke, scores = {}, [], iter([0.1, 0.9, 0.95, 0.2])

    class Model:
        def predict(self, block):
            return {"hey_jarvis": next(scores)}

    WakeListener(
        lambda: woke.append(1),
        model=Model(),
        opener=lambda cb, device: held.update(cb=cb) or Stream(),
    )
    for _ in range(4):
        held["cb"](tone(100))
    assert woke == [1]
