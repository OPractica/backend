"""Errors of Azure AI Speech requests, the same for speech to text and text to speech.

Only the status and the error type go into an error message: the message of
an httpx error could hold request details, and the key must never get into
the log.
"""

import httpx

from app.services.voice.errors import (
    SpeechKeyRejected,
    SpeechServiceBusy,
    SpeechServiceError,
)


def request_error(exc: httpx.HTTPError) -> SpeechServiceError:
    """The speech error for a request that got no answer: timeout or network."""
    if isinstance(exc, httpx.TimeoutException):
        return SpeechServiceError("Azure Speech timed out")
    return SpeechServiceError(f"Azure Speech is unreachable: {type(exc).__name__}")


def check_status(status: int) -> None:
    """Raise the speech error for an Azure answer with an error status.

    429 -> SpeechServiceBusy, 401/403 -> SpeechKeyRejected, any other status
    from 400 on -> SpeechServiceError. Statuses a service reads its own way
    (400 for speech to text) are checked before this.
    """
    if status == 429:
        raise SpeechServiceBusy("Azure Speech rate limit or quota reached")
    if status in (401, 403):
        raise SpeechKeyRejected(f"Azure Speech refused the key: {status}")
    if status >= 400:
        raise SpeechServiceError(f"Azure Speech answered {status}")
