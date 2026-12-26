"""CLI runner for Qamh Foods Vendor Validation Service."""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
import sys
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.decide import evaluate_registration
from src.llm_client import LLMClient


def format_match_for_csv(m: dict[str, str]) -> str:
    """Serialize a match entry concisely for CSV list joining."""
    target = m.get("vendor_id") or m.get("registration_id") or ""
    status = m.get("status")
    if status:
        return f"{m['rule']}:{target}({status})"
    return f"{m['rule']}:{target}"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Validate new supplier registrations for Qamh Foods.")
    parser.add_argument(
        "--prompt-version",
        default=None,
        help="Prompt file stem inside prompts/ (defaults to config.json prompt_version).",
    )
    parser.add_argument(
        "--only",
        nargs="*",
        default=None,
        help="Optional registration IDs to process, e.g. REG-001 REG-003 REG-008.",
    )
    parser.add_argument(
        "--no-cache",
        action="store_true",
        help="Bypass response cache reads/writes for this run.",
    )
    parser.add_argument(
        "--reset-logs",
        action="store_true",
        help="Clear logs/llm_calls.jsonl and out/approved|rejected|errors before starting.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    config_path = ROOT / "config.json"
    with open(config_path, mode="r", encoding="utf-8") as f:
        config = json.load(f)

    prompt_version: str = args.prompt_version or config.get("prompt_version", "extract_v2")
    prompt_path = ROOT / "prompts" / f"{prompt_version}.txt"
    prompt_text = prompt_path.read_text(encoding="utf-8")

    out_dir = ROOT / "out"
    approved_dir = out_dir / "approved"
    rejected_dir = out_dir / "rejected"
    errors_dir = out_dir / "errors"
    cache_dir = out_dir / "cache"
    log_path = ROOT / "logs" / "llm_calls.jsonl"

    for d in (approved_dir, rejected_dir, errors_dir, cache_dir):
        d.mkdir(parents=True, exist_ok=True)
    log_path.parent.mkdir(parents=True, exist_ok=True)

    if args.reset_logs:
        if log_path.exists():
            log_path.unlink()
        for d in (approved_dir, rejected_dir, errors_dir):
            for p in d.glob("*.json"):
                p.unlink()

    reg_files = sorted((ROOT / "data" / "registrations").glob("REG-*"))
    if args.only:
        wanted = {x.upper() for x in args.only}
        reg_files = [p for p in reg_files if p.stem.upper() in wanted]

    client = LLMClient(
        config_path=config_path,
        cache_dir=cache_dir,
        log_path=log_path,
        enable_cache=not args.no_cache,
    )

    approved_tax_ids: dict[str, str] = {}
    summary_rows: list[dict[str, Any]] = []
    counts = {"approved": 0, "rejected": 0, "error": 0}

    for reg_path in reg_files:
        reg_id = reg_path.stem
        raw_text = reg_path.read_text(encoding="utf-8")
        try:
            res = client.extract_with_tools(
                registration_id=reg_id,
                raw_text=raw_text,
                prompt_text=prompt_text,
                prompt_version=prompt_version,
            )
            record = evaluate_registration(
                registration_id=reg_id,
                source_file=reg_path.name,
                extraction=res["extraction"],
                approved_tax_ids=approved_tax_ids,
                prompt_version=prompt_version,
                model_name=client.model,
                vendor_master_path=ROOT / "data" / "vendor_master.csv",
                tool_matches=res["tool_matches"],
            )
            target_dir = approved_dir if record["decision"] == "approved" else rejected_dir
            (target_dir / f"{reg_id}.json").write_text(
                json.dumps(record, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            counts[record["decision"]] += 1
            summary_rows.append(
                {
                    "registration_id": reg_id,
                    "source_file": reg_path.name,
                    "decision": record["decision"],
                    "reasons": "|".join(record["reasons"]),
                    "warnings": "|".join(record["warnings"]),
                    "matches": "|".join(format_match_for_csv(m) for m in record["matches"]),
                    "requests": res["requests"],
                    "input_tokens": res["input_tokens"],
                    "output_tokens": res["output_tokens"],
                    "est_cost_usd": f"{res['est_cost_usd']:.8f}",
                    "est_cost_egp": f"{res['est_cost_egp']:.6f}",
                }
            )
            print(
                f"[{reg_id}] {record['decision']} | reasons={record['reasons']} | "
                f"warnings={record['warnings']} | req={res['requests']} cache={res['cache_hit']}"
            )
        except Exception as exc:
            counts["error"] += 1
            err_payload = {
                "registration_id": reg_id,
                "source_file": reg_path.name,
                "decision": "error",
                "error": str(exc),
                "prompt_version": prompt_version,
                "model": client.model,
            }
            (errors_dir / f"{reg_id}.json").write_text(
                json.dumps(err_payload, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            summary_rows.append(
                {
                    "registration_id": reg_id,
                    "source_file": reg_path.name,
                    "decision": "error",
                    "reasons": f"API_ERROR:{type(exc).__name__}",
                    "warnings": "",
                    "matches": "",
                    "requests": 0,
                    "input_tokens": 0,
                    "output_tokens": 0,
                    "est_cost_usd": "0.00000000",
                    "est_cost_egp": "0.000000",
                }
            )
            print(f"[{reg_id}] ERROR -> {exc}")

    summary_path = out_dir / "run_summary.csv"
    fieldnames = [
        "registration_id",
        "source_file",
        "decision",
        "reasons",
        "warnings",
        "matches",
        "requests",
        "input_tokens",
        "output_tokens",
        "est_cost_usd",
        "est_cost_egp",
    ]
    with open(summary_path, mode="w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(summary_rows)

    n_processed = len(summary_rows)
    scale = (config.get("monthly_registrations_estimate", 40) / n_processed) if n_processed else 0.0
    monthly_usd = client.totals.cost_usd * scale
    monthly_egp = client.totals.cost_egp * scale

    print("\n=== Run Totals ===")
    print(f"Processed: {n_processed} (approved={counts['approved']}, rejected={counts['rejected']}, error={counts['error']})")
    print(f"API Requests: {client.totals.requests} (cache hits: {client.totals.cache_hits})")
    print(f"Input tokens: {client.totals.input_tokens}")
    print(f"Output tokens: {client.totals.output_tokens}")
    print(f"Estimated cost: ${client.totals.cost_usd:.6f} USD ({client.totals.cost_egp:.4f} EGP)")
    print(
        f"Monthly estimate ({config.get('monthly_registrations_estimate', 40)} regs): "
        f"${monthly_usd:.6f} USD ({monthly_egp:.4f} EGP)"
    )


if __name__ == "__main__":
    main()
