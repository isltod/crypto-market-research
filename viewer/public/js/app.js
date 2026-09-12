/**
 * 뷰어 진입점 — datalake 캔들을 원하는 해상도로 본다.
 * 오버레이 레이어(artifacts/)는 규약 확정 후 이 파일에 붙는다.
 */
document.addEventListener('DOMContentLoaded', () => {
  const $ = (id) => document.getElementById(id);
  const symbolInput = $('symbolInput');
  const symbolList = $('symbolList');
  const intervalSelect = $('intervalSelect');
  const startInput = $('startInput');
  const endInput = $('endInput');
  const loadBtn = $('loadBtn');
  const hint = $('hint');
  const statusBadge = $('statusBadge');

  const INTERVALS = ['1m', '5m', '15m', '30m', '1h', '4h', '1d'];
  const MINUTES = { '1m': 1, '5m': 5, '15m': 15, '30m': 30, '1h': 60, '4h': 240, '1d': 1440 };
  const DEFAULT_SPAN_DAYS = { '1m': 3, '5m': 14, '15m': 45, '30m': 90, '1h': 180, '4h': 365 * 2, '1d': 365 * 6 };

  const chart = new ChartManager('chartContainer');
  let symbols = new Map();

  const toDate = (sec) => new Date(sec * 1000).toISOString().slice(0, 10);
  const say = (msg, isError = false) => { hint.textContent = msg; hint.classList.toggle('error', isError); };

  // ── 1. 종목 목록 ──────────────────────────────────────────────────────────
  async function loadSymbols() {
    const r = await fetch('/api/symbols').then((x) => x.json());
    if (!r.success) throw new Error(r.error);
    symbols = new Map(r.data.map((s) => [s.symbol, s]));
    symbolList.innerHTML = r.data.map((s) => `<option value="${s.symbol}">${s.native}</option>`).join('');
    statusBadge.textContent = `datalake · ${r.data.length}종`;
  }

  function refreshIntervals(symbol) {
    const entry = symbols.get(symbol);
    const native = entry ? entry.native : '1m';
    const current = intervalSelect.value;
    intervalSelect.innerHTML = INTERVALS
      .filter((i) => MINUTES[i] >= MINUTES[native])
      .map((i) => `<option value="${i}">${i}${i === native ? ' (원천)' : ''}</option>`)
      .join('');
    intervalSelect.value = [...intervalSelect.options].some((o) => o.value === current) ? current : '1h';
  }

  async function resetRange(symbol) {
    const r = await fetch(`/api/symbols/${symbol}/range`).then((x) => x.json());
    if (!r.success) throw new Error(r.error);
    const endSec = Math.floor(new Date(r.data.end).getTime() / 1000) + 86400;
    const span = DEFAULT_SPAN_DAYS[intervalSelect.value] || 180;
    endInput.value = toDate(endSec);
    startInput.value = toDate(endSec - span * 86400);
    say(`${symbol} 보유: ${toDate(new Date(r.data.start) / 1000)} ~ ${toDate(new Date(r.data.end) / 1000)} · 원천 ${r.data.native} · ${r.data.rows.toLocaleString()}행`);
  }

  // ── 2. 캔들 불러오기 ──────────────────────────────────────────────────────
  async function load() {
    const symbol = symbolInput.value.trim().toUpperCase();
    if (!symbols.has(symbol)) return say(`datalake 에 없는 종목: ${symbol}`, true);
    const q = new URLSearchParams({ symbol, interval: intervalSelect.value, start: startInput.value, end: endInput.value });
    loadBtn.disabled = true;
    say('불러오는 중…');
    try {
      const t0 = performance.now();
      const r = await fetch(`/api/klines?${q}`).then((x) => x.json());
      if (!r.success) return say(r.error, true);
      chart.renderData(r.candles);
      const ms = Math.round(performance.now() - t0);
      $('chartSymbol').textContent = r.meta.symbol;
      $('chartInterval').textContent = r.meta.interval + (r.meta.resampled ? ` ← ${r.meta.native}` : '');
      $('chartDateRange').textContent = r.meta.start ? `${toDate(r.meta.start)} ~ ${toDate(r.meta.end)}` : '데이터 없음';
      $('chartMeta').innerHTML = `<span class="kv">봉 <b>${r.meta.count.toLocaleString()}</b></span><span class="kv">조회 <b>${ms}ms</b></span>`;
      say(r.meta.count ? '' : '해당 구간에 데이터가 없습니다', !r.meta.count);
    } catch (err) {
      say(`오류: ${err.message}`, true);
    } finally {
      loadBtn.disabled = false;
    }
  }

  // ── 3. 이벤트 ─────────────────────────────────────────────────────────────
  symbolInput.addEventListener('change', async () => {
    const s = symbolInput.value.trim().toUpperCase();
    symbolInput.value = s;
    if (!symbols.has(s)) return say(`datalake 에 없는 종목: ${s}`, true);
    refreshIntervals(s);
    await resetRange(s);
  });
  intervalSelect.addEventListener('change', () => {
    // 해상도를 바꾸면 기본 기간도 그에 맞게
    const endSec = Math.floor(new Date(endInput.value).getTime() / 1000);
    if (endSec) startInput.value = toDate(endSec - (DEFAULT_SPAN_DAYS[intervalSelect.value] || 180) * 86400);
  });
  loadBtn.addEventListener('click', load);
  [symbolInput, startInput, endInput].forEach((el) => el.addEventListener('keydown', (e) => { if (e.key === 'Enter') load(); }));

  // ── 4. 초기화 ─────────────────────────────────────────────────────────────
  (async () => {
    try {
      await loadSymbols();
      refreshIntervals('BTCUSDT');
      await resetRange('BTCUSDT');
      await load();
    } catch (err) {
      statusBadge.textContent = '연결 실패';
      say(`초기화 실패: ${err.message}`, true);
    }
  })();
});
