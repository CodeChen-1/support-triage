import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.extractor import extract_ticket

DATASET_PATH = Path(__file__).parent / "dataset.json"
REQUEST_DELAY_SECONDS = 4.2


def run_eval() -> None:
    cases = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    total = len(cases)

    valid_schema = 0
    category_correct = 0
    order_id_correct = 0
    latencies: list[float] = []
    failures: list[str] = []

    for i, case in enumerate(cases, start=1):
        start = time.perf_counter()
        try:
            result = extract_ticket(case["subject"], case["body"])
            elapsed = time.perf_counter() - start
            latencies.append(elapsed)
            valid_schema += 1

            cat_ok = result.category == case["expected_category"]
            oid_ok = result.order_id == case["expected_order_id"]

            if cat_ok:
                category_correct += 1
            if oid_ok:
                order_id_correct += 1

            if not (cat_ok and oid_ok):
                failures.append(
                    f"Case #{case['id']}: "
                    f"category={result.category} (expected {case['expected_category']}), "
                    f"order_id={result.order_id} (expected {case['expected_order_id']})"
                )
        except Exception as exc:
            failures.append(f"Case #{case['id']}: CRASHED ({exc})")

        print(f"Completed {i}/{total}")
        if i < total:
            time.sleep(REQUEST_DELAY_SECONDS)

    avg_latency = sum(latencies) / len(latencies) if latencies else 0.0

    print("\n--- Phase 1 Eval Results ---")
    print(f"Schema validity : {valid_schema}/{total} ({valid_schema / total:.0%})")
    print(f"Category acc    : {category_correct}/{total} ({category_correct / total:.0%})")
    print(f"order_id acc    : {order_id_correct}/{total} ({order_id_correct / total:.0%})")
    print(f"Avg latency     : {avg_latency:.2f}s")

    if failures:
        print("\n--- Mismatches ---")
        for item in failures:
            print(f"- {item}")


if __name__ == "__main__":
    run_eval()