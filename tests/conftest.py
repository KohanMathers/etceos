from __future__ import annotations

import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from etceos import Eos
from etceos.testing import FakeEos

FIXTURES = Path(__file__).parent / "fixtures"
BASIC = FIXTURES / "basic.json"


@pytest.fixture
def fake() -> Iterator[FakeEos]:
    with FakeEos(show=BASIC, chunk_size=7) as f:
        yield f


@pytest.fixture
def eos(fake: FakeEos) -> Iterator[Eos]:
    with Eos(fake.host, port=fake.port, timeout=1.0, auto_reconnect=False) as e:
        end = time.time() + 2
        while not fake.filters and time.time() < end:
            time.sleep(0.01)
        yield e


@pytest.fixture
def dry() -> Iterator[Eos]:
    with Eos(dry_run=True) as e:
        yield e
