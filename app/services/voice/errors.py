"""Errors of the speech services (speech to text and text to speech).

The API layer turns them into HTTP answers: busy -> 429, rejected -> 422,
any other speech error -> 503. Groq keeps its own SDK errors. The HTTP
answers of Azure are turned into these errors in azure_http.py, the same way
for speech to text and text to speech.
"""


class SpeechServiceError(Exception):
    """The speech service failed or is not configured."""


class SpeechServiceBusy(SpeechServiceError):
    """The speech service is rate limited: the request can be tried again later."""


class SpeechServiceRejected(SpeechServiceError):
    """The speech service refused the input itself (bad audio, nothing to speak)."""


class SpeechKeyRejected(SpeechServiceError):
    """Azure refused the key (401/403): AZURE_SPEECH_KEY or its region is wrong."""


class SpeechSetupError(SpeechServiceError):
    """Azure refused the request itself, not the audio (400 with a code like
    InvalidLocale or InvalidParameter): the setup or the code is wrong, so
    every recording would fail the same way."""
