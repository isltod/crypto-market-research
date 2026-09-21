/**
 * check_run — 실험 run 과 뷰어 리샘플의 정렬 검증 (뷰어 효용성 테스트 A).
 *
 *   node tools/check_run.js ceiling btcusdt_5m_l100
 *
 * 뷰어가 실제로 쓰는 datalakeService.getKlines 로 run 의 판정 TF 캔들을 전부 받아,
 * trades.csv 의 진입·청산 시각 봉이 (1) 존재하고 (2) 그 봉 종가가 entry/exit 와 일치하는지 센다.
 * 실험 스크립트(pandas stride 리샘플)와 뷰어(DuckDB time_bucket)가 다르면 여기서 드러난다.
 * 완전 예지 run 은 정의상 5,420/5,420 이어야 한다.
 */
const datalake = require('../services/datalakeService');
const artifacts = require('../services/artifactsService');

const TF_NAME = { 1: '1m', 5: '5m', 15: '15m', 30: '30m', 60: '1h', 240: '4h', 1440: '1d' };
const iso = (sec) => new Date(sec * 1000).toISOString().replace('T', ' ').slice(0, 19);

async function main() {
  const [strategy, runId] = process.argv.slice(2);
  if (!strategy || !runId) { console.error('usage: node tools/check_run.js <strategy> <run_id>'); process.exit(2); }

  const run = await artifacts.getRun(strategy, runId);
  if (!run) throw new Error(`run 없음: ${strategy}/${runId}`);
  if (run.meta.kind === 'node_sets') return checkNodeSets(run);
  const { meta, trades, markers, equity } = run;
  const interval = TF_NAME[meta.tf_min];
  const t0 = performance.now();

  // 판정 TF 캔들 전부 — forward 페이징
  const closes = new Map();
  let start = new Date(meta.period.train_start + 'Z').toISOString();
  const end = new Date(new Date(meta.period.train_end + 'Z').getTime() + 1000).toISOString();
  let pages = 0;
  for (;;) {
    const r = await datalake.getKlines({ symbol: meta.symbol, interval, start, end, limit: 20000, dir: 'forward' });
    pages++;
    for (const c of r.candles) closes.set(c.time, c);
    if (!r.meta.has_more || !r.candles.length) break;
    start = new Date((r.meta.end + meta.tf_min * 60) * 1000).toISOString();
  }
  console.log(`${strategy}/${runId}  ${meta.symbol} ${interval}  캔들 ${closes.size.toLocaleString()} (${pages} 페이지, ${Math.round(performance.now() - t0)}ms)`);
  console.log(`trades ${trades.length}  markers ${markers.length}  equity ${equity.length}  meta.n_trades ${meta.n_trades}`);

  // A. 진입·청산 봉 존재 + 종가 일치
  let missing = 0, mismatch = 0;
  const samples = [];
  for (const t of trades) {
    for (const [when, px] of [[t.entry_time, t.entry], [t.exit_time, t.exit]]) {
      const c = closes.get(when);
      if (!c) { missing++; if (samples.length < 5) samples.push(`없음 ${iso(when)}`); continue; }
      if (Math.abs(c.close - px) > 1e-9) {
        mismatch++;
        if (samples.length < 5) samples.push(`불일치 ${iso(when)} 뷰어 ${c.close} vs run ${px}`);
      }
    }
  }
  const checks = trades.length * 2;
  console.log(`A 정렬  봉 없음 ${missing} · 종가 불일치 ${mismatch} / ${checks}  →  ${missing + mismatch === 0 ? 'PASS' : 'FAIL'}`);
  for (const s of samples) console.log('   ', s);

  // 부가: 마커/거래 개수 일관성, 자산곡선 끝값
  const sig = markers.filter((m) => m.label !== 'X').length;
  console.log(`마커(L/S) ${sig} == trades ${trades.length}  →  ${sig === trades.length ? 'PASS' : 'FAIL'}`);
  const last = equity[equity.length - 1];
  const days = (new Date(meta.period.train_end + 'Z') - new Date(meta.period.train_start + 'Z')) / 86400e3;
  console.log(`equity 끝값 ${last.equity.toFixed(1)}%  (${days.toFixed(0)}일 · ${(last.equity / days).toFixed(2)}%/일)  최대낙폭 ${Math.max(...equity.map((e) => e.drawdown)).toFixed(2)}%`);
  process.exit(missing + mismatch === 0 && sig === trades.length ? 0 : 1);
}

/**
 * kind=node_sets (architecture §7-6): 노드는 1m 사건이므로 (1) 모든 노드 시각이 1m 봉으로 존재하고
 * (2) 계층이 meta 의 중첩 규칙(D⊂A⊂C⊂B → 1~4)에 맞게 1~4 만 있으며 (3) states 조회가 버퍼 범위·해상도로 캔들 시각과 일치하는지 본다.
 */
async function checkNodeSets(run) {
  const { meta, markers, strategy, run_id: runId } = run;
  const t0 = performance.now();
  const times = new Set();
  let start = new Date(meta.period.train_start + 'Z').toISOString();
  const end = new Date(new Date(meta.period.train_end + 'Z').getTime() + 1000).toISOString();
  for (;;) {
    const r = await datalake.getKlines({ symbol: meta.symbol, interval: '1m', start, end, limit: 20000, dir: 'forward' });
    for (const c of r.candles) times.add(c.time);
    if (!r.meta.has_more || !r.candles.length) break;
    start = new Date((r.meta.end + 60) * 1000).toISOString();
  }
  console.log(`${strategy}/${runId}  ${meta.symbol} 1m  캔들 ${times.size.toLocaleString()} (${Math.round(performance.now() - t0)}ms)`);
  const nodes = markers.filter((m) => m.type === 'node');
  const missing = markers.filter((m) => !times.has(m.time)).length;
  const bursts = nodes.filter((m) => m.burst_first === 1).length;
  console.log(`A 시각  노드 ${nodes.length.toLocaleString()} (버스트 시작 ${bursts.toLocaleString()}) 중 1m 봉 없음 ${missing}  →  ${missing === 0 ? 'PASS' : 'FAIL'}`);
  const badTier = nodes.filter((m) => (m.def === 'B') !== (m.tier >= 1 && m.tier <= 4)).length;
  const tiers = [1, 2, 3, 4].map((t) => nodes.filter((m) => m.tier === t).length);
  console.log(`B 계층  1~4 = ${tiers.join(' / ')} (B 노드 ${nodes.filter((m) => m.def === 'B').length}) · 규칙 위반 ${badTier}  →  ${badTier === 0 ? 'PASS' : 'FAIL'}`);
  // C. states — 어느 하루를 1m·1h 로 받아 캔들 시각과 맞는지
  const day = '2022-03-01';
  const k1 = await datalake.getKlines({ symbol: meta.symbol, interval: '1m', start: day, end: '2022-03-02', limit: 2000, dir: 'forward' });
  const s1 = await artifacts.getStates(strategy, runId, { start: day, end: '2022-03-02', interval: '1m' });
  const k2 = await datalake.getKlines({ symbol: meta.symbol, interval: '1h', start: day, end: '2022-03-02', limit: 2000, dir: 'forward' });
  const s2 = await artifacts.getStates(strategy, runId, { start: day, end: '2022-03-02', interval: '1h' });
  const same = (k, s) => k.candles.length === s.length && k.candles.every((c, i) => c.time === s[i].time);
  const okC = same(k1, s1) && same(k2, s2);
  console.log(`C states  ${day} 1m ${s1.length}/${k1.candles.length} · 1h ${s2.length}/${k2.candles.length} 시각 일치  →  ${okC ? 'PASS' : 'FAIL'}`);
  process.exit(missing === 0 && badTier === 0 && okC ? 0 : 1);
}

main().catch((e) => { console.error(e); process.exit(1); });
