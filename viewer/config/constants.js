const path = require('path');

module.exports = {
  PORT: Number(process.env.PORT) || 3000,
  // 저장소 루트의 datalake/. 뷰어는 이곳만 읽는다 (AGENTS.md §6: datalake 가 기준).
  DATALAKE_ROOT: path.resolve(__dirname, '..', '..', 'datalake'),
  // 실험 산출물. 오버레이 레이어의 원천 (아직 규약 미확정 — architecture.md §7)
  ARTIFACTS_ROOT: path.resolve(__dirname, '..', '..', 'artifacts'),
  // 한 번에 브라우저로 보내는 봉 수 상한
  MAX_CANDLES: 20000,
};
