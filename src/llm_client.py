"""Gemini API client with rate pacing, retries, response caching, tool calling, and JSONL logging."""

from __future__ import annotations

import hashlib
import json
import os
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

from dotenv import load_dotenv
from google import genai
from google.genai import errors as genai_errors
from google.genai import types

from src.lookup_tool import lookup_vendor
from src.schema import SupplierExtraction


class NonRetryableAPIError(RuntimeError):
    """Raised when an API error should not be retried (for example HTTP 400)."""


@dataclass
class RunTotals:
    """Tracks aggregate API usage and estimated costs for a run."""

    requests: int = 0
    cache_hits: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    cost_egp: float = 0.0


def extract_status_code(exc: Exception) -> Optional[int]:
    """Extract an HTTP status code from a google-genai exception or mock error."""
    for attr in ("code", "status_code"):
        val = getattr(exc, attr, None)
        if isinstance(val, int):
            return val
    msg = str(exc)
    for code in (400, 401, 403, 404, 429, 500, 502, 503, 504):
        if f"{code} " in msg or f"code': {code}" in msg or f"code={code}" in msg:
            return code
    return None


def is_retryable_error(exc: Exception) -> bool:
    """Retry 429, 5xx, and transient network/timeout errors; do not retry 400/4xx."""
    if isinstance(exc, NonRetryableAPIError):
        return False
    status = extract_status_code(exc)
    if status is not None:
        return status == 429 or 500 <= status < 600
    if isinstance(exc, (TimeoutError, ConnectionError, OSError)):
        return True
    msg = str(exc).lower()
    if any(tok in msg for tok in ("429", "rate limit", "resource_exhausted", "unavailable", "timeout")):
        return True
    return False


class LLMClient:
    """Single point of access to the Gemini API for supplier extraction."""

    def __init__(
        self,
        config_path: Path,
        cache_dir: Path,
        log_path: Path,
        generate_fn: Optional[Callable[..., Any]] = None,
        sleep_fn: Callable[[float], None] = time.sleep,
        clock_fn: Callable[[], float] = time.monotonic,
        enable_cache: bool = True,
    ) -> None:
        load_dotenv()
        with open(config_path, mode="r", encoding="utf-8") as f:
            self.config = json.load(f)

        self.model: str = self.config["model"]
        self.timeout_seconds: int = int(self.config.get("timeout_seconds", 60))
        self.requests_per_minute: float = float(self.config.get("requests_per_minute", 10))
        self.min_interval: float = 60.0 / self.requests_per_minute if self.requests_per_minute > 0 else 0.0
        self.max_retries: int = int(self.config.get("max_retries", 4))
        self.backoff_schedule: list[float] = [float(x) for x in self.config.get("retry_backoff_seconds", [2, 4, 8])]
        self.max_tool_rounds: int = int(self.config.get("max_tool_rounds", 3))
        self.input_price: float = float(self.config.get("input_price_per_1m_usd", 0.30))
        self.output_price: float = float(self.config.get("output_price_per_1m_usd", 2.50))
        self.usd_to_egp: float = float(self.config.get("usd_to_egp", 50.0))

        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.log_path = Path(log_path)
        self.log_path.parent.mkdir(parents=True, exist_ok=True)

        self.sleep_fn = sleep_fn
        self.clock_fn = clock_fn
        self.enable_cache = enable_cache
        self._last_request_ts: Optional[float] = None
        self.totals = RunTotals()

        if generate_fn is not None:
            self._generate_fn = generate_fn
            self._client = None
        else:
            api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
            if not api_key:
                raise RuntimeError("Missing GEMINI_API_KEY environment variable.")
            self._client = genai.Client(
                api_key=api_key,
                http_options=types.HttpOptions(timeout=self.timeout_seconds * 1000),
            )
            self._generate_fn = self._client.models.generate_content

    def estimate_cost(self, input_tokens: int, output_tokens: int) -> tuple[float, float]:
        """Return (cost_usd, cost_egp) rounded cleanly."""
        cost_usd = (input_tokens * self.input_price + output_tokens * self.output_price) / 1_000_000.0
        cost_egp = cost_usd * self.usd_to_egp
        return cost_usd, cost_egp

    def _pace(self) -> None:
        if self.min_interval <= 0 or self._last_request_ts is None:
            return
        elapsed = self.clock_fn() - self._last_request_ts
        remaining = self.min_interval - elapsed
        if remaining > 0:
            self.sleep_fn(remaining)

    def _log_call(
        self,
        registration_id: str,
        step: str,
        input_tokens: int,
        output_tokens: int,
        latency_ms: int,
        attempt: int,
        status: str,
        cache_hit: bool,
    ) -> tuple[float, float]:
        cost_usd, cost_egp = self.estimate_cost(input_tokens, output_tokens)
        record = {
            "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "registration_id": registration_id,
            "step": step,
            "model": self.model,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "latency_ms": latency_ms,
            "attempt": attempt,
            "status": status,
            "cache_hit": cache_hit,
            "est_cost_usd": round(cost_usd, 8),
            "est_cost_egp": round(cost_egp, 6),
        }
        with open(self.log_path, mode="a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
        return cost_usd, cost_egp

    def call_with_retry(
        self,
        registration_id: str,
        step: str,
        contents: Any,
        config: Any,
    ) -> tuple[Any, dict[str, Any]]:
        """Execute one Gemini generate_content call with pacing, retries, and logging."""
        last_exc: Optional[Exception] = None
        for attempt in range(1, self.max_retries + 1):
            self._pace()
            start = self.clock_fn()
            try:
                self._last_request_ts = self.clock_fn()
                response = self._generate_fn(model=self.model, contents=contents, config=config)
                latency_ms = int((self.clock_fn() - start) * 1000)

                usage = getattr(response, "usage_metadata", None)
                in_tok = int(getattr(usage, "prompt_token_count", 0) or 0)
                cand_tok = int(getattr(usage, "candidates_token_count", 0) or 0)
                think_tok = int(getattr(usage, "thoughts_token_count", 0) or 0)
                out_tok = cand_tok + think_tok

                cost_usd, cost_egp = self._log_call(
                    registration_id=registration_id,
                    step=step,
                    input_tokens=in_tok,
                    output_tokens=out_tok,
                    latency_ms=latency_ms,
                    attempt=attempt,
                    status="ok",
                    cache_hit=False,
                )
                self.totals.requests += 1
                self.totals.input_tokens += in_tok
                self.totals.output_tokens += out_tok
                self.totals.cost_usd += cost_usd
                self.totals.cost_egp += cost_egp

                return response, {
                    "requests": 1,
                    "input_tokens": in_tok,
                    "output_tokens": out_tok,
                    "est_cost_usd": cost_usd,
                    "est_cost_egp": cost_egp,
                    "cache_hit": False,
                }
            except Exception as exc:
                latency_ms = int((self.clock_fn() - start) * 1000)
                last_exc = exc
                status_code = extract_status_code(exc)
                status_label = f"error_{status_code}" if status_code else f"error:{type(exc).__name__}"
                self._log_call(
                    registration_id=registration_id,
                    step=step,
                    input_tokens=0,
                    output_tokens=0,
                    latency_ms=latency_ms,
                    attempt=attempt,
                    status=status_label,
                    cache_hit=False,
                )
                if not is_retryable_error(exc) or attempt >= self.max_retries:
                    raise
                delay = self.backoff_schedule[min(attempt - 1, len(self.backoff_schedule) - 1)]
                self.sleep_fn(delay)

        assert last_exc is not None
        raise last_exc

    def _cache_key(self, registration_id: str, raw_text: str, prompt_version: str, prompt_text: str) -> str:
        payload = f"{self.model}\n{prompt_version}\n{prompt_text}\n{raw_text}".encode("utf-8")
        return hashlib.sha256(payload).hexdigest()

    def extract_with_tools(
        self,
        registration_id: str,
        raw_text: str,
        prompt_text: str,
        prompt_version: str,
    ) -> dict[str, Any]:
        """Run structured extraction with lookup_vendor function calling (max 3 rounds) and cache."""
        key = self._cache_key(registration_id, raw_text, prompt_version, prompt_text)
        cache_file = self.cache_dir / f"{registration_id}_{prompt_version}.json"
        if self.enable_cache and cache_file.exists():
            with open(cache_file, mode="r", encoding="utf-8") as f:
                cached = json.load(f)
            if cached.get("cache_key") == key:
                self.totals.cache_hits += 1
                self._log_call(
                    registration_id=registration_id,
                    step="cache",
                    input_tokens=0,
                    output_tokens=0,
                    latency_ms=0,
                    attempt=1,
                    status="cache_hit",
                    cache_hit=True,
                )
                return {
                    "extraction": SupplierExtraction.model_validate(cached["extraction"]),
                    "tool_matches": cached.get("tool_matches", []),
                    "requests": 0,
                    "input_tokens": 0,
                    "output_tokens": 0,
                    "est_cost_usd": 0.0,
                    "est_cost_egp": 0.0,
                    "cache_hit": True,
                }

        tool_cfg = types.GenerateContentConfig(
            system_instruction=prompt_text,
            tools=[lookup_vendor],
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            response_mime_type="application/json",
            response_schema=SupplierExtraction,
            temperature=0.0,
        )

        contents: list[Any] = [
            f"Registration ID: {registration_id}\n\nRegistration Content:\n{raw_text}"
        ]
        tool_matches: list[dict[str, Any]] = []
        reg_requests = 0
        reg_in_tok = 0
        reg_out_tok = 0
        reg_cost_usd = 0.0
        reg_cost_egp = 0.0
        extraction: Optional[SupplierExtraction] = None

        for round_idx in range(1, self.max_tool_rounds + 1):
            resp, meta = self.call_with_retry(
                registration_id=registration_id,
                step=f"extract_round_{round_idx}",
                contents=contents,
                config=tool_cfg,
            )
            reg_requests += meta["requests"]
            reg_in_tok += meta["input_tokens"]
            reg_out_tok += meta["output_tokens"]
            reg_cost_usd += meta["est_cost_usd"]
            reg_cost_egp += meta["est_cost_egp"]

            fcalls = getattr(resp, "function_calls", None) or []
            if fcalls:
                contents.append(resp.candidates[0].content)
                response_parts = []
                for fc in fcalls:
                    if fc.name == "lookup_vendor":
                        args = dict(fc.args or {})
                        res = lookup_vendor(
                            tax_id=str(args.get("tax_id") or ""),
                            iban=str(args.get("iban") or ""),
                            name=str(args.get("name") or ""),
                        )
                        tool_matches.extend(res)
                        response_parts.append(
                            types.Part.from_function_response(
                                name="lookup_vendor",
                                response={"matches": res},
                            )
                        )
                contents.append(types.Content(role="user", parts=response_parts))
                continue

            text = getattr(resp, "text", None)
            if text:
                extraction = SupplierExtraction.model_validate_json(text)
                break

        if extraction is None:
            # Fallback if the model exhausted tool rounds while still calling lookup_vendor.
            final_cfg = types.GenerateContentConfig(
                system_instruction=prompt_text,
                response_mime_type="application/json",
                response_schema=SupplierExtraction,
                temperature=0.0,
            )
            contents.append("Now return only the final structured JSON matching the schema.")
            resp, meta = self.call_with_retry(
                registration_id=registration_id,
                step="extract_final",
                contents=contents,
                config=final_cfg,
            )
            reg_requests += meta["requests"]
            reg_in_tok += meta["input_tokens"]
            reg_out_tok += meta["output_tokens"]
            reg_cost_usd += meta["est_cost_usd"]
            reg_cost_egp += meta["est_cost_egp"]
            extraction = SupplierExtraction.model_validate_json(resp.text)

        if self.enable_cache:
            with open(cache_file, mode="w", encoding="utf-8") as f:
                json.dump(
                    {
                        "cache_key": key,
                        "registration_id": registration_id,
                        "prompt_version": prompt_version,
                        "model": self.model,
                        "extraction": extraction.model_dump(),
                        "tool_matches": tool_matches,
                    },
                    f,
                    ensure_ascii=False,
                    indent=2,
                )

        return {
            "extraction": extraction,
            "tool_matches": tool_matches,
            "requests": reg_requests,
            "input_tokens": reg_in_tok,
            "output_tokens": reg_out_tok,
            "est_cost_usd": reg_cost_usd,
            "est_cost_egp": reg_cost_egp,
            "cache_hit": False,
        }
