import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mcp_server.server import search_policies

DATASET_PATH = Path(__file__).resolve().parent / "rag_dataset.json"


def run_eval() -> None:
    cases = json.loads(DATASET_PATH.read_text(encoding="utf-8"))

    in_policy_total = 0
    in_policy_hits = 0
    out_of_policy_total = 0
    out_of_policy_rejected = 0

    for idx, case in enumerate(cases, start=1):
        query = case["query"]
        expected = case["expected_section"]
        result = search_policies(query, top_k=3)
        matches = result["matches"]
        returned_sections = [m["section_title"] for m in matches]
        top_info = (
            f"{matches[0]['section_title']} ({matches[0]['similarity']})"
            if matches
            else "No match"
        )

        if expected is not None:
            in_policy_total += 1
            passed = expected in returned_sections
            if passed:
                in_policy_hits += 1
        else:
            out_of_policy_total += 1
            passed = not result["found"]
            if passed:
                out_of_policy_rejected += 1

        status = "PASS" if passed else "FAIL"
        print(f"[{status}] #{idx} | expected={expected} | top={top_info}")
        if not passed:
            print(f"       query={query}")
            print(f"       returned={returned_sections}")

    recall_at_3 = (in_policy_hits / in_policy_total) * 100 if in_policy_total else 0.0
    rejection_rate = (
        (out_of_policy_rejected / out_of_policy_total) * 100
        if out_of_policy_total
        else 0.0
    )

    print("\n--- RAG Retrieval Eval Summary ---")
    print(f"Recall@3 (in-policy):    {in_policy_hits}/{in_policy_total} ({recall_at_3:.1f}%)")
    print(
        f"Out-of-scope rejection:  {out_of_policy_rejected}/{out_of_policy_total} ({rejection_rate:.1f}%)"
    )


if __name__ == "__main__":
    run_eval()