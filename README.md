# crypto-asset-auto-trader

분산 진행되던 바이낸스 선물 자동매매 개발을 하나로 모으는 통합 저장소.

| 원본 | 성격 |
|---|---|
| `E:\Devs\cabt_drl` | RADE / FLARE / M-RADE 계열. 2021년 데이터의 유일 보유처 |
| `E:\Devs\extreme_trading_experiments` | 고레버리지 스캘핑 실험실. 2022~2026 고해상도·광종목 |

두 저장소는 **읽기 전용**으로 취급한다.

## 현재 진행 상태

| 단계 | 상태 |
|---|---|
| 1. 커버리지 원장 · 데이터 규약 | **완료** |
| 2. 멱등 수집기 (`fetch(symbol, interval, kind, start, end)`) | 미착수 |
| 3. 2021년 구간 소급 (약 0.24GB) | 미착수 |
| 4. `datalake/` 로 이관 · parquet 월별 파티션 통일 | 미착수 |
| 5. 파생 캐시 정리 (약 99MB 회수) | 미착수 |

**데이터는 아직 옮기지 않았다.** 실물은 전부 원본 두 저장소의 원래 경로에 있고,
이 저장소에는 그 위치를 가리키는 원장과 규약만 있다.
`datalake/` 는 [AGENTS.md §6](AGENTS.md) 의 명세일 뿐 아직 존재하지 않는다.

## 먼저 읽을 것

* **[AGENTS.md](AGENTS.md)** — 데이터 규약. 출처·`as_of`·해상도 계층·수집기 규칙·3분할 규약
* **[manifests/coverage_summary.md](manifests/coverage_summary.md)** — 커버리지 원장 요약.
  무엇을 갖고 있고, 어디가 비었고, 무엇을 얼마에 받을 수 있는지

데이터가 없다는 이유로 방법론을 포기하기 전에 원장을 확인한다. `IMPOSSIBLE` 만이 진짜 불가능이다.

## 원장 갱신

```bash
python tools/coverage_ledger.py --probe
```

원본 저장소를 스캔해 `manifests/` 아래 4개 산출물을 다시 만든다. 읽기 전용 동작이며
어떤 파일도 수정·삭제하지 않는다. `--probe` 는 종목별 상장 시점을 아카이브에 직접 조회해
미상장 구간이 결손으로 잘못 집계되는 것을 막는다.
