"""3분할 경계 — AGENTS.md §9 표를 읽는다.

경계 날짜의 단일 출처는 AGENTS.md §9 표다 (코드 상수 금지). 표를 고치면 여기 결과도 바뀐다.

    import sys; sys.path.insert(0, "platform/data")
    from splits import split
    a, b = split("Train")          # (Timestamp('2024-03-01'), Timestamp('2026-10-04'))  — 양 끝 포함(날짜)

끝이 열린 구간("2026-10-05 ~ (페이퍼 트레이딩)")은 b = None.
"""
import os
import re

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
AGENTS = os.path.join(ROOT, "AGENTS.md")
_ROW = re.compile(r"^\|\s*([^|]+?)\s*\|\s*(\d{4}-\d{2}-\d{2})\s*~\s*(\d{4}-\d{2}-\d{2})?[^|]*\|")


def splits():
    """{구간 이름: (시작, 끝 또는 None)} — §9 첫 표."""
    text = open(AGENTS, encoding="utf-8").read()
    m = re.search(r"^### 9\..*?$(.*?)^### 10\.", text, re.S | re.M)
    if not m:
        raise RuntimeError("AGENTS.md 에서 §9 를 찾지 못했다")
    out = {}
    for line in m.group(1).splitlines():
        r = _ROW.match(line)
        if r and r.group(1) not in out:
            out[r.group(1)] = (pd.Timestamp(r.group(2)), pd.Timestamp(r.group(3)) if r.group(3) else None)
    for need in ("Train", "Validation", "Test"):
        if need not in out:
            raise RuntimeError(f"AGENTS.md §9 표에 {need} 행이 없다: {list(out)}")
    return out


def split(name):
    return splits()[name]


if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8")
    for k, (a, b) in splits().items():
        print(f"{k:10s} {a:%Y-%m-%d} ~ {b:%Y-%m-%d}" if b is not None else f"{k:10s} {a:%Y-%m-%d} ~")
