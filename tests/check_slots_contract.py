"""Verify the shared slot fixtures against the Python reference implementation.

Usage:
    python3 tests/check_slots_contract.py [php_output.json]

Runs the production availability calculation against the same fixtures.
"""

import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tg_psy"))

from bot.slots import available_times  # noqa: E402


def expected(case: dict) -> list[str]:
    return available_times(
        [(w["start"], w["end"]) for w in case["windows"]], [],
        case["date"], datetime.fromisoformat(case["now"]),
        int(case["slot_minutes"]), int(case["lead_minutes"]),
    )


def main() -> int:
    fixtures = json.loads((ROOT / "tests" / "fixtures" / "slots_cases.json").read_text(encoding="utf-8"))
    php_out = None
    if len(sys.argv) > 1:
        php_out = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    failures = 0
    for case in fixtures["cases"]:
        exp = expected(case)
        case_ok = True
        if exp != case["expected"]:
            print(f"FIXTURE MISMATCH {case['name']}: computed={exp} fixture={case['expected']}")
            failures += 1
            case_ok = False
        if php_out is not None and php_out.get(case["name"]) != case["expected"]:
            print(f"PHP MISMATCH {case['name']}: php={php_out.get(case['name'])} expected={case['expected']}")
            failures += 1
            case_ok = False
        if case_ok:
            print(f"OK {case['name']}: {exp}")
    if failures:
        print(f"{failures} contract mismatch(es)")
        return 1
    print("slots contract OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
