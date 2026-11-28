"""Circuit Breaker pro Provider."""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field

from llm_gateway.config import CircuitBreakerConfig


@dataclass
class _State:
    failures: deque[float] = field(default_factory=deque)
    open_until: float = 0.0


class CircuitBreaker:
    """Öffnet nach `failure_threshold` Fehlern in `window_s` für `cooldown_s`.

    Danach ist der Provider wieder freigegeben (half-open): Ein Erfolg setzt den
    Zähler zurück, ein erneuter Fehler öffnet sofort wieder.
    """

    def __init__(self, cfg: CircuitBreakerConfig, clock: Callable[[], float] = time.monotonic):
        self.cfg = cfg
        self.clock = clock
        self._states: dict[str, _State] = {}

    def _state(self, provider: str) -> _State:
        return self._states.setdefault(provider, _State())

    def is_open(self, provider: str) -> bool:
        return self.clock() < self._state(provider).open_until

    def record_success(self, provider: str) -> None:
        st = self._state(provider)
        st.failures.clear()
        st.open_until = 0.0

    def record_failure(self, provider: str) -> None:
        now = self.clock()
        st = self._state(provider)
        half_open = st.open_until and now >= st.open_until
        st.failures.append(now)
        while st.failures and now - st.failures[0] > self.cfg.window_s:
            st.failures.popleft()
        if half_open or len(st.failures) >= self.cfg.failure_threshold:
            st.open_until = now + self.cfg.cooldown_s
            st.failures.clear()
