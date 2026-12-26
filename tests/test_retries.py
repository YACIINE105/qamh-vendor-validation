"""Unit tests for LLMClient retry/backoff logic and non-retryable 400 handling."""

from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.llm_client import LLMClient


class FakeHTTPError(Exception):
    """Simple HTTP-like exception carrying a status code."""

    def __init__(self, code: int, message: str) -> None:
        super().__init__(f"{code} {message}")
        self.code = code


def test_retries_twice_on_429_and_succeeds_on_third() -> None:
    """Fake two 429 failures followed by success on the 3rd attempt."""
    attempts = {"count": 0}
    sleeps: list[float] = []
    now = {"t": 100.0}

    def fake_clock() -> float:
        return now["t"]

    def fake_sleep(sec: float) -> None:
        sleeps.append(sec)
        now["t"] += sec

    def fake_generate(**kwargs):
        attempts["count"] += 1
        if attempts["count"] == 1:
            raise FakeHTTPError(429, "RESOURCE_EXHAUSTED")
        if attempts["count"] == 2:
            raise FakeHTTPError(503, "UNAVAILABLE")
        return SimpleNamespace(
            text="{}",
            function_calls=[],
            usage_metadata=SimpleNamespace(
                prompt_token_count=100,
                candidates_token_count=20,
                thoughts_token_count=5,
            ),
        )

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        client = LLMClient(
            config_path=ROOT / "config.json",
            cache_dir=tmp_path / "cache",
            log_path=tmp_path / "llm_calls.jsonl",
            generate_fn=fake_generate,
            sleep_fn=fake_sleep,
            clock_fn=fake_clock,
        )
        client.min_interval = 0.0  # isolate retry backoff from RPM pacing
        resp, meta = client.call_with_retry(
            registration_id="REG-TEST",
            step="extract_round_1",
            contents="test",
            config={},
        )
        assert resp.text == "{}"
        assert attempts["count"] == 3
        assert sleeps == [2.0, 4.0]
        assert meta["output_tokens"] == 25
        lines = (tmp_path / "llm_calls.jsonl").read_text(encoding="utf-8").strip().splitlines()
        assert len(lines) == 3


def test_does_not_retry_400_error() -> None:
    """HTTP 400 errors must fail immediately without backoff retries."""
    attempts = {"count": 0}
    sleeps: list[float] = []

    def fake_generate(**kwargs):
        attempts["count"] += 1
        raise FakeHTTPError(400, "INVALID_ARGUMENT")

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        client = LLMClient(
            config_path=ROOT / "config.json",
            cache_dir=tmp_path / "cache",
            log_path=tmp_path / "llm_calls.jsonl",
            generate_fn=fake_generate,
            sleep_fn=sleeps.append,
        )
        raised = False
        try:
            client.call_with_retry(
                registration_id="REG-400",
                step="extract_round_1",
                contents="bad",
                config={},
            )
        except FakeHTTPError as exc:
            raised = exc.code == 400
        assert raised is True
        assert attempts["count"] == 1
        assert sleeps == []


if __name__ == "__main__":
    test_retries_twice_on_429_and_succeeds_on_third()
    test_does_not_retry_400_error()
    print("All retry tests passed!")
