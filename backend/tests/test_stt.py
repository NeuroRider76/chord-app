import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import stt  # noqa: E402


class FakeTranscriptions:
    def __init__(self):
        self.calls = []

    def create(self, **kwargs):
        kwargs["file_bytes"] = kwargs["file"].read()
        self.calls.append(kwargs)
        return SimpleNamespace(text="hallo welt")


def fake_client():
    t = FakeTranscriptions()
    return SimpleNamespace(audio=SimpleNamespace(transcriptions=t)), t


def test_default_model_is_gpt_transcribe():
    assert stt.stt_settings({}) == ("gpt-transcribe", {})


def test_blank_env_counts_as_unset():
    env = {"CHORD_STT_MODEL": "  ", "CHORD_STT_LANGUAGE": "", "CHORD_STT_PROMPT": " "}
    assert stt.stt_settings(env) == ("gpt-transcribe", {})


def test_hints_passed_only_when_set():
    env = {"CHORD_STT_MODEL": "gpt-transcribe", "CHORD_STT_LANGUAGE": "de", "CHORD_STT_PROMPT": "NR76, Chord"}
    assert stt.stt_settings(env) == ("gpt-transcribe", {"language": "de", "prompt": "NR76, Chord"})


def test_retired_models_warn_and_current_does_not():
    for m in ("whisper-1", "gpt-4o-transcribe", "gpt-4o-mini-transcribe"):
        assert "2027-02-26" in stt.retirement_warning(m)
    assert stt.retirement_warning("gpt-transcribe") is None


def test_transcribe_file_sends_model_file_and_hints(tmp_path):
    audio = tmp_path / "a.webm"
    audio.write_bytes(b"\x1aE\xdf\xa3fake")
    client, t = fake_client()
    text = stt.transcribe_file(str(audio), client, env={"CHORD_STT_LANGUAGE": "de"})
    assert text == "hallo welt"
    (call,) = t.calls
    assert call["model"] == "gpt-transcribe"
    assert call["language"] == "de"
    assert "prompt" not in call
    assert call["file_bytes"] == b"\x1aE\xdf\xa3fake"


def test_rollback_to_whisper_still_works_but_warns(tmp_path, capsys):
    audio = tmp_path / "a.m4a"
    audio.write_bytes(b"x")
    client, t = fake_client()
    stt.transcribe_file(str(audio), client, env={"CHORD_STT_MODEL": "whisper-1"})
    assert t.calls[0]["model"] == "whisper-1"
    assert "shut down" in capsys.readouterr().out
