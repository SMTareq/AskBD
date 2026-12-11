from app.ratelimit import SlidingWindowLimiter, client_ip


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def test_blocks_after_limit_and_recovers():
    clock = Clock()
    lim = SlidingWindowLimiter(2, 60, clock)
    assert lim.allow("a") and lim.allow("a")
    assert not lim.allow("a")
    assert 1 <= lim.retry_after("a") <= 61
    clock.t = 61
    assert lim.allow("a")


def test_keys_are_separate():
    lim = SlidingWindowLimiter(1, 60, Clock())
    assert lim.allow("a") and lim.allow("b") and not lim.allow("a")


def test_zero_means_unlimited():
    lim = SlidingWindowLimiter(0, 60, Clock())
    assert all(lim.allow("a") for _ in range(100))


def test_client_ip_only_trusts_header_behind_proxy():
    assert client_ip("1.2.3.4, 10.0.0.1", "10.0.0.1", True) == "1.2.3.4"
    assert client_ip("1.2.3.4", "10.0.0.1", False) == "10.0.0.1"
    assert client_ip(None, None, True) == "unknown"
