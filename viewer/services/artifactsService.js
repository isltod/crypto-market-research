/**
 * artifacts 조회 서비스 — 실험 산출물(architecture.md §7-2 규약)을 읽는다.
 *
 *   artifacts/{strategy}/{run_id}/
 *   ├── meta.json      전략, 파라미터, data_as_of, git_sha, 기간
 *   ├── trades.csv     entry_time, exit_time, side, entry, exit, pnl, exit_reason
 *   ├── markers.csv    time, type(signal|regime_change), label
 *   ├── bands.csv      time, upper, mid, lower                (선택)
 *   └── equity.csv     time, equity, drawdown
 *
 * CSV 는 DuckDB read_csv 로 읽는다 (§9 미결 → 결정, 2026-09-14). 캔들과 조회 경로가 하나이고,
 * run 이 커지면 시간 범위 필터를 같은 방식으로 붙일 수 있다.
 * 시각은 전부 UTC epoch 초로 바꿔 보낸다. 규약의 time 은 **봉 시가 시각**이며 체결은 그 봉 종가다 —
 * 표시 위치의 스냅은 클라이언트가 meta.tf_min 으로 계산한다.
 */
const path = require('path');
const fs = require('fs');
const duckdb = require('duckdb');
const { ARTIFACTS_ROOT } = require('../config/constants');

const db = new duckdb.Database(':memory:');

function query(sql) {
  return new Promise((resolve, reject) => {
    db.all(sql, (err, rows) => (err ? reject(err) : resolve(rows)));
  });
}

function plain(row) {
  const out = {};
  for (const [k, v] of Object.entries(row)) out[k] = typeof v === 'bigint' ? Number(v) : v;
  return out;
}

const ID_RE = /^[A-Za-z0-9_.-]+$/;
function runDir(strategy, runId) {
  if (!ID_RE.test(strategy) || !ID_RE.test(runId)) throw new Error('잘못된 run 식별자');
  return path.join(ARTIFACTS_ROOT, strategy, runId);
}

function readMeta(dir) {
  const p = path.join(dir, 'meta.json');
  if (!fs.existsSync(p)) return null;
  return JSON.parse(fs.readFileSync(p, 'utf8'));
}

/** artifacts/ 아래 모든 run — meta.json 이 있는 디렉터리만 */
function listRuns() {
  if (!fs.existsSync(ARTIFACTS_ROOT)) return [];
  const runs = [];
  for (const strategy of fs.readdirSync(ARTIFACTS_ROOT)) {
    const sdir = path.join(ARTIFACTS_ROOT, strategy);
    if (!fs.statSync(sdir).isDirectory()) continue;
    for (const runId of fs.readdirSync(sdir)) {
      const dir = path.join(sdir, runId);
      if (!fs.statSync(dir).isDirectory()) continue;
      const meta = readMeta(dir);
      if (!meta) continue;
      runs.push({
        strategy, run_id: runId,
        symbol: meta.symbol, tf_min: meta.tf_min, n_trades: meta.n_trades,
        period: meta.period, kind: meta.kind,
        files: ['trades', 'markers', 'bands', 'equity', 'channel'].filter((f) => fs.existsSync(path.join(dir, `${f}.csv`))),
      });
    }
  }
  return runs.sort((a, b) => a.strategy.localeCompare(b.strategy) || a.run_id.localeCompare(b.run_id));
}

/** CSV 한 파일 → 행 배열. `timeCols` 는 epoch 초로 변환한다 */
async function readCsv(dir, name, timeCols) {
  const p = path.join(dir, `${name}.csv`);
  if (!fs.existsSync(p)) return null;
  const file = p.replace(/\\/g, '/');
  const cols = (await query(`DESCRIBE SELECT * FROM read_csv('${file}', auto_detect=true)`)).map((r) => r.column_name);
  const select = cols.map((c) =>
    timeCols.includes(c) ? `epoch("${c}"::TIMESTAMP)::BIGINT AS "${c}"` : `"${c}"`
  ).join(', ');
  const orderBy = timeCols.find((c) => cols.includes(c)) || cols[0];
  const rows = await query(`SELECT ${select} FROM read_csv('${file}', auto_detect=true) ORDER BY "${orderBy}"`);
  return rows.map(plain);
}

/** run 하나 — meta + 있는 파일 전부 */
async function getRun(strategy, runId) {
  const dir = runDir(strategy, runId);
  const meta = readMeta(dir);
  if (!meta) return null;
  const [trades, markers, bands, equity, channel] = await Promise.all([
    readCsv(dir, 'trades', ['entry_time', 'exit_time']),
    readCsv(dir, 'markers', ['time']),
    readCsv(dir, 'bands', ['time']),
    readCsv(dir, 'equity', ['time']),
    readCsv(dir, 'channel', ['time']),
  ]);
  return { strategy, run_id: runId, meta, trades, markers, bands, equity, channel };
}

module.exports = { listRuns, getRun };
