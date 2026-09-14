# 프로젝트 구조 설계

> **최종 갱신**: 2026-09-12
> **변경**: §7-4 뷰어 데이터 연결을 DuckDB-node 로 결정. §8 이관 순서 변경(뷰어를 2번으로). 미결 항목 갱신.
> **상태**: 설계 확정, 이관 2/7 단계 + 2.5(ceiling 설계) (§8 참조)

이 문서는 **왜** 이 구조인가를 설명한다. **무엇**을 지켜야 하는가는 [`AGENTS.md`](../AGENTS.md)에 있다.
규칙이 의심될 때 이 문서를 읽는다. 매 세션 읽는 문서가 아니다.

---

## 1. 문제 진단

### 1-1. 두 저장소는 한 연구의 두 갈래다

| 저장소 | 시작 | 성격 |
|---|---|---|
| `cabt_drl` | 2026-08-13 | 원래 목적은 심층강화학습(DRL). 코드 0줄. 08-20 RADE(HMM 국면 + 듀얼 엔진) 등장 후 그것이 본류 |
| `extreme_trading_experiments` | 2026-08-31 | 고레버리지 스캘핑 실험실. strat01~03, 알파 탐색 |

09-09 M-RADE에서 합류했다 — `cabt_drl`의 RADE 뼈대에 `ete`의 4H 관제탑(strat03)을 이식. 구조 설계는 "두 프로젝트 정리"가 아니라 **"하나의 연구를 담는 그릇"** 이어야 한다.

### 1-2. 실제 산출물의 대부분은 폐기 기록이다

| 상태 | 대상 |
|---|---|
| 생존 | RADE `STANDARD_GOLDEN`, strat03 v1.3 |
| 진행 | M-RADE, strat02 |
| 동결 | strat01(표본 35일), strat02 횡보 MR |
| **폐기** | FLARE, ENSEMBLE_82, MONSTER_MINI, strat03 v1.2(선행참조), 알파 후보 7개, DRL |

폐기가 압도적이다. 이것은 실패가 아니라 검증 규율이 작동한 증거다. 그런데 기존 구조는 "살아있는 전략"을 담도록 설계됐고, 죽은 것은 README 배너와 독스트링 경고로 표시됐다. **구조가 실제 산출물의 성격과 맞지 않았다.**

### 1-3. 작업의 반복 단위는 하나다

문서 79개, 실험 스크립트 333개를 전부 보면 반복되는 단위는 하나다.

```
가설 수립 → 실험 실행 → 측정 → 판정(채택 / 동결 / 폐기)
```

이 단위가 매번 네 종류의 산출물을 만든다: ① 가설·기획 ② 실행 코드 ③ 측정 결과 ④ 판정.
두 저장소에서 이 넷이 각각 다른 곳에, 다른 이름으로 들어갔다.

### 1-4. 문서가 흩어진 원인 다섯 가지

| # | 원인 | 사례 |
|---|---|---|
| ① | 문서 트리와 코드 트리가 대응하지 않음 | `cabt_drl`: 코드 `rade/`, 문서 `walk-through/RADE/`. 이름 규칙 없음. `ete`는 `docs/{s}/` ↔ `experiments/{s}/` 거울 규약이 있어 잘 작동 |
| ② | 같은 종류의 문서가 다섯 가지 이름 | `charter` / `roadmap` / `proposal` / `plan` / `system`. 열어봐야 차이를 앎 |
| ③ | 같은 주제가 여러 곳에 | "국면 판정" — `regime-methodology.md`, `rade_lab/ROADMAP.md`, `regime_eval/`, `m_rade/regime/`, `ete/docs/strat03_regime/` 다섯 곳 |
| ④ | 시간순과 주제순이 같은 폴더에 | `2026-09-04_BACKTEST_AUDIT_REPORT.md`(쌓이는 로그)와 `strategy_catalog.md`(갱신되는 현황판)가 나란히 |
| ⑤ | 판정이 문서가 아니라 코드 배너에 | FLARE 종료 사실이 `flare/README.md` 경고 블록과 `ensemble_presets.py` 독스트링에. 현황판(`SYSTEM_ARCHITECTURE_GUIDE.md`)은 수동 갱신이라 멈춤 |

### 1-5. 구조가 자꾸 바뀐 이유

08-22 `python/`→`rade/`, 09-01 ete 재구조화, 09-09 M-RADE 신설 — **매번 전략이 죽거나 태어날 때 구조가 바뀌었다.** 구조가 전략 수명주기를 따라가고 있는데, 그릇이 그것을 전제하고 만들어지지 않았다.

### 1-6. 정지된 차트 뷰어

`cabt_drl` 초기에 Node + TradingView Lightweight Charts로 캔들 뷰어를 만들었다(660줄). 목적은 "데이터를 눈으로 보며 전략 구상과 실험 결과의 문제점 파악". 그런데 실제 기능의 절반은 바이낸스에서 받아 JSON으로 저장하는 것이었고, 이 부분은 `datalake/`가 대체했다. 살릴 가치가 있는 것은 **보는 기능**이며, 역할을 바꿔야 한다(§7).

---

## 2. 설계 원칙

### 2-1. 축을 두 개로 쪼갠다

"전략별 / 작업 단계별 / 수명주기별" 중 하나를 고르면 안 된다. 관찰된 실패가 "전략이 죽거나 태어날 때마다 구조가 바뀐다"였으므로, 해법은 **그릇을 고정하고 내용물만 바꾸는 것**이다.

| 축 | 기준 | 변화 빈도 |
|---|---|---|
| 1층: 관심사 | platform / research / deploy / viewer / reference | 거의 안 변함 |
| 2층: 연구 내부 | 전략 하나 = 폴더 하나 | 전략이 생기고 죽음 |
| 상태 | 생존 / 동결 / 폐기 | **폴더가 아니라 레지스트리 한 곳** |

### 2-2. 수명주기를 디렉터리로 표현하지 않는다

FLARE가 죽었다고 폴더를 옮기면 링크가 깨지고 이력이 끊긴다. 죽어도 제자리에 두고 `research/REGISTRY.md` 한 줄만 바꾼다.

### 2-3. 이동에는 두 종류가 있고, 서로 독립이다

처음 안에서는 둘을 "승격"이라는 한 단어로 뭉갰다. 이는 오류였다.

| 이동 | 이름 | 조건 | 의미 |
|---|---|---|---|
| `research/` → `platform/` | **공용화** | 두 전략 이상이 씀 | 범용성. 실전과 무관 |
| `research/` → `deploy/` | **투입** | VERDICT 통과 + 파라미터 동결 | 돈이 걸림. 범용성과 무관 |

백테스트 엔진은 범용이지만 실전과 무관하고, `STANDARD_GOLDEN`은 RADE 전용 로직이지만 페이퍼로 돌고 있다. 두 축은 직교한다.

|  | 전략 전용 | 여러 전략이 씀 |
|---|---|---|
| **연구 중** | `research/strat02/exp/` | `platform/backtest/` |
| **운용 중** | `deploy/standard_golden/` | `platform/live/` |

---

## 3. 최상위 디렉터리

```text
crypto_asset_auto_trader/
├── AGENTS.md         # 규약. 매 세션 로드. 짧게.
├── README.md         # 진입점 + 진행 상태
│
├── platform/         # 여러 전략이 쓰는 도구. 거의 안 변함.
│   ├── data/         #   원장·수집기·이관기 (현재 tools/)
│   ├── backtest/     #   MTM 백테스터, 수수료·슬리피지 모델
│   ├── guardrail/    #   data_guardrail, adversarial_validator
│   ├── regime/       #   국면 판정 엔진 (HMM, 4H 관제탑) — 공용화 첫 대상
│   └── live/         #   페이퍼 트레이딩 러너 프레임워크 (PaperTrader 클래스 등)
│
├── research/         # 전략별. 자주 변함.
│   ├── REGISTRY.md   #   ★ 모든 전략의 현재 상태 — 단일 출처
│   └── {strategy}/   #   §4
│
├── deploy/           # 실제로 돌고 있는 것. 동결.
│   ├── MANIFEST.md   #   ★ 지금 무엇이 돌고 있는가 — 단일 출처
│   ├── {instance}/   #   §5
│   ├── _runner/      #   공통 오케스트레이터 (run_master_paper_traders.py 후신)
│   └── _state/       #   포지션·에쿼티·로그. .gitignore. 재현 불가.
│
├── viewer/           # 실험 검사기. Node + Lightweight Charts. §7
├── reference/        # 방법론·표준·외부 지식. 전략 무관, 시점 무관. §6
│
├── artifacts/        # 실험 산출물 (trades/markers/equity). .gitignore
├── datalake/         # 시장 데이터. .gitignore. → data-policy.md
├── manifests/        # 원장·출처 대장
└── scratch/          # 임시. .gitignore
```

| 디렉터리 | 변경 빈도 | 틀렸을 때 |
|---|---|---|
| `platform/` | 낮음 | 여러 실험 결과가 틀림 |
| `research/` | 높음 | 그 실험 결과가 틀림 |
| `deploy/` | **동결** | **돈이 나감** |

---

## 4. `research/` — 전략 폴더

```text
research/{strategy}/
├── CHARTER.md      # 가설·규칙·사전선언. 사람이 씀. 파일명 고정.
├── RESULTS.md      # 측정 결과. 스크립트가 갱신. 사람이 편집하지 않음.
├── VERDICT.md      # 판정과 근거. 사람이 씀.
├── params.yaml     # 튜닝된 값
├── exp/            # 실험 스크립트
└── decisions/      # 시점이 증거인 문서만. §6-3
```

**세 파일명은 예외 없이 고정한다.** 원인 ②(다섯 가지 이름)에 대한 대응이다.

**문서와 코드가 한 폴더에 있다.** 원인 ①(트리 불일치)에 대한 대응이다. `ete`의 거울 규약을 계승하되, 두 트리를 하나로 합쳤다.

**`RESULTS.md`는 사람이 편집하지 않는다.** 현재 `rade/config/presets.py`는 측정 결과(`expected_4yr_return="+187.06%"`)가 설정 소스코드에 문자열로 박혀 있다. 칼마 정의를 고쳤을 때 설정 코드 전체를 손으로 고쳐야 했고("전량 재산출하여 교체했습니다"), 데이터가 늘거나 지표 정의가 바뀔 때마다 반복된다. 측정 결과는 코드가 아니라 산출물이다.

### `REGISTRY.md`

이 표 하나로 전체 현황이 복원되어야 한다. README 배너, 독스트링 배너는 전부 제거한다(원인 ⑤).

```markdown
| 전략 | 상태 | 최종 판정 | 근거 | 갱신 |
|---|---|---|---|---|
| rade           | 🟢 운용 | STANDARD_GOLDEN 3배, 칼마 2.01 | rade/VERDICT.md | 2026-09-08 |
| strat03_regime | 🟢 운용 | v1.3 롱온리. v1.2는 선행참조로 폐기 | strat03_regime/VERDICT.md | 2026-09-06 |
| m_rade         | 🔵 개발 | RADE HMM → 4H 관제탑 교체 중 | m_rade/CHARTER.md | 2026-09-09 |
| strat02_squeeze| 🔵 개발 | 스퀴즈 엔진 검증, 횡보 MR 동결 | strat02_squeeze/RESULTS.md | 2026-09-11 |
| strat01_vwap   | 🟡 동결 | 표본 35일뿐 | strat01_vwap/VERDICT.md | 2026-08-30 |
| flare          | 🔴 폐기 | 인과 측정 시 무조건진입보다 못함 | flare/decisions/2026-09-09_termination.md | 2026-09-09 |
| alpha_expl.    | 🔴 폐기 | 후보 7개 전부. 크기 부족 | alpha_exploration/VERDICT.md | 2026-09-08 |
| drl            | ⚫ 미착수 | 코드 0줄 | — | — |
```

### 공용화 규칙

두 전략 이상이 같은 코드를 쓰면 `platform/`으로 올린다. 첫 대상은 국면 판정 엔진 — RADE(HMM), strat03(4H 관제탑), M-RADE가 공유한다.

---

## 5. `deploy/` — 운용 중인 것

### 5-1. 왜 별도인가

`research/`와 다른 규칙이 적용되기 때문이다.

| | `research/` | `deploy/` |
|---|---|---|
| 변경 | 매일 자유롭게 | 동결. 명시적 재배포로만 |
| 파라미터 | 튜닝 중인 값 | 고정된 스냅샷 |
| 상태 | 없음 | 포지션·에쿼티 — 재현 불가 |
| 실패 시 | 결과가 틀림 | 손실 |

이 필요는 이미 느껴졌었다 — `rade_lab/README.md`: "기존 프로덕션 `rade/` 시스템을 100% 동결한 상태에서 연구". 다만 그 방식은 전략마다 `_lab`을 만들어야 해서 반복된다. 축을 최상위로 올리면 한 번으로 끝난다.

### 5-2. 배포 단위는 전략이 아니라 프리셋 인스턴스

`run_master_paper_traders.py`가 이미 그렇게 돌고 있다.

```python
PaperTrader(preset_name="STANDARD_GOLDEN", instance_id="standard")
PaperTrader(preset_name="MONSTER_MINI",    instance_id="monster_mini")
```

같은 `research/rade/` 로직에서 프리셋이 다른 인스턴스가 나온다.

```text
deploy/standard_golden/
├── manifest.yaml           # 출처 고정
├── params.frozen.yaml      # research/rade/params.yaml 의 스냅샷
└── run.py                  # 크론 진입점
```

```yaml
# manifest.yaml
strategy:      research/rade
source_commit: a1b2c3d
params_hash:   sha256:7f3e...
deployed_at:   2026-08-27
data_as_of:    2026-08-31
verdict:       research/rade/VERDICT.md
capital:       paper / 10000 USDT
```

### 5-3. 파라미터 분리의 진짜 이유

파라미터를 코드에서 분리하는 이유로 세 가지가 논의됐다.

1. **비밀 유지** — 약한 논거. 구조를 아는 사람이 값을 재튜닝하는 데 반나절이면 충분하다. 저장소가 비공개가 된 뒤로는 거의 무의미.
2. **측정값 분리** — 강한 논거. §4의 `RESULTS.md` 항목.
3. **동결** — 가장 강한 논거. 지금은 `presets.py` 하나를 백테스트도 읽고 페이퍼 트레이더도 읽는다. **튜닝하다가 값을 고치면 돌고 있는 페이퍼 트레이더의 거동이 다음 사이클부터 조용히 바뀐다.** 기록도 없다.

분리하면 검사를 걸 수 있다.

```
$ python platform/data/check_deploy_drift.py
⚠ standard_golden
    배포 시점  research/rade @ a1b2c3d
    현재       research/rade @ f9e8d7c  (14 커밋 앞섬)
    파라미터   mr_risk_pct  0.080 → 0.065  변경됨
```

### 5-4. `REGISTRY.md`와 `MANIFEST.md`는 분리한다

갱신 주체(연구자 vs 배포)와 빈도가 다르다. `deploy/`에 폴더가 없으면 안 도는 것이라 상태가 자명하다 — `ENSEMBLE_82`는 FLARE 종료로 폐기됐으니 폴더를 지우면 끝난다.

---

## 6. 문서 다섯 종류

### 6-1. 분류

| 종류 | 위치 | 갱신 | 판별 질문 |
|---|---|---|---|
| **규약** | `AGENTS.md` | 덮어씀 | 에이전트/개발자가 지켜야 하는가? |
| **전략 문서** | `research/{s}/CHARTER·RESULTS·VERDICT` | 덮어씀 | 특정 전략에 속하는가? |
| **시점 문서** | `research/{s}/decisions/` | **수정 금지** | 하루 늦게 썼으면 내용이 달라지는가? |
| **참조 문서** | `reference/` | 덮어씀 | 전략과 무관한 방법론·표준·외부 지식인가? |
| **임시** | `scratch/` | 버림 | 이 작업이 끝나면 가치가 사라지는가? |

### 6-2. 왜 `journal/`을 없앴나

처음 안에는 최상위 `journal/`(시간순, append-only)이 있었다. 기존 날짜 붙은 문서 6개를 실제로 열어본 결과:

| 파일 | 실제 내용 | 있어야 할 곳 |
|---|---|---|
| `2026-09-04_BACKTEST_AUDIT_REPORT` | 백테스터 편향 처리 현황표 | `platform/backtest/` 주제 문서 |
| `2026-09-04_SENSITIVITY_ANALYSIS` | 실험 결과 | `research/rade/RESULTS.md` |
| `2026-09-05_WALK_FORWARD` | 실험 결과 | `research/rade/RESULTS.md` |
| `2026-09-08_MONSTER_100X_WALK_FORWARD` | 실험 결과 | `research/rade/RESULTS.md` |
| `2026-09-08_FLARE_DECISION_RULE` | **"2025~2026 데이터 관측 이전에 확정"** | 시점 문서 |
| `2026-09-09_FLARE_TERMINATION_REPORT` | 위 규칙에 따른 판정 | 시점 문서 |

4개는 날짜가 파일명 장식이었고(임시방편), 2개만 날짜가 내용의 일부였다. 진짜 시점 문서는 적고, 항상 특정 전략에 딸려 있다. 최상위 디렉터리를 쓸 만큼이 아니다.

### 6-3. 시점 문서의 정의

> **하루 늦게 썼다면 내용이 달라지는가?**

"예"가 되는 경우는 사실상 하나다 — **결과를 보기 전에 무언가를 확정한 문서, 그리고 그에 대한 판정.** `AGENTS.md`의 "선험적 권한 위계"이고, `ete`의 `pre_declaration.md`가 같은 성격이다. `research/{s}/decisions/YYYY-MM-DD_*.md`에 두고 수정하지 않는다.

git이 이력을 갖고 있으니 중복 아니냐는 반론에 대해: git은 *무엇이 바뀌었나*를 보존하지만 *그때 무엇을 몰랐나*는 보존하지 않는다. FLARE 결정 규칙의 가치는 "2025년 데이터를 아직 안 봤다"는 상태에 있고, 그건 diff에 나타나지 않는다.

### 6-4. 임시 메모의 자리

"지금 필요한지 모르겠는데 이따가/며칠 뒤 대화에 필요할 것 같다"는 동기는 정당하다. 다만 그건 문서가 아니라 작업 중 컨텍스트다. `scratch/`에 두고, **대화가 끝나면 결론을 위 네 곳 중 하나로 옮기고 버린다.** 임시 파일이 `docs/tmp/`에 눌러앉는 것을 막는 건 위치가 아니라 이 습관이다.

실제로 `docs/tmp/opus5_cache2.md`(IC 정의, Grinold & Kahn)는 임시가 아니라 참조 문서였다. `premium-index-reference.md`, `regime-methodology.md`, `verification_standard.md`도 마찬가지다. 이런 것들이 `reference/`에 간다.

---

## 7. `viewer/` — 역할 전환

### 7-1. 데이터 뷰어 → 실험 검사기

기존: 바이낸스에서 받아 캔들을 본다. 새 역할: **실험이 만든 것을 캔들 위에 겹쳐 본다.**
strat03 v1.2의 선행참조는 감사 스크립트로 찾았지만, 진입 시점을 캔들 위에 찍어놓고 봤으면 눈으로 먼저 보였을 것이다.

### 7-2. 전제: 실험 산출물 규약

뷰어보다 이것이 먼저다. 모든 실험 스크립트가 정해진 형식으로 출력한다.

```text
artifacts/{strategy}/{run_id}/
├── meta.json      # 전략, 파라미터, data_as_of, git_sha, 기간
├── trades.csv     # entry_time, exit_time, side, entry, exit, pnl, exit_reason
├── markers.csv    # time, type(signal|regime_change), label
├── bands.csv      # time, upper, mid, lower
└── equity.csv     # time, equity, drawdown
```

### 7-3. 화면

```
[심볼 ▾] [해상도 ▾] [기간 ────]     [실험 run ▾]
┌────────────────────────────────────────────┐
│ 캔들 + 진입/청산 마커 + 국면 배경색 + 밴드     │
├────────────────────────────────────────────┤
│ 자산곡선 + 낙폭                              │
└────────────────────────────────────────────┘
```

### 7-4. 데이터 연결 — DuckDB-node (결정, 2026-09-12)

처음 안은 "실험 스크립트가 `chart.json`을 내보내고 Node는 정적 서빙"이었다. 이는 **실험 결과를
볼 때는 맞지만 전략 구상용으로는 틀렸다.** 구상할 때는 종목·기간·해상도를 자유롭게 바꿔가며
봐야 하고, 그때마다 Python으로 JSON을 뽑을 수는 없다. 뷰어의 두 목적 중 "전략 구상"을
빠뜨린 판단이었다.

따라서 처음부터 live 조회다. 선택지 셋 중 **DuckDB-node**를 골랐다.

| 방식 | 판단 |
|---|---|
| Python API + Node 프록시 | 확실하지만 프로세스 2개 |
| **DuckDB-node** | Node 단일 프로세스. `npm install duckdb` 하나. parquet 직접 쿼리, 리샘플은 `time_bucket` 한 줄. **채택** |
| Node parquet 리더 (hyparquet) | 리샘플을 직접 짜야 함 |

실측: BTC 1m 3M행에서 1h 4,320봉 리샘플 133ms.

**페이징은 창(window) 방식이다.** 버퍼는 보이는 범위 주변 15,000봉만 유지한다. 양쪽 끝
50봉 안쪽에 들어오면 5,000봉을 이어 받고 반대쪽을 버린다. 1분봉으로 몇 년을 훑어도 메모리와
`setData` 비용이 일정하다(페이지당 ~130~190ms). 처음엔 "봉이 너무 많다"고 거부하는 방식이었는데,
탐색 도구에서 거부는 답이 아니다.

서버는 `dir=back|forward` 양방향. `LIMIT` 을 고르려고 매번 전 구간을 훑으면 1분봉에서 700ms 가
걸려서, 요청 봉 수의 2배 폭만 먼저 스캔하고 모자라면 전 구간으로 폴백한다(90ms).

`setData` 는 뷰 리셋과 범위 변경 콜백을 다음 프레임에 적용한다. 그 콜백이 "끝에 닿았다"로
오인되어 불필요한 로딩을 유발했다. 데이터 반영 중엔 콜백을 막고(`_muted`), 초기 범위 지정은
반영 다음 프레임에 한다.

**키보드**: `←→` 보이는 폭의 10% · `Ctrl+←→` 한 화면 · `Ctrl+Shift+←→` 요청 범위의 처음/끝
(버퍼에 없으면 새로 받는다).

**원천은 종목당 하나로 고정한다.** 같은 종목의 1h 파티션(REST 수집본)과 1m→1h 리샘플이 3개 봉에서
다르다. 항상 가장 고해상도 파티션에서 리샘플해야 화면마다 다른 값이 보이는 일이 없다.
원천보다 고해상도 요청은 거부한다. 한 번에 20,000봉 상한.

살린 것: `chartManager.js`(`setMarkers` 포함 — 오버레이 슬롯이 이미 있었다), `style.css`.
버린 것: `services/binanceService.js`, `dataStorageService.js`, `/api/data/fetch` 계열, `fileListManager.js`, `datePickerManager.js`(flatpickr 의존 — 네이티브 `<input type=date>` 로 대체).

```
viewer/
├── server.js                    Express, /api + 정적
├── services/datalakeService.js  DuckDB 조회. 종목 목록·보유 구간·리샘플
├── services/artifactsService.js artifacts/ run 목록·읽기 (DuckDB read_csv)
├── controllers/, routes/        /api/symbols · /api/klines · /api/runs · /api/runs/:strategy/:run_id
├── tools/check_run.js           run ↔ 뷰어 리샘플 정렬 검증 (§7-5 A)
├── config/constants.js          DATALAKE_ROOT, ARTIFACTS_ROOT, MAX_CANDLES
└── public/  index.html · js/app.js · js/chartManager.js · css/style.css
```

### 7-5. 오버레이 — 첫 예제 ceiling 으로 검증 (결정, 2026-09-14)

`artifacts/ceiling/btcusdt_5m_l{100,200,300}` 을 첫 예제로 골랐다. 완전 예지 마커는 **정의상 판정 TF 종가의 극점**에
있고 **진입가 == 그 봉 종가**여야 하므로, 어긋나면 뷰어 쪽 버그다. 정답이 정의에서 나오는 유일한 종류의 run 이다.
또 모든 거래가 `reverse` 로 끝나 항상 포지션을 들고 있으므로 국면 배경(L/S 교대)까지 같이 검증된다.

**오버레이 데이터 원천 — DuckDB `read_csv`** (§9 미결 해소). 캔들과 조회 경로가 하나이고, run 이 커지면 시간 범위 필터를
같은 방식으로 붙인다. 지금은 run 하나(5,420건)를 통째로 보낸다. 시각은 서버에서 UTC epoch 초로 바꾼다.

**스냅 규칙 — 체결 시각 기준.** 규약의 `time` 은 봉 시가 시각이고 체결은 그 봉 종가다. 앵커 = `time + tf_min·60`,
표시 봉 = 앵커 − 1초를 담는 버퍼 봉. 5m 뷰면 그 봉, 1m 뷰면 5m 버킷의 **마지막** 1m 봉(체결 봉), 1h 뷰면 담고 있는 1h 봉.
라이브러리의 암묵 스냅에 맡기지 않는다. 같은 봉에 여러 마커가 들어가면 합치지 않고 모두 남긴다.
마커 전체는 메모리에 두고 버퍼가 바뀔 때마다(`_push`) 버퍼 범위로 잘라 다시 그린다.

**run 이 조회 조건을 지배한다.** run 을 고르면 종목·판정 TF·기간이 meta 에서 정해진다. 그 뒤 해상도만 바꿔 정렬을 본다
(해상도 변경 시 기간은 run 의 것을 유지).

**국면 배경**은 Lightweight Charts 에 배경 밴드가 없어 값 1 의 히스토그램을 전용 스케일(여백 0)에 깔아 봉마다 색칠한다.
캔들보다 먼저 추가해야 뒤에 깔린다.

**자산곡선**은 하단 별도 차트, 논리 범위로 양방향 동기화. 논리축은 등간격이라 시간이 성긴 equity 를 그대로 넣으면 x 가 어긋난다 —
equity 를 **캔들 시각 격자에 계단식으로 펼쳐**(청산 체결 이후부터 그 값, 첫 청산 전 0) 두 차트의 시간 배열을 같게 만든다.
`setData` 의 뷰 리셋이 동기화를 타고 반대편 차트를 끝으로 밀어내는 문제가 있어 `_muted` 중에는 동기화도 막는다.

**시간대는 UTC 기본** (토글로 로컬). artifacts·datalake 가 UTC 인데 표시가 KST 면 trades.csv 와 대조할 때 9시간이 어긋난다.

검증 결과 (BTC 5m·λ1, 2026-09-14):

| # | 검증 | 결과 |
|---|---|---|
| A | 리샘플 일치 — 진입·청산 봉 종가 == trades.csv (`tools/check_run.js`, 뷰어의 `getKlines` 경유) | **10,840/10,840** (λ2 3,778 · λ3 1,952 도 전부 일치). pandas stride 리샘플 == DuckDB `time_bucket` |
| B | 스냅 — 1m·5m·15m·1h·4h 에서 버퍼 내 마커 수 == 체결 시각이 버퍼 안인 마커 수; 1m·5m 뷰에서 마커 봉 종가 == 진입가; 5m 뷰에서 ±1봉 국소 극점 | 전 해상도 일치. 1m 345/345 체결 봉 일치. 국소 극점 345/345. 버퍼 끝 봉에 체결되는 마커가 빠지는 버그 1건 발견·수정 |
| C | 창 버퍼 — 1m 뷰로 5,000→15,000 봉 성장, 양방향 트리밍 통과 | 매 페이지에서 마커·국면·자산곡선 수 일치 |
| D | 국면 배경 — L/S 교대에 빈틈 없음 | 빈틈 0 (첫 진입 전·마지막 청산 후만 비어 있음) |
| E | 자산곡선 — 끝값 == RESULTS §1 | 13,581% = 14.91%/일 × 911일. 최대낙폭 0 (완전 예지) |
| F | run 전환 — λ3 마커 ⊂ λ1 마커 | **977/977 포함** (벌금이 커지면 같은 극점 집합에서 골라낸다) |

이 예제가 드러낸 의미 결정 둘: (1) 마커를 봉 시가에 찍을지 체결 봉에 찍을지 — 체결 봉. (2) 1m 뷰에서 마커는 **1m 고저의
극점이 아니라 5m 종가의 극점**에 있다. 꼬리 끝에서 벗어나 보이는 것은 버그가 아니라 MAE 가 0 이 아닌 이유 그 자체다.

---

## 8. 이관 순서

전략 하나씩 옮길 수 있게 짰다. 절반만 옮긴 상태로도 굴러간다.

| 순서 | 작업 | 이유 | 상태 |
|---|---|---|---|
| 1 | `tools/` → `platform/data/`, `REGISTRY.md` 뼈대 | 이미 있는 것 자리 잡기 | 미착수 |
| 2 | **`viewer/` 데이터 뷰어** — datalake 캔들, 레이어 슬롯 | 전략 구상에 지금 바로 필요. 이관과 무관 | **완료** (2026-09-12) |
| 2.5 | **`research/ceiling/`** 완전 예지 그리드 — `research/` 3파일 규약 · `REGISTRY.md` · `artifacts/` 규약의 첫 사례 | 전략이 아닌 시장 통계라 이관과 무관하게 지금 시작 가능 | 설계 완료 (2026-09-12) |
| 3 | `research/rade/` + `artifacts/` 규약 | 유일한 운용 중 전략. 3파일 규약 실전 검증 | 미착수 |
| 4 | `viewer/` 오버레이 레이어 (마커·국면·밴드·에쿼티) | **2.5번 산출물로 테스트** (마커·에쿼티). 국면·밴드는 3번 이후 | 미착수 |
| 5 | `research/strat03_regime/`, `research/m_rade/`, `platform/regime/` 공용화 | 합류 지점. 뷰어로 눈 검증 | 미착수 |
| 6 | `strat01`, `strat02` | 진행 중인 것 | 미착수 |
| 7 | `flare`, `alpha_exploration` → 폐기 기록 + `decisions/` | 문서만. 코드는 참조용 | 미착수 |

**순서 변경 이력 (2026-09-12)**: 처음엔 뷰어를 RADE 이관 뒤(3번)에 뒀다. "RADE 산출물이 있어야
뷰어를 테스트할 수 있다"는 이유였는데, 그건 이관하는 쪽의 편의였다. 뷰어의 첫 목적(전략 구상)은
실험 산출물 없이 지금 있는 데이터만으로 성립한다. 데이터 뷰어를 먼저 만들고 오버레이는 첫 전략
이관 후 붙이는 것으로 바꿨다. 캔들 파이프라인이 오버레이의 전제라 순서도 자연스럽다.

**순서 변경 이력 (2026-09-12, 2차)**: 오버레이(4번)의 테스트 데이터를 RADE(3번)가 아니라
완전 예지 그리드(2.5번)에서 받기로 했다. 완전 예지 거래는 정의상 극점에서 진입·반전하므로 마커가
한 봉만 어긋나도 눈에 보인다 — 실전 전략 마커로는 정렬 버그를 잡을 수 없다. 또 `research/`·
`REGISTRY.md`·`artifacts/` 규약이 전부 종이 위에만 있었는데, 전략 이관 없이 셋을 한 실험으로
검증할 수 있다. 그리드 실험이 규약에 강제한 결정: **그리드 전체는 run 이 아니다** (셀은
`results/grid.csv` 한 파일, run 은 캔들 위에 겹쳐 볼 대표 셀만).

부수 결과: 이 저장소에 `.venv` 가 없어서 `tools/` 를 다른 저장소의 venv 로 돌리고 있었다.
뷰어 작업과 함께 루트 `.venv` 와 `requirements.txt` 를 만들어 자체 완결시켰다.

두 원본 저장소는 읽기 전용 아카이브로 동결한다. `cabt_drl`은 이름이 내용과 맞지 않으므로(DRL 코드 0줄) 통합이 끝나면 저장소 이름도 정리 대상이다.

---

## 9. 미결

확신 없는 부분을 확신 있는 것처럼 적으면 나중에 규칙인 줄 알고 따르게 된다. 아래는 아직 결정되지 않았다.

| 항목 | 현재 입장 | 언제 결정 |
|---|---|---|
| `platform/` ↔ `research/` 경계 | "두 전략 이상이 쓰면 공용화". 국면 판정처럼 연구인 동시에 인프라인 것이 실제로 잘 나뉠지 미확인 | 4단계(strat03·m_rade 이관) |
| `decisions/` vs `VERDICT.md` 내장 | 전략당 시점 문서가 한두 개뿐이면 별도 폴더 대신 VERDICT 안에 절로 넣는 것도 가능 | 2단계(rade 이관)에서 실제 개수 확인 |
| ~~뷰어 오버레이 데이터 원천~~ | 해소 — DuckDB `read_csv` (§7-5, 2026-09-14) | — |
| `REGISTRY.md` 자동 생성 | 지금은 수동. `deploy/MANIFEST.md`처럼 스크립트가 만들 수 있는지 | 2단계 |
