# 전략 현황

이 표 하나로 전체 현황이 복원된다. README 배너·독스트링 배너로 상태를 표시하지 않는다.
상태: 🟢 운용 · 🔵 개발 · 🟡 동결 · 🔴 폐기 · ⚪ 설계 · ✅ 판정 완료(비전략)

| 전략 | 상태 | 최종 판정 | 근거 | 갱신 |
|---|---|---|---|---|
| ceiling | ✅ 판정 완료 | 시장 통계(전략 아님). 사전 규칙 0/60 — 실제 천장이 대조군보다 전 스케일에서 낮음(되돌림). 사후 양측 규칙으로 프레임 30m~1h · 일 1~3회 선정 (레버리지 제약 철회 후) | ceiling/VERDICT.md | 2026-09-12 |
| leadlag_residual | 🔴 폐기 | 메이저 12종 리드래그 잔차 평균회귀. 2,870개 그리드 전수 탐색 Gate 3 통과 0개(전멸). 기대수익 +0.02% vs 2-leg 수수료 0.20%. 인과적 엣지 부재 | research/ceiling/decisions/2026-09-15_liquidation_flush_rejection.md | 2026-09-15 |
| liquidation_flush | 🔴 폐기 | 청산 연쇄 소진 흡수 모델. 4,320개 그리드 및 3분할/교차자산 OOS 실측. 실전 안전마진 결여, 슬리피지(0.10%) 시 즉사, BTC 영구 역마진(+0.06%<0.08%), 알트 마이크로마진(+0.22%) 의존 취약성 | research/ceiling/decisions/2026-09-15_liquidation_flush_rejection.md | 2026-09-15 |
| extreme_breakout | 🔴 폐기 (뷰어 열람용 유지) | 폭발 봉 노드 A~G × 국면 검출기 4종. 침묵에서의 보유 결정에 연도 재현 우위 없음(거울상). 검출기 off 청산 사전 기준 0/42 셀. 노드는 core 첫 1/4·방향 0.9 이나 실시간 판별 불가 | extreme_breakout/VERDICT.md (원본 e:/Devs/extreme_breakout_fork6/docs) | 2026-09-21 |

아직 이관되지 않은 전략(rade · strat03_regime · m_rade · strat02_squeeze · strat01_vwap · flare)은
`reference/architecture.md` §4 의 예시 표와 §8 이관 순서를 따른다. 이관되는 시점에 여기에 추가한다.
