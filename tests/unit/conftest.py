from __future__ import annotations

from collections.abc import Iterator

import pytest
from pytest_socket import disable_socket, enable_socket


@pytest.fixture(autouse=True)
def _no_network() -> Iterator[None]:
    """Unit-Tests dürfen nie ins Netz, auch nicht nach localhost."""
    disable_socket(allow_unix_socket=True)
    yield
    enable_socket()
