/**
 * 뷰어 진입점 — datalake 캔들을 원하는 해상도로 본다.
 * 오버레이 레이어(artifacts/)는 규약 확정 후 이 파일에 붙는다.
 */
document.addEventListener('DOMContentLoaded', () => {
  const $ = (id) => document.getElementById(id);
  const symbolSelect = $('symbolSelect');
  const intervalSelect = $('intervalSelect');
  const startInput = $('startInput');
  const endInput = $('endInput');
  const loadBtn = $('loadBtn');
  const hint = $('hint');
  const statusBadge = $('statusBadge');

  const INTERVALS = ['1m', '5m', '15m', '30m', '1h', '4h', '1d'];
  const MINUTES = { '1m': 1, '5m': 5, '15m': 15, '30m': 30, '1h': 60, '4h': 240, '1d': 1440 };
  const DEFAULT_SPAN_DAYS = { '1m': 3, '5m': 14, '15m': 45, '30m': 90, '1h': 180, '4h': 365 * 2, '1d': 365 * 6 };
  const NATIVE_LABEL = { '1m': '1분봉 원천', '5m': '5분봉 원천', '15m': '15분봉 원천', '30m': '30분봉 원천', '1h': '1시간봉 원천', '4h': '4시간봉 원천', '1d': '일봉 원천' };

  const chart = new ChartManager('chartContainer');
  let symbols = new Map();

  const toDate = (sec) => new Date(sec * 1000).toISOString().slice(0, 10);
  const say = (msg, isError = false) => { hint.textContent = msg; hint.classList.toggle('error', isError); };

  // ── 1. 종목 목록 — 원천 해상도별로 묶는다. 고해상도 종목이 위에 온다. ─────────
  async function loadSymbols() {
    const r = await fetch('/api/symbols').then((x) => x.json());
    if (!r.success) throw new Error(r.error);
    symbols = new Map(r.data.map((s) => [s.symbol, s]));

    const groups = new Map();
    for (const s of r.data) {
      if (!groups.has(s.native)) groups.set(s.native, []);
      groups.get(s.native).push(s.symbol);
    }
    const order = [...groups.keys()].sort((a, b) => MINUTES[a] - MINUTES[b]);
    symbolSelect.innerHTML = order.map((native) =>
      `<optgroup label="${NATIVE_LABEL[native] || native} · ${groups.get(native).length}종">` +
      groups.get(native).map((s) => `<option value="${s}">${s}</option>`).join('') +
      '</optgroup>'
    ).join('');
    symbolSelect.value = symbols.has('BTCUSDT') ? 'BTCUSDT' : r.data[0].symbol;
    statusBadge.textContent = `datalake · ${r.data.length}종`;
  }

  function refreshIntervals(symbol) {
    const native = symbols.get(symbol)?.native || '1m';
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
    const startSec = Math.floor(new Date(r.data.start).getTime() / 1000);
    const endSec = Math.floor(new Date(r.data.end).getTime() / 1000) + 86400;
    const span = DEFAULT_SPAN_DAYS[intervalSelect.value] || 180;
    endInput.value = toDate(endSec);
    startInput.value = toDate(Math.max(startSec, endSec - span * 86400));
    $('rangeInfo').innerHTML =
      `보유 <b>${toDate(startSec)} ~ ${toDate(endSec - 86400)}</b> · 원천 <b>${r.data.native}</b> · <b>${r.data.rows.toLocaleString()}</b>행`;
  }

  // ── 2. 캔들 불러오기 ──────────────────────────────────────────────────────
  async function load() {
    const symbol = symbolSelect.value;
    const q = new URLSearchParams({ symbol, interval: intervalSelect.value, start: startInput.value, end: endInput.value });
    loadBtn.disabled = true;
    say('불러오는 중…');
    try {
      const t0 = performance.now();
      const r = await fetch(`/api/klines?${q}`).then((x) => x.json());
      if (!r.success) return say(r.error, true);
      chart.renderData(r.candles);
      const ms = Math.round(performance.now() - t0);
      const src = r.meta.resampled ? `${r.meta.interval} ← ${r.meta.native}` : r.meta.interval;
      $('chartMeta').innerHTML =
        `<span class="kv"><b>${r.meta.symbol}</b> ${src}</span>` +
        `<span class="kv">${r.meta.start ? `${toDate(r.meta.start)} ~ ${toDate(r.meta.end)}` : '—'}</span>` +
        `<span class="kv">봉 <b>${r.meta.count.toLocaleString()}</b></span>` +
        `<span class="kv"><b>${ms}</b>ms</span>`;
      say(r.meta.count ? '' : '해당 구간에 데이터가 없습니다', !r.meta.count);
    } catch (err) {
      say(`오류: ${err.message}`, true);
    } finally {
      loadBtn.disabled = false;
    }
  }

  // ── 3. 이벤트 ─────────────────────────────────────────────────────────────
  symbolSelect.addEventListener('change', async () => {
    refreshIntervals(symbolSelect.value);
    await resetRange(symbolSelect.value);
    await load();
  });
  intervalSelect.addEventListener('change', () => {
    const endSec = Math.floor(new Date(endInput.value).getTime() / 1000);
    if (endSec) startInput.value = toDate(endSec - (DEFAULT_SPAN_DAYS[intervalSelect.value] || 180) * 86400);
    load();
  });
  loadBtn.addEventListener('click', load);
  [startInput, endInput].forEach((el) => el.addEventListener('keydown', (e) => { if (e.key === 'Enter') load(); }));

  // ── 4. 초기화 ─────────────────────────────────────────────────────────────
  (async () => {
    try {
      await loadSymbols();
      refreshIntervals(symbolSelect.value);
      await resetRange(symbolSelect.value);
      await load();
    } catch (err) {
      statusBadge.textContent = '연결 실패';
      say(`초기화 실패: ${err.message}`, true);
    }
  })();
});
