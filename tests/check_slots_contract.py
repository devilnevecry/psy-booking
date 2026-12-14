"""Verify the shared slot fixtures against the Python reference implementation.

Usage:
    python3 tests/check_slots_contract.py [php_output.json]

Computes the expected slots with bot.slots.generate_possible_times plus the
documented earliest-filter semantics, asserts they match the fixture
expectations, and (when given) compares the PHP slot_times() output.
"""

import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tg_psy"))

from bot.slots import _parse_time, generate_possible_times  # noqa: E402


def expected(case: dict) -> list[str]:
    now = datetime.fromisoformat(case["now"])
    today = now.date().isoformat()
    date = case["date"]
    if date < today:
        return []
    earliest = None
    if date == today:
        earliest = now.hour * 60 + now.minute + int(case["lead_minutes"])
    found = set()
    for w in case["windows"]:
        for slot in generate_possible_times(w["start"], w["end"], int(case["slot_minutes"])):
            if earliest is not None and _parse_time(slot) <= earliest:
                continue
            found.add(slot)
    return sorted(found)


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
