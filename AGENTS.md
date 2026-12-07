# AI 에이전트 규약 — crypto_asset_auto_trader

분산 진행되던 바이낸스 선물 자동매매 개발(`cabt_drl`, `extreme_trading_experiments`)을 하나로
모으는 통합 저장소다. 이 문서는 **지켜야 할 규칙**만 담는다. 근거는 `reference/` 에 있다 —
규칙이 의심될 때 그쪽을 읽는다.

**원본 두 저장소는 읽기 전용이다.** 수정·삭제하지 않는다.

---

## 구조

```
platform/   여러 전략이 쓰는 도구        research/   전략별 가설·실험
deploy/     실제로 돌고 있는 것          viewer/     실험 산출물 검사기
reference/  방법론·근거·외부 지식        artifacts/  datalake/  manifests/  scratch/
```

* 전략 폴더는 `research/{s}/` 에 `CHARTER.md` / `RESULTS.md` / `VERDICT.md` 세 파일. 예외 없음.
* `RESULTS.md` 는 스크립트가 갱신한다. 사람이 편집하지 않는다.
* 전략 상태는 `research/REGISTRY.md` 한 곳. README 배너·독스트링 배너로 표시하지 않는다.
* 날짜 붙은 문서는 `research/{s}/decisions/` 에만. 한 번 쓰면 수정하지 않는다.
  기준: *하루 늦게 썼다면 내용이 달라지는가?* — 예일 때만 여기.
* `research/` → `platform/` 은 **두 전략 이상이 쓸 때** (공용화).
  `research/` → `deploy/` 는 **VERDICT 통과 + 파라미터 동결** (투입). 둘은 독립이다.
* `deploy/` 는 `research/` 를 수정하지 않는다. 파라미터는 `params.frozen.yaml` 스냅샷.
* 임시 메모는 `scratch/`. 작업이 끝나면 결론을 옮기고 버린다.

→ 설계와 근거: [`reference/architecture.md`](reference/architecture.md)

---

## 데이터

### 1. 원장을 먼저 읽는다

데이터가 필요한 작업은 `manifests/coverage_summary.md` 부터 읽는다.
**데이터가 없다는 이유로 방법론을 포기하기 전에 원장을 확인한다.**

| 표기 | 행동 |
|---|---|
| `COMPLETE` | 그대로 사용 |
| `PARTIAL` / `EMPTY` | 원장의 예상 수집량을 근거로 수집을 제안 |
| `FETCHABLE` | 비용을 제시하고 판단을 구한다 |
| `OVER_BUDGET` | 구간을 한정한 부분 수집을 제안 |
| `IMPOSSIBLE` | 이때만 포기하고, 그 사실을 명시한다 |

말없이 포기하지 않는다. → [근거 §1](reference/data-policy.md#1-원장을-먼저-읽는-이유)

### 2. 출처는 아카이브 단일

과거 데이터는 `data.binance.vision` 에서만 받는다. `fapi.binance.com` REST 는 라이브의 최근 봉 조회 외에 쓰지 않는다.
완료된 달은 `monthly/`, 진행 중인 달은 `daily/`. 두 파일은 내용이 동일함이 검증됐다.
→ [근거 §2](reference/data-policy.md#2-아카이브-단일-소스)

### 3. `as_of` 는 계산값

수집 종료일을 상수로 박지 않는다. klines·metrics 는 어제(UTC), funding 은 마지막 완료 월 말일.
여러 종류를 쓰는 실험은 `min()`. 파일은 자르지 않고 로더가 클리핑한다.
→ [근거 §3](reference/data-policy.md#3-as_of-를-상수로-박지-않는-이유)

### 4. 아카이브 하한

klines·funding 2020-01, metrics 는 BTCUSDT 2021-01-01 / 그 외 2021-12-01, bookDepth(호가 깊이) 2023-01-01 (일별 파일만 — 월별 경로는 없다).
**하한은 종류별·종목별로 다르다.** 전역 상수로 다루지 않는다.
원장의 목표 구간 시작은 2021-01-01. 2020년 무기한은 BTCUSDT 1m·5m 만 보유하고 그 외는 취득 가능하나 보류
(§9 Test 에 필요해지는 실험이 수집을 제안한다).
→ [근거 §4](reference/data-policy.md#4-아카이브-하한-실측-2026-09-10)

### 5. 해상도 계층

BTCUSDT 1m / 메이저 12종 5m / 유니버스 231종 15m / 전 종목 1d.
호가 깊이 bookDepth(약 30초 스냅샷)는 BTCUSDT 만 — 1분봉 테이커 거래량(공격하는 쪽)과 짝을 이루는 메이커 쪽 자료다.
성긴 해상도는 수집 대상이 아니다(리샘플). 계층을 없애고 1분봉으로 통일하는 안은 기각됐다.
→ [근거 §5](reference/data-policy.md#5-해상도-계층을-유지하는-이유)

### 6. 저장 레이아웃

`datalake/raw/binance_{market}/{kind}/symbol=X[/interval=Y]/{partition}.parquet`
`market` 는 `um`(USDT-M 무기한, 기본) 또는 `spot`(현물, klines 만). 시장이 다른 데이터를 같은 루트에 섞지 않는다.
현물은 무기한 아카이브(2019-12-31 시작) 이전 구간을 잇고, 같은 시각의 현물·무기한 가격 차(베이시스)를 재기 위한 것이다. 현재 BTCUSDT 1m 2017-08-17 ~ (2021 부터는 베이시스용), 5m 2017-08-17 ~ 2020-12 만 보유한다 (무기한도 2020 부터의 1m·5m 을 보유). `fetch_archive.py --market spot`. 2021 이후 현물은 `load_klines(..., market="spot")` 로 읽는다 (`auto` 는 2020 이전만 현물).
1m · bookDepth 는 월별, 1d 는 단일, 그 외 연별. 심볼당 단일 파일을 만들지 않는다.
스키마는 정규화한다 (`timestamp, open, high, low, close, volume, quote_volume, trades, taker_buy_volume, taker_buy_quote_volume`). 없는 컬럼은 NaN.
bookDepth 는 스냅샷 하나 = 한 행으로 펼친다 (`timestamp, {bid|ask}_{qty|usd}_{20|100|200|300|400|500}bp`, ±0.2% 열은 원본에 생기기 전 NaN) — `loader.py::load_book_depth`. klines 와 붙일 때는 `grid="1m"` (봉 마감 전 마지막 스냅샷, `max_age` 5분 넘으면 NaN) 로 읽고 연구 코드에서 따로 맞추지 않는다. **원본에 값이 며칠씩 멈춘 구간이 있다** (2025-04-16 ~ 05-19 등, 스냅샷 3.35%) — 로더는 아직 거르지 않으므로 [§6](reference/data-policy.md#6-저장-레이아웃) 의 기준으로 거른다.
동일 timestamp 충돌은 ARCHIVE > REST. 충돌 건수는 출처 대장에 기록되며 0 이 아닌 구간은 신뢰하지 않는다.
`datalake/` 가 기준이다. 원본 저장소 경로를 직접 읽지 않는다.
klines 는 `platform/data/loader.py::load_klines` 로 읽는다 — 현물·무기한 접합(`market` 열), 어긋난 시각 정렬(현물 일부 구간), 빠진 봉 채움(`is_filled` 열)을 한 곳에서 한다. 연구 코드에서 따로 채우지 않는다.
→ [근거 §6](reference/data-policy.md#6-저장-레이아웃)

### 7. 수집기

`if file.exists(): return` 금지. `platform/data/fetch_archive.py` 가 구간 차집합으로 빠진 것만 받는다.
```bash
python platform/data/fetch_archive.py --symbol BTCUSDT --kind klines --interval 1m --start 2021-01-01 --end 2022-01-01
python platform/data/fetch_archive.py --symbol BTCUSDT --kind bookDepth --start 2023-01-01 --end 2026-10-26
python platform/data/fetch_archive.py --from-ledger        # 원장의 결손 전부
python platform/data/fetch_archive.py --verify-absent      # 남은 결손이 아카이브에 없는지 확인
```
→ [근거 §7](reference/data-policy.md#7-수집기)

### 8. 거짓 결손을 세지 않는다

미상장(`--probe`), 폐지(`symbol_registry.csv` 의 `last_trade_date`, `is_live` 는 신뢰 안 함),
아카이브 미보유(`--verify-absent` → `manifests/archive_absent.csv`, **반드시 병합**).
→ [근거 §8](reference/data-policy.md#8-거짓-결손-세-종류)

### 9. 3분할 (역순, 2026-10-05 채택)

최근 구간으로 발굴하고, 과거 구간으로 구조가 오래 이어졌는지 확인한다.

| 구간 | 기간 | 권한 |
|---|---|---|
| Train | 2024-03-01 ~ 2026-10-04 | 발굴, 파라미터 탐색 |
| Validation | 2021-09-01 ~ 2024-02-29 | 최종 1개 선택. 재튜닝 금지 |
| Test | 2017-08-17 ~ 2021-08-31 | 구조 지속성 확인. 실패 시 해석을 실험 전에 기록 |
| 미래 확인 | 2026-10-05 ~ (페이퍼 트레이딩) | 유일한 맹목 판정. 판정 기준을 시작 전에 숫자로 기록 |

* **경계는 채택 시점에 고정된 날짜다.** §3 의 `as_of`(수집 천장)와 별개이며, 코드 상수가 아니라 이 표가 단일 출처다.
  미래 확인 구간이 쌓여 다시 정할 때는 이 표를 고치고 근거 문서에 이력을 남긴다.
* **Validation · Test 는 이미 본 자료다** (구간별 접촉 상태: 근거 §9). 통과하면 "오래 이어진 구조" 의 근거,
  실패하면 "잡음 적합" 과 "최근에만 생긴 엣지" 를 구분할 수 없다 — 실패 시 해석을 실험 전에 `decisions/` 에 기록한다.
* **미래 확인**의 판정 기준(기대 손익 범위 · 허용 MTM MDD · 최소 거래 수 · 중단 조건)은 시작 전에 숫자로 기록한다.
  미래 확인은 데이터 분할이 아니라 운용 단계다. 4분할(데이터 구간 추가)은 하지 않는다.
* Train 성과는 항상 **반기별**(2024-03~06 · 2024H2 · 2025H1 · 2025H2 · 2026H1 · 2026-07~10-04)로 쪼개 보고한다.
* Test 성과는 **현물 구간(2017-08-17 ~ 2019-12-31)** 과 **무기한 구간(2020-01-01 ~ 2021-08-31)** 으로 쪼개 보고한다.
  호가 구조에 민감한 지표(1분 봉 배열 · 공격적 매수 비율 등)는 현물 구간을 참고용으로만 쓴다.

데이터 한계로 쓸 수 없는 구간 (`IMPOSSIBLE`, 보충 불가):

| 전략 유형 | Validation | Test |
|---|---|---|
| 순수 가격 | 전 구간 | 전 구간 |
| 펀딩·캐리·숏비용 의존 (`funding_sensitive=True`) | 2022-01-01 부터 (2021 고펀딩 체제 차단) | 2020-01-01 ~ 2021-08-31 만, "고펀딩 체제" 로 따로 해석. 현물 구간은 펀딩 없음 |
| metrics(OI·롱숏비) 의존 | BTCUSDT 전 구간 / 그 외 2021-12-01 부터 | BTCUSDT 2021-01-01 ~ 2021-08-31 만 / 그 외 불가 |

→ [근거 §9](reference/data-policy.md#9-3분할-역순)

### 10. 파일 역할

`RAW` 불변·추가만 / `PIT` 보존 최우선 / `DERIVED` 삭제 대상(유니크한 꼬리 확인 후) / `LIVE` append-only.
`LIVE` 는 `datalake/live/` 에 두고 `raw/` 와 섞지 않는다. 아카이브가 나오면 대조한다 (절차: 근거 §10).
→ [근거 §10](reference/data-policy.md#10-파일-역할)

### 11. 원장·이관 도구

```bash
python platform/data/coverage_ledger.py --probe           # datalake/ 스캔 (기본)
python platform/data/coverage_ledger.py --probe --sources # 원본 저장소 스캔
python platform/data/migrate_to_datalake.py --dry-run
```
데이터를 수집·삭제한 뒤에는 원장을 다시 만든다.

| 산출물 | 용도 |
|---|---|
| `manifests/coverage_summary.md` | 에이전트가 읽는 대상 |
| `manifests/coverage_ledger.csv` | 전체. 감사용 |
| `manifests/datalake_provenance.csv` | 파티션별 출처·충돌 건수 |
| `manifests/archive_absent.csv` | 취득 불가 확인 구간 |

`platform/data/` 에는 위 도구와 함께 로더(`loader.py`), 현물·무기한 감사(`audit_spot_um.py`),
§9 표를 읽는 분할 경계(`splits.py` — 코드에 경계 날짜를 박지 않고 이것을 쓴다)가 있다.
'platform' 은 파이썬 표준 모듈 이름과 겹치므로 패키지로 import 하지 않는다 — 스크립트로 실행하거나 `sys.path` 에 `platform/data` 를 넣는다.
`daily_qv` 는 1d klines 의 `quote_volume` 으로 대체됐다 (원장 `SUPERSEDED`). 새로 쓰지 않는다.

---

## 대화·코딩

* 모든 대화는 **한국어**. 근거(로그·코드·실측) 없는 추측 진단 금지. 과도한 칭찬 금지.
* **LaTeX 수식 금지.** 유니코드 기호(`→ × ÷ ≥ ≤`)와 표.
* Python 은 `.venv` 인터프리터로. 스크립트 상단에 `sys.stdout.reconfigure(encoding='utf-8')`.
* 백테스트 결과는 총수익률 단독 표기 금지. **MTM MDD** 와 **칼마(CAGR ÷ MTM MDD)** 를 함께.
  Train vs Validation 성과표, WFE, 과적합 자가진단을 먼저 작성한다.
