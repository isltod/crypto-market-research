const path = require('path');

module.exports = {
  PORT: Number(process.env.PORT) || 3000,
  // 저장소 루트의 datalake/. 뷰어는 이곳만 읽는다 (AGENTS.md §6: datalake 가 기준).
  DATALAKE_ROOT: path.resolve(__dirname, '..', '..', 'datalake'),
  // 실험 산출물. 오버레이 레이어의 원천 (규약 architecture.md §7-2, 읽기 services/artifactsService.js)
  ARTIFACTS_ROOT: path.resolve(__dirname, '..', '..', 'artifacts'),
  // 한 번 요청에 보내는 봉 수. 기본 5,000 — 왼쪽 스크롤로 이어 받는다
  DEFAULT_LIMIT: 5000,
  MAX_CANDLES: 20000,
};
