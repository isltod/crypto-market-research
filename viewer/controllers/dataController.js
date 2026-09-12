const datalake = require('../services/datalakeService');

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

  /** GET /api/klines?symbol=BTCUSDT&interval=4h&start=2021-01-01&end=2021-03-01 */
  async getKlines(req, res) {
    const { symbol, interval = '1h', start, end } = req.query;
    if (!symbol) return fail(res, new Error('symbol 이 필요하다'));
    try {
      const result = await datalake.getKlines({ symbol: symbol.toUpperCase(), interval, start, end });
      return res.json({ success: true, ...result });
    } catch (err) { return fail(res, err); }
  },
};
