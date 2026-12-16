import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import time
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parent.parent / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.agent.runner import build_llm_provider, run_investigation  # noqa: E402
from app.logging_config import configure_json_logging  # noqa: E402


def _columns_match(expected: list[str], actual: list[str], sql: str) -> bool:
    """Equality columns may come in any order, but a sorted column must stay last."""
    if sorted(actual) != sorted(expected):
        return False
    return "ORDER BY" not in sql.upper() or actual == expected or actual[-1] == expected[-1]


def run_single_eval(
    cases: list[dict[str, Any]],
    provider,
    inter_case_delay_s: float = 0.0,
) -> dict[str, Any]:
    results: list[dict[str, Any]] = []
    diagnosis_correct = 0
    index_cases_total = 0
    columns_correct = 0
    refusal_cases_total = 0
    refusal_correct = 0

    latencies_ms: list[float] = []
    tokens_list: list[int] = []
    steps_list: list[int] = []

    for idx, case in enumerate(cases):
        if idx > 0 and inter_case_delay_s > 0:
            time.sleep(inter_case_delay_s)

        expected_dec = case["expected_decision"]
        if expected_dec == "PROPOSED":
            index_cases_total += 1
        else:
            refusal_cases_total += 1

        t0 = time.perf_counter()
        try:
            res = run_investigation(case["sql"], llm=provider)
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            actual_dec = res["status"]
            prop = res.get("proposal")
            diag_ok = actual_dec == expected_dec

            if expected_dec == "PROPOSED":
                actual_table = prop["table_name"] if prop else None
                actual_cols = prop["columns"] if prop else []
                cols_ok = (
                    diag_ok
                    and actual_table == case["expected_table"]
                    and _columns_match(case["expected_columns"], actual_cols, case["sql"])
                )
                if diag_ok and actual_table == case["expected_table"]:
                    diagnosis_correct += 1
                if cols_ok:
                    columns_correct += 1
            else:
                actual_table = None
                actual_cols = []
                cols_ok = actual_dec == "NO_INDEX_NEEDED" and prop is None
                if cols_ok:
                    diagnosis_correct += 1
                    refusal_correct += 1

            latencies_ms.append(elapsed_ms)
            tokens_list.append(int(res.get("total_tokens", 0)))
            steps_list.append(int(res.get("steps_used", 0)))

            results.append(
                {
                    "id": case["id"],
                    "category": case["category"],
                    "expected_decision": expected_dec,
                    "actual_decision": actual_dec,
                    "expected_table": case["expected_table"],
                    "actual_table": actual_table,
                    "expected_columns": case["expected_columns"],
                    "actual_columns": actual_cols,
                    "diagnosis_ok": diag_ok,
                    "columns_ok": cols_ok if expected_dec == "PROPOSED" else None,
                    "refusal_ok": cols_ok if expected_dec == "NO_INDEX_NEEDED" else None,
                    "latency_ms": round(elapsed_ms, 2),
                    "steps_used": res["steps_used"],
                    "total_tokens": res["total_tokens"],
                    "run_id": res["run_id"],
                    "diagnosis": res["diagnosis"],
                    "error": None,
                }
            )
        except Exception as exc:
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            latencies_ms.append(elapsed_ms)
            results.append(
                {
                    "id": case["id"],
                    "category": case["category"],
                    "expected_decision": expected_dec,
                    "actual_decision": "ERROR",
                    "expected_table": case["expected_table"],
                    "actual_table": None,
                    "expected_columns": case["expected_columns"],
                    "actual_columns": [],
                    "diagnosis_ok": False,
                    "columns_ok": False if expected_dec == "PROPOSED" else None,
                    "refusal_ok": False if expected_dec == "NO_INDEX_NEEDED" else None,
                    "latency_ms": round(elapsed_ms, 2),
                    "steps_used": 0,
                    "total_tokens": 0,
                    "run_id": None,
                    "diagnosis": "",
                    "error": f"{type(exc).__name__}: {exc}",
                }
            )

    n = len(cases)
    avg_latency = round(sum(latencies_ms) / max(n, 1), 2)
    avg_tokens = round(sum(tokens_list) / max(len(tokens_list), 1), 1)
    avg_steps = round(sum(steps_list) / max(len(steps_list), 1), 2)

    return {
        "total_cases": n,
        "scores": {
            "no_answer_errors": sum(1 for r in results if r["error"]),
            "diagnosis_correct": diagnosis_correct,
            "diagnosis_accuracy": f"{diagnosis_correct}/{n} ({diagnosis_correct / max(n, 1) * 100:.1f}%)",
            "columns_correct": columns_correct,
            "index_cases_total": index_cases_total,
            "index_columns_accuracy": f"{columns_correct}/{index_cases_total} ({columns_correct / max(index_cases_total, 1) * 100:.1f}%)",
            "refusal_correct": refusal_correct,
            "refusal_cases_total": refusal_cases_total,
            "refusal_accuracy": f"{refusal_correct}/{refusal_cases_total} ({refusal_correct / max(refusal_cases_total, 1) * 100:.1f}%)",
            "avg_latency_ms": avg_latency,
            "avg_tokens": avg_tokens,
            "avg_steps": avg_steps,
        },
        "cases": results,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Query Doctor evaluation suite")
    parser.add_argument("--cases", default="cases.json", help="Path to cases JSON relative to evals/ or absolute")
    parser.add_argument("--repeats", type=int, default=1, help="Number of full evaluation repeats")
    parser.add_argument("--delay", type=float, default=0.0, help="Seconds to pause between cases (free-tier pacing)")
    parser.add_argument("--tag", default="", help="Optional label (e.g., baseline, holdout)")
    args = parser.parse_args()

    configure_json_logging("WARNING")
    os.environ["LLM_FALLBACK_MODELS"] = ""  # a score must belong to one model
    evals_dir = Path(__file__).resolve().parent
    cases_path = Path(args.cases)
    if not cases_path.is_absolute():
        cases_path = evals_dir / cases_path
    cases = json.loads(cases_path.read_text(encoding="utf-8"))
    provider = build_llm_provider()

    now = datetime.now(timezone.utc)
    date_str = now.strftime("%Y-%m-%d")
    safe_model = provider.model_name.replace("/", "_").replace(":", "_")
    tag_suffix = f"_{args.tag}" if args.tag else ""

    out_dir = evals_dir / "results"
    out_dir.mkdir(parents=True, exist_ok=True)

    run_reports = []
    for rep in range(1, max(1, args.repeats) + 1):
        single = run_single_eval(cases, provider, inter_case_delay_s=args.delay)
        report = {
            "date_utc": datetime.now(timezone.utc).isoformat(),
            "model": provider.model_name,
            "repeat": rep,
            "total_repeats": args.repeats,
            "cases_file": cases_path.name,
            **single,
        }
        run_suffix = f"_run{rep}" if args.repeats > 1 else ""
        out_path = out_dir / f"eval_{date_str}_{safe_model}{tag_suffix}{run_suffix}.json"
        out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
        run_reports.append({"file": out_path.name, "scores": report["scores"]})

        for c in single["cases"]:
            detail = c["error"] or f"{c['actual_table']} {c['actual_columns']}"
            print(f"{c['id']}: {c['actual_decision']} {detail}", flush=True)

    print(json.dumps({"model": provider.model_name, "runs": run_reports}, indent=2))


if __name__ == "__main__":
    main()
