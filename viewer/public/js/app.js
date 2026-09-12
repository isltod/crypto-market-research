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
  window.viewer = { chart };            // 콘솔 디버깅용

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

  // ── 2. 캔들 불러오기 — 최근 구간부터, 왼쪽 스크롤로 이어 받는다 ────────────
  // 페이지 상태. 종목/해상도/기간이 바뀌면 전부 초기화된다.
  const page = { symbol: null, interval: null, floor: null, hasMore: false, loading: false, total: 0, gen: 0 };

  async function fetchKlines({ symbol, interval, start, end }) {
    const q = new URLSearchParams({ symbol, interval });
    if (start) q.set('start', start);
    if (end) q.set('end', end);
    const r = await fetch(`/api/klines?${q}`).then((x) => x.json());
    if (!r.success) throw new Error(r.error);
    return r;
  }

  function showMeta(meta, ms) {
    const src = meta.resampled ? `${meta.interval} ← ${meta.native}` : meta.interval;
    const first = chart.candles.length ? chart.candles[0].time : meta.start;
    const last = chart.candles.length ? chart.candles[chart.candles.length - 1].time : meta.end;
    $('chartMeta').innerHTML =
      `<span class="kv"><b>${meta.symbol}</b> ${src}</span>` +
      `<span class="kv">${first ? `${toDate(first)} ~ ${toDate(last)}` : '—'}</span>` +
      `<span class="kv">봉 <b>${page.total.toLocaleString()}</b>${page.hasMore ? ' <span title="왼쪽으로 스크롤하면 더 불러옵니다">◀ 더 있음</span>' : ''}</span>` +
      (ms != null ? `<span class="kv"><b>${ms}</b>ms</span>` : '');
  }

  /** 처음 불러오기: [start, end) 중 최근 limit 봉 */
  async function load() {
    const gen = ++page.gen;
    Object.assign(page, {
      symbol: symbolSelect.value, interval: intervalSelect.value,
      floor: startInput.value || null, hasMore: false, loading: true, total: 0,
    });
    loadBtn.disabled = true;
    say('불러오는 중…');
    try {
      const t0 = performance.now();
      const r = await fetchKlines({ symbol: page.symbol, interval: page.interval, start: page.floor, end: endInput.value });
      if (gen !== page.gen) return;                       // 그 사이 다른 조회가 시작됨
      chart.setCandles(r.candles);
      page.total = r.candles.length;
      page.hasMore = r.meta.has_more;
      showMeta(r.meta, Math.round(performance.now() - t0));
      say(r.candles.length ? '' : '해당 구간에 데이터가 없습니다', !r.candles.length);
    } catch (err) {
      say(`오류: ${err.message}`, true);
    } finally {
      if (gen === page.gen) { page.loading = false; loadBtn.disabled = false; }
    }
  }

  /** 왼쪽 끝에 닿았을 때: 현재 첫 봉 이전 구간을 받아 앞에 붙인다 */
  async function loadOlder() {
    if (page.loading || !page.hasMore || !chart.candles.length) return;
    const gen = page.gen;
    page.loading = true;
    say('이전 구간 불러오는 중…');
    try {
      const firstTime = chart.candles[0].time;
      const end = new Date(firstTime * 1000).toISOString();
      const r = await fetchKlines({ symbol: page.symbol, interval: page.interval, start: page.floor, end });
      if (gen !== page.gen) return;
      const added = chart.prependCandles(r.candles);
      page.total += added;
      page.hasMore = r.meta.has_more && added > 0;
      showMeta(r.meta, null);
      say('');
    } catch (err) {
      say(`오류: ${err.message}`, true);
    } finally {
      if (gen === page.gen) page.loading = false;
    }
  }

  // 보이는 범위의 왼쪽 끝이 50봉 안쪽으로 들어오면 이전 구간을 받는다
  chart.onVisibleRangeChange((range) => {
    if (range && range.from < 50) loadOlder();
  });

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
