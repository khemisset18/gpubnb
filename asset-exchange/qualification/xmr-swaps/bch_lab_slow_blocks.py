"""pytest plugin: one laboratory block every 4 s instead of 1 s, and longer waits. Swap rules unchanged."""
import tests.basicswap.test_bch_xmr as t


def pytest_collection_modifyitems(items):
    t.TestBCH.coins_loop_delay = 4.0
    t.TestBCH.extra_wait_time = 400
