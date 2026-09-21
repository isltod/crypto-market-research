const datalake = require('../services/datalakeService');
const artifacts = require('../services/artifactsService');

function fail(res, err, status = 400) {
  return res.status(status).json({ success: false, error: err.message || String(err) });
}

module.exports = {
  /** GET /api/symbols */
  listSymbols(req, res) {
    try {
      return res.json({ success: true, data: datalake.listSymbols() });
    } catch (err) { return fail(res, err, 500); }
  },

  /** GET /api/symbols/:symbol/range */
  async getRange(req, res) {
    try {
      const r = await datalake.getRange(req.params.symbol.toUpperCase());
      if (!r) return fail(res, new Error(`datalake 에 없는 종목: ${req.params.symbol}`), 404);
      return res.json({ success: true, data: r });
    } catch (err) { return fail(res, err, 500); }
  },

  /** GET /api/klines?symbol=BTCUSDT&interval=4h&start=2021-01-01&end=2021-03-01&limit=5000&dir=back|forward
   *  back: end 이전 최근 limit 봉 / forward: start 이후 처음 limit 봉 */
  async getKlines(req, res) {
    const { symbol, interval = '1h', start, end, limit, dir } = req.query;
    if (!symbol) return fail(res, new Error('symbol 이 필요하다'));
    try {
      const result = await datalake.getKlines({ symbol: symbol.toUpperCase(), interval, start, end, limit, dir });
      return res.json({ success: true, ...result });
    } catch (err) { return fail(res, err); }
  },

  /** GET /api/runs — artifacts/ 의 실험 run 목록 */
  listRuns(req, res) {
    try {
      return res.json({ success: true, data: artifacts.listRuns() });
    } catch (err) { return fail(res, err, 500); }
  },

  /** GET /api/runs/:strategy/:run_id — meta + trades + markers + bands + equity (시각은 UTC epoch 초) */
  async getRun(req, res) {
    try {
      const r = await artifacts.getRun(req.params.strategy, req.params.run_id);
      if (!r) return fail(res, new Error(`artifacts 에 없는 run: ${req.params.strategy}/${req.params.run_id}`), 404);
      return res.json({ success: true, data: r });
    } catch (err) { return fail(res, err, 500); }
  },

  /** GET /api/runs/:strategy/:run_id/states?start=&end=&interval=1m — 봉별 상태(states.parquet), 버퍼 범위·해상도로 */
  async getStates(req, res) {
    const { start, end, interval } = req.query;
    try {
      const rows = await artifacts.getStates(req.params.strategy, req.params.run_id, { start, end, interval });
      if (!rows) return fail(res, new Error('이 run 에는 states.parquet 이 없다'), 404);
      return res.json({ success: true, data: rows, meta: { interval: interval || '1m', count: rows.length } });
    } catch (err) { return fail(res, err, 500); }
  },
};
