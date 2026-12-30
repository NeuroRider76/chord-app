"""Speech-to-text for /transcribe.

OpenAI shuts down whisper-1, gpt-4o-transcribe and gpt-4o-mini-transcribe on
2027-02-26 (deprecations page, notice 2026-08-26). The recommended replacement
for the file endpoint is gpt-transcribe ($0.0045/min vs whisper-1's $0.006).

Env (all optional):
  CHORD_STT_MODEL     model id, default gpt-transcribe. Set whisper-1 to roll
                      back until the shutdown date.
  CHORD_STT_LANGUAGE  ISO-639-1 hint such as de or en. Unset = auto-detect.
  CHORD_STT_PROMPT    keyword hint (names, tickers, "NR76"). Unset = none.
"""
import os

DEFAULT_MODEL = "gpt-transcribe"
RETIRED_MODELS = {
    "whisper-1",
    "gpt-4o-transcribe",
    "gpt-4o-mini-transcribe",
    "gpt-4o-mini-transcribe-2025-12-15",
    "gpt-4o-transcribe-diarize",
}
RETIREMENT_DATE = "2027-02-26"


def stt_settings(env=None):
    """Model and optional hints from the environment. Blank values count as unset."""
    env = os.environ if env is None else env
    model = (env.get("CHORD_STT_MODEL") or "").strip() or DEFAULT_MODEL
    extra = {}
    language = (env.get("CHORD_STT_LANGUAGE") or "").strip()
    if language:
        extra["language"] = language
    prompt = (env.get("CHORD_STT_PROMPT") or "").strip()
    if prompt:
        extra["prompt"] = prompt
    return model, extra


def retirement_warning(model):
    """A one-line warning when the configured model is on OpenAI's shutdown list, else None."""
    if model in RETIRED_MODELS:
        return (f"STT model {model} is shut down by OpenAI on {RETIREMENT_DATE}; "
                f"set CHORD_STT_MODEL={DEFAULT_MODEL}")
    return None


def transcribe_file(path, client, env=None):
    """Transcribe the audio file at path with client.audio.transcriptions.create; returns the text."""
    model, extra = stt_settings(env)
    warning = retirement_warning(model)
    if warning:
        print(f"WARNING: {warning}")
    with open(path, "rb") as audio:
        result = client.audio.transcriptions.create(model=model, file=audio, **extra)
    return result.text
