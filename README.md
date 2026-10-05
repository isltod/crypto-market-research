# crypto-asset-auto-trader

분산 진행되던 바이낸스 선물 자동매매 개발을 하나로 모으는 통합 저장소.

| 원본 | 성격 |
|---|---|
| `E:\Devs\cabt_drl` | RADE / FLARE / M-RADE 계열. 2021년 데이터의 유일 보유처였음 |
| `E:\Devs\extreme_trading_experiments` | 고레버리지 스캘핑 실험실. strat01~03, 알파 탐색 |

두 저장소는 한 연구의 두 갈래이며(M-RADE 에서 합류), **읽기 전용**으로 취급한다.

## 먼저 읽을 것

| 문서 | 무엇 | 언제 |
|---|---|---|
| [`AGENTS.md`](AGENTS.md) | 지켜야 할 규칙 | 매 세션 |
| [`reference/architecture.md`](reference/architecture.md) | 왜 이 구조인가 | 구조를 바꾸려 할 때 |
| [`reference/data-policy.md`](reference/data-policy.md) | 데이터 규칙의 근거·실측 | 규칙이 의심될 때 |
| [`manifests/coverage_summary.md`](manifests/coverage_summary.md) | 무엇을 갖고 있고 어디가 비었나 | 데이터가 필요할 때 |

## 진행 상태

### 데이터 — 완료

| 단계 | 결과 |
|---|---|
| 커버리지 원장 · 데이터 규약 | 완료 |
| `datalake/` 이관 · 스키마 정규화 · parquet 파티션 | 완료 |
| 멱등 수집기 | 완료 |
| 2021년 소급 | 완료 — 취득 가능한 결손 0건. 부재 29건은 검증 기록 |

`datalake/` 3,173파일 2.5GB, 49,091,535행. `.gitignore` 대상이며 `manifests/` 로 추적된다.

### 구조 — 설계 완료, 이관 진행 중

| 순서 | 작업 | 상태 |
|---|---|---|
| 1 | `tools/` → `platform/data/`, `research/REGISTRY.md` 뼈대 | **완료** (2026-10-05) |
| 2 | `viewer/` 데이터 뷰어 | **완료** |
| 3 | `research/rade/` 이관 + `artifacts/` 규약 | 미착수 |
| 4 | `viewer/` 오버레이 레이어 | **완료** — ceiling run 으로 검증 (architecture §7-5) |
| 5 | `research/strat03_regime/`, `research/m_rade/`, `platform/regime/` 공용화 | 미착수 |
| 6 | `strat01`, `strat02` | 미착수 |
| 7 | `flare`, `alpha_exploration` 폐기 기록 | 미착수 |

설계 전문과 미결 항목: [`reference/architecture.md`](reference/architecture.md)

## 실행

```bash
# Python 도구 (원장·수집기). 루트 .venv 사용
.venv/Scripts/python -X utf8 platform/data/coverage_ledger.py --probe

# 뷰어. http://localhost:3000
cd viewer && npm install && npm start
#   또는 더블 클릭 — viewer/start_viewer_ps.bat (PowerShell 판, 권장) · viewer/start_viewer.bat (cmd 판)
#   둘 다 Node 확인 → npm ci → 빈 포트 찾기 → 브라우저 열기까지 한다

# 실험 run 과 뷰어 리샘플의 정렬 검증 (진입·청산 봉 종가 == trades.csv)
cd viewer && node tools/check_run.js ceiling btcusdt_5m_l100

# 노드 집합·국면 검출기 run 재생성 (research/extreme_breakout → artifacts/, architecture §7-6)
.venv/Scripts/python -X utf8 research/extreme_breakout/exp/export_viewer.py
```

### 원장 갱신

`datalake/` 를 스캔해 `manifests/` 산출물을 다시 만든다. 읽기 전용 동작이다.
데이터를 수집하거나 삭제한 뒤에는 반드시 다시 돌린다.
