# 커버리지 원장 요약

생성: 2026-09-10 08:50 UTC  ·  스캔 1,613개 파일  ·  보유 2.14 GB

> 원본은 읽기 전용으로만 접근한다. 이 도구는 어떤 파일도 수정·삭제하지 않는다.

## 1. 천장(as_of) — 상수가 아니라 계산값

상수로 박으면 파편화가 재발한다. 매 실행마다 다시 계산된다.

| 종류 | 일별 파일 | as_of | 아카이브 하한 |
|---|---|---|---|
| klines | 있음 | 2026-09-09 | 2020-01-01 |
| metrics | 있음 | 2026-09-09 | 2021-01-01 |
| funding | **없음(월별 전용)** | 2026-08-31 | 2020-01-01 |
| daily_qv | 있음 | 2026-09-09 | 2020-01-01 |

목표 구간 시작: **2021-01-01** — metrics 아카이브 하한이자 3분할 Train 시작일

## 2. 채워야 할 구멍 — 합계 약 0.24 GB

| 종류 | 해상도 | 종목 | 결손 모양 | 예상 수집량 |
|---|---|---|---|---|
| klines | 1d | 143종 | TAIL:최근 9일 | <1 MB |
| klines | 15m | 53종 | HEAD:2021 소급 | 84 MB |
| funding | — | 38종 | HEAD:2021 소급 | 1 MB |
| klines | 1d | 18종 | HEAD:2021 소급 | <1 MB |
| klines | 15m | 12종 | TAIL:최근 9일 | <1 MB |
| metrics | 5m | 12종 | HEAD:2021 소급 | 67 MB |
| klines | 5m | 11종 | HEAD:2021 소급 | 58 MB |
| klines | 15m | 8종 | MID:<1개월 | <1 MB |
| klines | 15m | 3종 | MID:<1개월 + TAIL:최근 9일 | <1 MB |
| funding | — | 2종 | TAIL:최근 608일 | <1 MB |
| funding | — | 2종 | MID:>6개월 | <1 MB |
| klines | 1d | 2종 | TAIL:최근 834일 | <1 MB |
| funding | — | 1종 | MID:<1개월 | <1 MB |
| klines | 1d | 1종 | TAIL:최근 71일 | <1 MB |
| klines | 1m | 1종 | HEAD:2021 소급 | 28 MB |
| klines | 1d | 1종 | HEAD:2021 소급 + TAIL:최근 9일 | <1 MB |

## 3. 취득 가능하지만 보유하지 않은 것 — 가격표

이 표가 없으면 에이전트는 취득 가능한 데이터를 말없이 포기한다.

| 종류 | 상태 | 추정 용량 | 비고 |
|---|---|---|---|
| aggTrades | FETCHABLE | ≈47GB | 체결 틱. 실측 847MB/월(zip). 전략1 슬리피지·체결 모델 실증용 |
| trades | FETCHABLE | ≈78GB | 실측 1,405MB/월(zip). aggTrades 로 대체 가능한 경우가 많음 |
| bookTicker | OVER_BUDGET | ≈370GB | 최우선호가. 실측 6,713MB/월(zip). 여유 디스크 초과 — 구간 한정 필수 |
| bookDepth | IMPOSSIBLE | — | USDⓈ-M 아카이브에 없음 (404 확인) |
| liquidation | IMPOSSIBLE | — | 아카이브 미제공. 라이브 웹소켓 수집 외 방법 없음 |
| metrics | FETCHABLE | ≈5.6GB | OI·롱숏비율. 현재 13종만 보유. 아카이브 하한 2021-01-01 |

## 4. 수집 대상 아님 — 기준 해상도에서 리샘플

| 종류 | 해상도 | 종목 | 보유 |
|---|---|---|---|
| klines | 1h | 2종 | 4 MB |
| klines | 1d | 231종 | 15 MB |
| klines | 1h | 27종 | 101 MB |
| klines | 15m | 13종 | 107 MB |
| klines | 30m | 1종 | 10 MB |
| klines | 5m | 1종 | 71 MB |

## 5. 파일 역할 분포

| 역할 | 파일 수 | 용량 |
|---|---|---|
| RAW | 1,481 | 1,964 MB |
| DERIVED | 53 | 161 MB |
| REPORT | 51 | 8 MB |
| LIVE | 21 | 1 MB |
| PIT | 7 | 0 MB |

RAW=원천 · PIT=재현 불가 시점 스냅샷 · DERIVED=재생성 가능 · LIVE=페이퍼 트레이딩 기록 · REPORT=실험 산출물
