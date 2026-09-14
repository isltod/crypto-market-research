/**
 * 뷰어 진입점 — datalake 캔들을 원하는 해상도로 보고, artifacts/ 의 실험 run 을 겹친다.
 * run 을 고르면 종목·해상도·기간이 meta 에서 정해진다 (run 이 조회 조건을 지배한다).
 */
document.addEventListener('DOMContentLoaded', () => {
  const $ = (id) => document.getElementById(id);
  const symbolSelect = $('symbolSelect');
  const intervalSelect = $('intervalSelect');
  const startInput = $('startInput');
  const endInput = $('endInput');
  const loadBtn = $('loadBtn');
  const runSelect = $('runSelect');
  const hint = $('hint');
  const statusBadge = $('statusBadge');

  const INTERVALS = ['1m', '5m', '15m', '30m', '1h', '4h', '1d'];
  const MINUTES = { '1m': 1, '5m': 5, '15m': 15, '30m': 30, '1h': 60, '4h': 240, '1d': 1440 };
  const DEFAULT_SPAN_DAYS = { '1m': 3, '5m': 14, '15m': 45, '30m': 90, '1h': 180, '4h': 365 * 2, '1d': 365 * 6 };
  const NATIVE_LABEL = { '1m': '1분봉 원천', '5m': '5분봉 원천', '15m': '15분봉 원천', '30m': '30분봉 원천', '1h': '1시간봉 원천', '4h': '4시간봉 원천', '1d': '일봉 원천' };

  const chart = new ChartManager('chartContainer', 'equityContainer');
  let symbols = new Map();
  let runs = [];
  window.viewer = { chart, page: null, run: null }; // 콘솔 디버깅용
  const TF_NAME = { 1: '1m', 5: '5m', 15: '15m', 30: '30m', 60: '1h', 240: '4h', 1440: '1d' };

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

  // ── 2. 캔들 — 창(window) 방식 ─────────────────────────────────────────────
  // 버퍼는 보이는 범위 주변 WINDOW_MAX 봉만 유지한다. 양쪽 끝에 닿으면 PAGE 봉을 이어 받고,
  // 반대쪽을 버린다. 1분봉으로 몇 년을 훑어도 메모리와 setData 비용이 일정하다.
  const PAGE = 5000;
  const WINDOW_MAX = 15000;
  const EDGE = 50;                                   // 이 봉 수 안쪽에 들어오면 다음 페이지
  const page = window.viewer.page = {
    symbol: null, interval: null, floor: null, ceiling: null,
    hasOlder: false, hasNewer: false, loading: false, gen: 0,
  };

  async function fetchKlines({ symbol, interval, start, end, dir }) {
    const q = new URLSearchParams({ symbol, interval, limit: PAGE, dir });
    if (start) q.set('start', start);
    if (end) q.set('end', end);
    const r = await fetch(`/api/klines?${q}`).then((x) => x.json());
    if (!r.success) throw new Error(r.error);
    return r;
  }

  function showMeta(meta, ms) {
    if (window.viewer.run) showRunMeta();
    const src = meta.resampled ? `${meta.interval} ← ${meta.native}` : meta.interval;
    const buf = chart.candles;
    const span = buf.length ? `${toDate(buf[0].time)} ~ ${toDate(buf[buf.length - 1].time)}` : '—';
    const older = page.hasOlder ? '<span title="왼쪽으로 더 있음">◀</span> ' : '';
    const newer = page.hasNewer ? ' <span title="오른쪽으로 더 있음">▶</span>' : '';
    $('chartMeta').innerHTML =
      `<span class="kv"><b>${meta.symbol}</b> ${src}</span>` +
      `<span class="kv">${older}${span}${newer}</span>` +
      `<span class="kv">버퍼 <b>${buf.length.toLocaleString()}</b></span>` +
      (ms != null ? `<span class="kv"><b>${ms}</b>ms</span>` : '');
  }

  // ── 1-1. 실험 run — artifacts/{strategy}/{run_id} ─────────────────────────
  async function loadRuns() {
    const r = await fetch('/api/runs').then((x) => x.json());
    if (!r.success) throw new Error(r.error);
    runs = r.data;
    runSelect.innerHTML = '<option value="">실험 run 없음</option>' + runs.map((x) =>
      `<option value="${x.strategy}/${x.run_id}">${x.strategy}/${x.run_id} · ${x.n_trades ?? '?'}건</option>`).join('');
  }

  function showRunMeta() {
    const run = window.viewer.run;
    const s = chart.overlayStats();
    $('runMeta').innerHTML = run
      ? `<span class="kv"><b>${run.run_id}</b> ${run.meta.symbol} ${TF_NAME[run.meta.tf_min] || run.meta.tf_min + 'm'}` +
        ` · ${run.meta.period?.train_start?.slice(0, 10)}~${run.meta.period?.train_end?.slice(0, 10)}</span>` +
        `<span class="kv">버퍼 내 마커 <b>${s.markers}</b> · 국면 봉 <b>${s.regime}</b></span>`
      : '';
  }

  /** run 선택 → meta 로 조회 조건을 맞추고 캔들을 다시 받은 뒤 오버레이 */
  async function selectRun(key) {
    if (!key) {
      window.viewer.run = null;
      chart.setOverlay(null);
      $('equityContainer').hidden = true;
      showRunMeta();
      return;
    }
    const [strategy, runId] = key.split('/');
    say('run 불러오는 중…');
    const r = await fetch(`/api/runs/${strategy}/${runId}`).then((x) => x.json());
    if (!r.success) throw new Error(r.error);
    const run = r.data;
    window.viewer.run = run;

    const m = run.meta;
    if (m.symbol && symbols.has(m.symbol)) { symbolSelect.value = m.symbol; refreshIntervals(m.symbol); }
    if (TF_NAME[m.tf_min] && [...intervalSelect.options].some((o) => o.value === TF_NAME[m.tf_min])) {
      intervalSelect.value = TF_NAME[m.tf_min];
    }
    if (m.period?.train_start) startInput.value = m.period.train_start.slice(0, 10);
    if (m.period?.train_end) {
      // 끝은 미포함이므로 하루 더한다
      const endSec = Math.floor(new Date(m.period.train_end.slice(0, 10)).getTime() / 1000) + 86400;
      endInput.value = toDate(endSec);
    }
    $('equityContainer').hidden = !run.equity || !run.equity.length;
    chart.setOverlay({ tfMin: m.tf_min, markers: run.markers || [], trades: run.trades || [], equity: run.equity || [] });
    await loadFresh('start');
    showRunMeta();
  }

  /** 버퍼 교체. anchor='end' 면 천장에서 뒤로, 'start' 면 바닥에서 앞으로 */
  async function loadFresh(anchor) {
    const gen = ++page.gen;
    Object.assign(page, {
      symbol: symbolSelect.value, interval: intervalSelect.value,
      floor: startInput.value || null, ceiling: endInput.value || null,
      hasOlder: false, hasNewer: false, loading: true,
    });
    loadBtn.disabled = true;
    say('불러오는 중…');
    try {
      const t0 = performance.now();
      const dir = anchor === 'start' ? 'forward' : 'back';
      const r = await fetchKlines({ symbol: page.symbol, interval: page.interval, start: page.floor, end: page.ceiling, dir });
      if (gen !== page.gen) return;
      chart.setCandles(r.candles, { view: anchor });
      if (anchor === 'start') { page.hasNewer = r.meta.has_more; page.hasOlder = false; }
      else { page.hasOlder = r.meta.has_more; page.hasNewer = false; }
      showMeta(r.meta, Math.round(performance.now() - t0));
      say(r.candles.length ? '' : '해당 구간에 데이터가 없습니다', !r.candles.length);
    } catch (err) {
      say(`오류: ${err.message}`, true);
    } finally {
      if (gen === page.gen) { page.loading = false; loadBtn.disabled = false; }
    }
  }
  const load = () => loadFresh('end');

  /** 왼쪽 끝: 첫 봉 이전 PAGE 봉을 받아 앞에 붙이고, 넘치면 오른쪽을 버린다 */
  async function loadOlder() {
    if (page.loading || !page.hasOlder || !chart.candles.length) return;
    const gen = page.gen;
    page.loading = true;
    try {
      const end = new Date(chart.candles[0].time * 1000).toISOString();
      const r = await fetchKlines({ symbol: page.symbol, interval: page.interval, start: page.floor, end, dir: 'back' });
      if (gen !== page.gen) return;
      const { added, dropped } = chart.prependCandles(r.candles, { max: WINDOW_MAX });
      page.hasOlder = r.meta.has_more && added > 0;
      if (dropped) page.hasNewer = true;
      showMeta(r.meta, null);
    } catch (err) {
      say(`오류: ${err.message}`, true);
    } finally {
      if (gen === page.gen) page.loading = false;
    }
  }

  /** 오른쪽 끝: 마지막 봉 이후 PAGE 봉을 받아 뒤에 붙이고, 넘치면 왼쪽을 버린다 */
  async function loadNewer() {
    if (page.loading || !page.hasNewer || !chart.candles.length) return;
    const gen = page.gen;
    page.loading = true;
    try {
      const last = chart.candles[chart.candles.length - 1].time;
      const start = new Date((last + MINUTES[page.interval] * 60) * 1000).toISOString();
      const r = await fetchKlines({ symbol: page.symbol, interval: page.interval, start, end: page.ceiling, dir: 'forward' });
      if (gen !== page.gen) return;
      const { added, dropped } = chart.appendCandles(r.candles, { max: WINDOW_MAX });
      page.hasNewer = r.meta.has_more && added > 0;
      if (dropped) page.hasOlder = true;
      showMeta(r.meta, null);
    } catch (err) {
      say(`오류: ${err.message}`, true);
    } finally {
      if (gen === page.gen) page.loading = false;
    }
  }

  /** 요청 범위의 처음/끝으로. 버퍼에 없으면 새로 받는다 */
  function jump(edge) {
    if (edge === 'start') { if (page.hasOlder) loadFresh('start'); else chart.viewEdge('start'); }
    else { if (page.hasNewer) loadFresh('end'); else chart.viewEdge('end'); }
  }

  chart.onVisibleRangeChange((range) => {
    if (!range) return;
    if (range.from < EDGE) loadOlder();
    else if (range.to > chart.candles.length - EDGE) loadNewer();
  });

  // ── 2-1. 키보드 ────────────────────────────────────────────────────────────
  //   ← →              보이는 폭의 10% 이동
  //   Ctrl + ← →        한 화면(보이는 폭) 이동
  //   Ctrl+Shift + ← →  요청 범위의 처음 / 끝
  document.addEventListener('keydown', (e) => {
    if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return;
    const tag = document.activeElement && document.activeElement.tagName;
    if (tag === 'INPUT' || tag === 'SELECT' || tag === 'TEXTAREA') return;
    e.preventDefault();
    const dir = e.key === 'ArrowLeft' ? -1 : 1;
    if (e.ctrlKey && e.shiftKey) return jump(dir < 0 ? 'start' : 'end');
    const w = chart.visibleBars();
    chart.shiftView(dir * (e.ctrlKey ? w : Math.max(1, Math.round(w * 0.1))));
  });

  // ── 3. 이벤트 ─────────────────────────────────────────────────────────────
  symbolSelect.addEventListener('change', async () => {
    refreshIntervals(symbolSelect.value);
    await resetRange(symbolSelect.value);
    await load();
  });
  intervalSelect.addEventListener('change', () => {
    // run 이 올라와 있으면 기간은 run 의 것 — 해상도만 바꿔 정렬을 검증하는 흐름
    if (window.viewer.run) return loadFresh('start');
    const endSec = Math.floor(new Date(endInput.value).getTime() / 1000);
    if (endSec) startInput.value = toDate(endSec - (DEFAULT_SPAN_DAYS[intervalSelect.value] || 180) * 86400);
    load();
  });
  loadBtn.addEventListener('click', load);
  runSelect.addEventListener('change', () => selectRun(runSelect.value).catch((err) => say(`오류: ${err.message}`, true)));
  document.querySelectorAll('.chip.layer').forEach((chip) => {
    chip.classList.add('on');
    chip.addEventListener('click', () => {
      const on = !chip.classList.contains('on');
      chip.classList.toggle('on', on);
      chip.classList.toggle('off', !on);
      chart.setLayer(chip.dataset.layer, on);
      if (chip.dataset.layer === 'equity') $('equityContainer').hidden = !on || !window.viewer.run?.equity?.length;
      showRunMeta();
    });
  });
  $('utcToggle').addEventListener('change', (e) => chart.setUtc(e.target.checked));
  [startInput, endInput].forEach((el) => el.addEventListener('keydown', (e) => { if (e.key === 'Enter') load(); }));

  // ── 4. 초기화 ─────────────────────────────────────────────────────────────
  (async () => {
    try {
      await loadSymbols();
      await loadRuns();
      refreshIntervals(symbolSelect.value);
      await resetRange(symbolSelect.value);
      await load();
    } catch (err) {
      statusBadge.textContent = '연결 실패';
      say(`초기화 실패: ${err.message}`, true);
    }
  })();
});
