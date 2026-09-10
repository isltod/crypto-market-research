# AI 에이전트 데이터 규약 — crypto_asset_auto_trader

이 저장소는 분산 진행되던 바이낸스 선물 자동매매 개발(`cabt_drl`, `extreme_trading_experiments`)을
하나로 모으는 통합 저장소다. 이 문서는 **데이터에 관한 구속력 있는 규약**이며, 데이터를 읽거나
수집하는 모든 작업에 앞서 적용된다.

**원본 두 저장소는 읽기 전용으로 취급한다.** 어떤 파일도 수정·삭제하지 않는다.

---

## 1. 작업 시작 전 반드시 읽을 것

데이터가 필요한 작업은 `manifests/coverage_summary.md` 를 먼저 읽고 시작한다.

**데이터가 없다는 이유로 방법론을 포기하기 전에 원장을 확인한다.**

| 원장 표기 | 의미 | 행동 |
|---|---|---|
| `COMPLETE` | 목표 구간 전부 보유 | 그대로 사용 |
| `PARTIAL` / `EMPTY` | 구멍 있음 | 원장의 예상 수집량을 근거로 수집을 제안 |
| `FETCHABLE` | 아직 안 받았을 뿐, 받으면 됨 | 비용(GB)을 사용자에게 제시하고 판단을 구한다 |
| `OVER_BUDGET` | 취득 가능하나 디스크 초과 | 구간을 한정한 부분 수집을 제안 |
| `IMPOSSIBLE` | 진짜로 불가능 | 이때만 포기하고, 그 사실을 명시한다 |

**말없이 포기하지 않는다.** 이 규칙이 있는 이유는 실제 사고 때문이다 —
`build_universe.py` 의 `STUDY_START = "2022-01"` 한 줄 때문에 유니버스 데이터가 2022년부터만
존재했고, 이를 본 에이전트가 "2021년 횡단면 분석은 물리적으로 불가능"이라고 잘못 단정했다.
실제로는 아카이브에 상장폐지 종목(LUNAUSDT 등)까지 전부 있었다.

---

## 2. 과거 데이터 출처 — 아카이브 단일

과거 데이터의 유일한 출처는 **`data.binance.vision`** (Binance 공개 아카이브)다.

**`fapi.binance.com` REST 를 과거 데이터 수집에 사용하지 않는다.**
라이브/페이퍼 트레이딩의 최근 봉 조회만 예외다.

근거:

* **일관성** — REST 수집본과 아카이브를 대조한 결과 BTC 1시간봉 26,304개 중 3개가 불일치했다
  (2023-11-10 15:00, 2024-10-28 20:00·21:00). 두 출처를 섞으면 어느 쪽이 맞는지 판정할 수 없다.
* **생존 편향** — REST `exchangeInfo` 는 현재 상장 심볼만 반환한다. 아카이브는 폐지 종목을 영구 보존한다.
* **소급 범위** — REST 페이지네이션으로는 실무상 닿기 어려운 과거까지 아카이브에는 파일로 존재한다.

### 월별 + 일별 2단 수집

| 대상 | 사용 파일 |
|---|---|
| 완료된 달 | `monthly/...` |
| 진행 중인 달 | `daily/...` |

두 파일의 내용이 동일함은 검증되었다 — 2026-08 월별 파일에서 8/31 구간을 떼어 같은 날짜의
일별 파일과 대조한 결과 9개 컬럼 1,440행 **전부 일치**. 그러므로 일별 파일로 최신을 유지하는 데
정합성 문제가 없고, REST 로 꼬리를 채울 이유가 없다.

주의: 파일마다 CSV 헤더 유무가 다르다. `fetch_flow_data.py` 의 `_read_zip_csv` 가
첫 행을 검사해 자동 판별하므로 이를 공용 수집기의 기준으로 삼는다.

---

## 3. `as_of` 는 상수가 아니라 계산값이다

```
as_of(klines)      = 어제 (UTC)                   # 일별 파일 있음
as_of(metrics)     = 어제 (UTC)                   # 일별 파일 있음
as_of(fundingRate) = 마지막 완료 월의 말일         # 일별 파일 없음 (404 확인)

study_as_of = min(as_of(k) for k in 실험이_사용하는_종류)
```

**수집 종료일을 코드에 상수로 박는 것을 금지한다.** 이것이 지난 5년간 데이터가 파편화된
직접적 원인이다. 현존하는 모든 데이터 경계선이 상수에서 나왔다:

| 상수 | 위치 | 만들어낸 경계 |
|---|---|---|
| `datetime(2022,1,1)` | `flare/data/fetch_2021_5m.py:35` | BTC 5분봉이 2021년 1년치만 |
| `datetime(2025,1,1)` | `flare/data/fetch_multicoin_data.py:28` | 알트 1시간봉이 2024년에서 끊김 |
| `E=datetime(2025,1,1)` | `scratch/fetch_universe_data.py:12` | 유니버스 29종이 2024년에서 끊김 |
| `STUDY_START="2022-01"` | `build_universe.py:70` | 231종 15분봉이 2022년부터 |
| `END="2026-09-05"` | `fetch_metrics_multi.py:22` | metrics 13종이 2026-09-05 에서 멈춤 |

종류별 천장이 다른 것은 데이터의 성질이며 흠이 아니다. 억지로 맞추려고 데이터를 **자르지 않는다.**
파일은 그대로 두고 **로더가 `study_as_of` 로 클리핑**한다 (`core/data_guardrail.py` 와 동일한 방식).

---

## 4. 아카이브 하한 (2026-09-10 실측)

| 데이터 | 최초 제공 | 확인 방법 |
|---|---|---|
| klines (전 해상도) | **2020-01** | 2019-12 이전 404 |
| fundingRate | **2020-01** | 2019-12 이전 404 |
| metrics — BTCUSDT | **2021-01-01** | 2020 전체 404 |
| metrics — 그 외 종목 | **2021-12-01** | 2021-11-30 이전 404 (ADAUSDT 등 11종 실측) |

⚠️ **아카이브 하한은 종류별로도, 종목별로도 다르다.** metrics 를 예로 들면 BTCUSDT 만
2021-01 부터이고 나머지는 2021-12 부터다. 하한을 전역 상수로 다루면 원장이
채울 수 없는 구간을 결손으로 보고하고, 에이전트가 그것을 영원히 다시 긁는다.
확인된 부재 구간은 §8 의 절차로 기록한다.

**목표 구간 시작 = 2021-01-01.** BTCUSDT 기준으로 모든 데이터 종류가 함께 존재하는
최초 시점이며, 동시에 §9 3분할의 Train 시작일이다.

2020년(klines·funding만 가능)은 취득 가능하나 수집을 보류한다. 필요해지면 원장의
`want_start` 를 고치면 되므로 지금 결정할 이유가 없다.

---

## 5. 해상도 계층 — 시간축만 정렬하고 이 축은 건드리지 않는다

| 대상 | 기준 해상도 | 근거 |
|---|---|---|
| BTCUSDT | **1m** | 유일하게 진행 중인 전략 라인. 모든 BTC 캔들의 루트 |
| 메이저 12종 (cross-asset) | **5m** | ETH·SOL·XRP·DOGE·ADA·BNB·DOT·LINK·LTC·NEAR·AVAX·SHIB |
| 유니버스 231종 | **15m** | 상장폐지 포함. 횡단면 롱숏의 표본 |
| 전 종목 835종 | **1d** | 생존편향 없는 레지스트리 근거 |

기준보다 성긴 해상도는 **수집 대상이 아니다** — 기준 해상도에서 리샘플한다.
원장에 `SUPERSEDED` 로 표기된다. 기준보다 고해상도인 보유분은 `BONUS` 로, 보존하되 채울 의무는 없다.

계층을 없애고 전 종목을 1분봉으로 통일하자는 제안은 **기각되었다.** 근거:

* 231종 1분봉 = 디스크 17GB, 다운로드 27GB — 비용 자체는 감당 가능하다.
* 그러나 아카이브에는 그 위가 있다. **BTCUSDT 한 종목의 `bookTicker` 가 월 6.7GB(zip)** 로,
  4.6년치가 약 370GB다. `aggTrades` 는 BTC만 47GB, `trades` 는 78GB.
* 즉 "다 받아두면 부족할 일이 없다"는 상태에 **도달할 수 없다.** 1분봉은 최대치가 아니라
  임의의 선이고, 그 위로 3자릿수 GB가 남는다. 정지 규칙이 없는 전략이다.
* 데이터 부족으로 인한 방법론 포기는 **저장 문제가 아니라 정보 문제**이며, §1 의 원장으로 해결한다.

---

## 6. 저장 레이아웃 — 시간축으로 append 가능해야 한다

> **현재 상태: 구축 완료.** 원본 두 저장소의 데이터가 이관되어 있다 (2,984개 파일, 2.02GB).
> **`datalake/` 가 이제 기준(source of truth)이다.** 원본 저장소의 경로를 직접 읽지 않는다.
> 원본은 당분간 중복 보존되지만, 코드·문서 이관이 끝나면 정리 대상이다.
> `datalake/` 는 `.gitignore` 대상이며, 내용은 `manifests/` 의 원장과 출처 대장으로만 추적된다.

```
datalake/
├── raw/binance_um/                    # 원천. 불변, 추가만.
│   ├── klines/symbol=BTCUSDT/interval=1m/2021-03.parquet
│   ├── funding/symbol=BTCUSDT/2021-03.parquet
│   └── metrics/symbol=BTCUSDT/2021-03.parquet
├── snapshots/{YYYY-MM-DD}/            # PIT. 날짜 폴더로 동결.
└── live/{preset}/                     # 라이브 기록. append-only.
derived/                               # 재생성 가능. .gitignore 대상.
manifests/                             # 커버리지 원장.
```

**심볼당 단일 파일을 만들지 않는다.** 2021년을 소급하려면 파일 전체를 재작성해야 하고,
그 비용 때문에 아무도 채우지 않게 된다. 파티션을 쪼개면 구멍 채우기가 **파일 추가**로 끝난다.
포맷은 parquet 로 통일한다 (`.pkl` 은 pandas 버전에 묶여 장기 보관에 부적합하다).

### 파티션 단위

파일 하나가 대략 1~30MB 가 되도록 잡는다. 너무 잘면 스캔이 느려지고,
너무 크면 구멍을 채울 때 전체 재작성이 되어 애초의 목적을 잃는다.

| 대상 | 단위 | 파일당 크기 |
|---|---|---|
| klines 1m | **월별** (`2021-03.parquet`) | 약 2.4 MB |
| klines 5m / 15m / 30m / 1h, funding, metrics | **연별** (`2021.parquet`) | 0.7 ~ 6 MB |
| klines 1d, daily_qv | **단일** (`all.parquet`) | 약 40 KB |

### 스키마 정규화

같은 캔들 데이터인데 소스마다 컬럼 이름이 달랐다 —
`qav` / `quote_asset_volume` / `quote_volume`, `num_trades` / `number_of_trades` / `count`,
`datetime`(ISO) / `timestamp`(ms epoch) / `open_time`. 레이크에서는 하나로 통일한다.

```
klines   timestamp(tz-naive UTC, 봉 시작), open, high, low, close, volume,
         quote_volume, trades, taker_buy_volume, taker_buy_quote_volume
funding  timestamp, funding_rate, mark_price, interval_h
metrics  timestamp, sum_open_interest, sum_open_interest_value,
         count_toptrader_long_short_ratio, sum_toptrader_long_short_ratio,
         count_long_short_ratio, sum_taker_long_short_vol_ratio
```

소스에 없는 컬럼은 `NaN` 으로 채운다. 없는 것을 없다고 표시하는 편이,
값이 있는 척하는 것보다 낫다.

### 소스 충돌 해소

동일 `timestamp` 에 값이 다르면 **ARCHIVE 가 REST 를 이긴다** (§2).
충돌 건수는 `manifests/datalake_provenance.csv` 의 `value_conflicts` 에 기록되며,
0 이 아닌 행은 원인을 확인하기 전까지 그 구간의 분석 결과를 신뢰하지 않는다.

---

## 7. 수집기 규칙

**금지 — 존재 여부로 건너뛰기:**

```python
if output_file.exists():        # 파일이 한 번 생기면 영원히 자라지 않는다
    return
```

이 패턴이 파편화의 기계적 원인이다. 현재 모든 수집기가 예외 없이 이 형태다
(`fetch_2021_5m.py:26`, `fetch_multicoin_data.py:22,76`, `binance_fetcher.py:159`,
`fetch_5m_data.py:16`, `data_loader_4y.py:32`, `build_universe.py:231`).

**필수 — 구간 차집합:** `tools/fetch_archive.py` 가 이 규칙의 구현체다.

```bash
python tools/fetch_archive.py --symbol BTCUSDT --kind klines --interval 1m \
                              --start 2021-01-01 --end 2022-01-01
python tools/fetch_archive.py --symbol BTCUSDT --kind metrics --start 2021-01-01 --end 2022-01-01
python tools/fetch_archive.py ... --dry-run
```

레이크의 보유 구간을 읽고 `[start, end)` 와의 차집합만 받는다. 몇 번을 돌려도 결과가 같다.

* 한 달이 기대 봉 수의 **98% 이상**이면 보유로 본다. 거래소 점검으로 몇 봉 비는 것은
  정상이며, 그 때문에 매번 재수집하면 멱등성이 깨진다.
* 수집 단위와 파티션 단위는 다르다 — 월별 zip 을 받아 연별 파티션에 병합할 수 있다.
* 기존 파티션과 병합할 때 **기존 값이 우선**한다. 받은 것으로 덮어쓰지 않는다.
* 헤더 유무를 첫 행으로 자동 판별한다 (2021 klines 는 헤더 없음, 2021 metrics 는 있음).

---

## 8. 결손 판정 — 채울 수 없는 구간을 결손으로 세지 않는다

원장은 두 종류의 거짓 결손을 반드시 배제한다. 섞이면 원장 전체가 신뢰를 잃는다.

| 구분 | 판정 근거 |
|---|---|
| **미상장** | 아카이브에 해당 월 파일이 없으면 그 종목은 그때 존재하지 않았다 (`--probe` 로 조회) |
| **폐지·거래중단** | `symbol_registry.csv` 의 `last_trade_date` 를 권위로 사용 |

`is_live` 컬럼은 신뢰하지 않는다 — `ALPHAUSDT` 는 `is_live=True` 인데
`last_trade_date` 는 2025-09-23 이다. 항상 `last_trade_date` 로 판정한다.

### 세 번째: 아카이브 자체가 갖고 있지 않은 구간

수집을 끝내고도 남은 결손은 **수집기 결함이거나, 아카이브가 원래 없거나** 둘 중 하나다.
후자를 기록해두지 않으면 이후 모든 에이전트가 같은 구간을 영원히 다시 긁는다.

```bash
python tools/fetch_archive.py --verify-absent
```

결손 구간의 **모든 수집 단위가 404** 인 경우에만 `manifests/archive_absent.csv` 에
기록하고, 원장이 그 구간을 결손에서 제외한다. 한 단위라도 200 이면 기록하지 않고
"수집기로 재시도 대상" 으로 보고한다.

* 이 파일은 **반드시 병합**한다. 덮어쓰면 이전 확인 결과가 사라지고 검증을 반복하게 된다.
* 부분 보유 월을 월별 단위로 조회하면 200 이 나오지만 그것은 이미 가진 데이터다.
  월별 단위 판정에서는 보유 중인 달을 제외한다 (일별 단위는 그날 자체를 묻는 것이므로 유효).
* 현재 29건이 기록되어 있다 — 거래 중단일(15m 11종), 폐지 종목(1d 3종),
  비BTC metrics 의 2021년(11종), funding 결손(3종).

---

## 9. 데이터 분할 규약 (3분할)

| 구간 | 기간 | 권한 |
|---|---|---|
| **Train** | 2021-01-01 ~ 2023-06-30 | 아이디어 발굴, 파라미터 탐색 |
| **Validation** | 2023-07-01 ~ 2024-12-31 | 가설 비교 및 최종 1개 선택. 재튜닝 금지 |
| **Test (봉인)** | 2025-01-01 ~ | 사용자의 명시적 최종 승인 시 단 1회 |

### 2021년 사용 자격 — 전략 유형별 조건부

2021년은 **펀딩·레버리지 체제가 단절**되어 있다. 실측:

| 지표 | 2021 | 2022 | 2023 | 2024 |
|---|---|---|---|---|
| 펀딩 연율 | **30.6%** | 4.2% | 7.9% | 11.9% |
| 펀딩 10bp 초과 횟수 | **74회** | **0회** | **0회** | **0회** |
| 1시간 자기상관 | 0.007 | 0.005 | −0.044 | −0.013 |
| 분산비 VR(6) | 0.952 | 0.977 | 0.993 | 0.950 |

**펀딩 체제는 단절이지만 가격 형성 미시구조는 단절이 아니다.** 따라서:

| 전략 유형 | 2021년 | Train 실효 구간 |
|---|---|---|
| 펀딩·캐리·숏비용 의존 (`funding_sensitive=True`) | **차단** | 2022-01-01 ~ 2023-06-30 |
| 순수 가격/OHLCV | **허용** | 2021-01-01 ~ 2023-06-30 |

로더가 이를 강제한다:

```python
strict_loader.load(symbol, interval, split="train", funding_sensitive=True)
#   → train 시작을 2022-01-01 로 강제 절단하고 경고 로그를 남긴다
```

**4분할은 하지 않는다.** 분할은 기간이 아니라 역할(발굴/선택/봉인)로 나누는 것이며,
"오래된 데이터"는 역할이 아니다. 2021년은 Train 구간의 40.1% 이므로 일괄 제외하면
Train 이 2.5년에서 1.5년으로 줄어 느린 전략(4H 관제탑 등)의 표본이 붕괴한다.

### 필수 보고 형식

Train 성과는 항상 **`2021` / `2022~2023H1` 두 구간으로 쪼개서** 보고한다.
새 분할도 표본 손실도 없이 체제 의존성이 드러난다.

* 두 구간이 비슷 → 가격 구조 기반. Validation 진행
* 2021년에서만 우수 → 고펀딩/고변동에 얹혀 있음. **Validation 이전에 폐기**
* 2022+ 에서만 우수 → 성숙 시장 특화. 표본 1.5년이므로 과적합 경계

---

## 10. 파일 역할과 취급

| 역할 | 정의 | 취급 |
|---|---|---|
| `RAW` | 아카이브 원천 | 불변. 추가만 |
| `PIT` | 재현 불가 시점 스냅샷 | **보존 최우선.** 재계산은 가능하나 당시 필터 규칙이 값에 박혀 있어 과거 실험 결과의 근거가 된다 |
| `DERIVED` | 원천에서 재생성 가능 | 적극적으로 삭제. 남아 있으면 구간을 채운 뒤 무엇이 최신인지 알 수 없게 된다 |
| `LIVE` | 페이퍼 트레이딩 기록 | append-only. 실행 중인 프로세스가 기록 중 |
| `REPORT` | 실험 차트·리포트 | 데이터가 아닌 연구 기록물로 분류 |

`DERIVED` 를 지우기 전에 **커버리지가 유니크한 꼬리가 없는지 확인한다.**
예: `btc_5m_4years_cache.csv` 는 아카이브(2026-08-31)보다 긴 2026-09-05 까지 갖고 있었다.
원칙은 "중복 제거"가 아니라 **"커버리지 합집합 보존, 표현만 통일"**이다.

---

## 11. 원장 갱신

```bash
python tools/coverage_ledger.py --probe            # datalake/ 를 스캔 (기본)
python tools/coverage_ledger.py --probe --sources  # 원본 두 저장소를 스캔 (이관 전 상태 확인)
```

`--probe` 는 보유 시작이 2022-01 부근인 종목에 대해 아카이브에 2021-01 파일 존재 여부를
직접 조회한다(§8). 데이터를 수집하거나 삭제한 뒤에는 반드시 다시 돌린다.

| 산출물 | 용도 |
|---|---|
| `manifests/coverage_summary.md` | **에이전트가 읽는 대상.** 사람도 읽는다 |
| `manifests/coverage_rollup.csv` | 결손 모양별 집계 |
| `manifests/coverage_ledger.csv` | (종류×종목×해상도) 전체. 감사용 |
| `manifests/coverage_files.csv` | 파일 단위 감사 기록 |
| `manifests/datalake_provenance.csv` | 파티션별 출처 대장 — 어느 원본 파일에서 왔는지, 충돌은 몇 건이었는지 |

## 13. 원본 -> 레이크 이관

```bash
python tools/migrate_to_datalake.py --dry-run       # 계획만 출력
python tools/migrate_to_datalake.py                 # 실제 이관
python tools/migrate_to_datalake.py --kinds klines --symbols BTCUSDT
```

멱등하다. 같은 소스로 다시 돌리면 같은 파티션을 덮어쓴다. 원본은 읽기만 한다.

이관 시 §6 의 스키마 정규화와 소스 충돌 해소가 함께 수행되며, 결과는 출처 대장에 남는다.
계산으로 만들어진 파생물(`btc_5m_48w_timeline.pkl`, `cross_asset_timeline_4h/`,
`test_df_hmm_cache.pkl`, 실험 산출물, 차트)은 이관하지 않는다.
단 REST 로 **수집된** 캐시 CSV 는 아카이브가 못 덮는 꼬리를 갖고 있어 소스로 포함한다.

---

## 12. 대화 및 코딩 규칙

원본 저장소 `cabt_drl/AGENTS.md` 의 규칙을 승계한다. 요약:

* 모든 대화는 **한국어**. 근거(로그·코드·실측) 없는 추측 진단 금지. 과도한 칭찬 금지.
* IDE 렌더링 호환을 위해 **LaTeX 수식 문법 금지.** 유니코드 기호(`→ × ÷ ≥ ≤`)와 표를 쓴다.
* Python 은 `.venv` 내부 인터프리터로 실행하고, 스크립트 상단에 `sys.stdout.reconfigure(encoding='utf-8')` 를 선언한다.
* 백테스트 결과는 총수익률 단독 표기 금지. **MTM 기준 MDD** 와 **칼마 비율(CAGR ÷ MTM MDD)** 을 함께 제시하고,
  Train vs Validation 성과표와 WFE, 과적합 자가진단을 먼저 작성해 보고한다.
