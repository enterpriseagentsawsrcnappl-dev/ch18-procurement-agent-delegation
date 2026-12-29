import pytest

from app.agent import BuyerAgent
from app.config import Settings
from app.llm import OfflineModel
from app.seed import seed
from app.store import MemoryStore


class FakeClock:
    def __init__(self, now: float = 1_000_000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        self.now += 0.5
        return self.now


@pytest.fixture
def store():
    s = MemoryStore()
    seed(s)
    return s


@pytest.fixture
def settings():
    return Settings(quote_timeout_seconds=60.0)


@pytest.fixture
def agent(store, settings):
    return BuyerAgent(store, OfflineModel(), settings, clock=FakeClock())


@pytest.fixture
def collected(agent):
    req = agent.create_request("BUYER-01", "BOLT-M6", 100, None)
    return agent.collect(req["id"], "BUYER-01")
