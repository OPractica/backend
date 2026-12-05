"""A limit on how often one user may send recordings to /voice/transcribe.

Every recording is paid for at the speech service (the free tier of Azure
has 5 hours a month), so one user, or a script with their token, may send at
most VOICE_REQUESTS_PER_MINUTE recordings a minute.

The counts are kept in the memory of the server process: they are lost on a
restart, and with several worker processes each one counts on its own.
"""

import time
from collections import deque
from collections.abc import Callable

VOICE_REQUESTS_PER_MINUTE = 20
WINDOW_SECONDS = 60.0


class RateLimiter:
    """At most `limit` requests per user in any `window` seconds."""

    def __init__(
        self,
        limit: int,
        window: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.limit = limit
        self.window = window
        self.clock = clock
        self._requests: dict[int, deque[float]] = {}

    def check(self, user_id: int) -> float | None:
        """Count a request: None when it is allowed, otherwise the seconds to wait.

        The method has no await, so in the event loop no other request can
        come between the check and the count.
        """
        now = self.clock()
        self._forget_old(now)
        times = self._requests.setdefault(user_id, deque())
        if len(times) >= self.limit:
            return max(times[0] + self.window - now, 0.0)
        times.append(now)
        return None

    def _forget_old(self, now: float) -> None:
        start = now - self.window
        for user_id in list(self._requests):
            times = self._requests[user_id]
            while times and times[0] <= start:
                times.popleft()
            if not times:
                del self._requests[user_id]

    def reset(self) -> None:
        self._requests.clear()


voice_limiter = RateLimiter(VOICE_REQUESTS_PER_MINUTE, WINDOW_SECONDS)
