/**
 * 뷰어 진입점 — datalake 캔들을 원하는 해상도로 보고, artifacts/ 의 실험 run 을 겹친다.
 * run 을 고르면 종목·해상도·기간이 meta 에서 정해진다 (run 이 조회 조건을 지배한다).
 *
 * kind=node_sets run (extreme_breakout): 노드 집합(A~G 또는 전체)을 골라 보고, 그 집합의 버스트 시작 노드를 n/p 로 옮겨 다닌다.
 * 국면 판정(검출기 리본·동의 배경·오라클) 은 2026-09-25 에 제거했다.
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

  // 처음 열 때 올리는 run — 지금 진행 중인 작업이 기본이다 (없으면 캔들만)
  const DEFAULT_RUN = 'extreme_breakout/btcusdt_1m_nodes_train';   // 현재 Train (AGENTS.md §9). 구 Train 은 btcusdt_1m_nodes
  // 버스트 시작으로 점프할 때의 화면: 커서를 왼쪽 20% 에 두고(뒤에 무슨 일이 있었는지 보는 게 목적) JUMP_BARS 봉만 보이게 확대
  const CURSOR_FRAC = 0.2;
  const JUMP_BARS = 240;
  // , / . 이동 폭 — 화면 마지막 시간 기준. 조합키 없으면 1봉, Shift 15분, Alt 60분
  const STEP_MIN = { shift: 15, alt: 60 };
  const INTERVALS = ['1m', '5m', '15m', '30m', '1h', '4h', '1d'];
  const MINUTES = { '1m': 1, '5m': 5, '15m': 15, '30m': 30, '1h': 60, '4h': 240, '1d': 1440 };
  const DEFAULT_SPAN_DAYS = { '1m': 3, '5m': 14, '15m': 45, '30m': 90, '1h': 180, '4h': 365 * 2, '1d': 365 * 6 };
  const NATIVE_LABEL = { '1m': '1분봉 원천', '5m': '5분봉 원천', '15m': '15분봉 원천', '30m': '30분봉 원천', '1h': '1시간봉 원천', '4h': '4시간봉 원천', '1d': '일봉 원천' };

  const chart = new ChartManager('chartContainer', 'equityContainer');
  let symbols = new Map();
  let runs = [];
  window.viewer = { chart, page: null, run: null, jumps: [] }; // 콘솔 디버깅용
  const isNodeSets = () => window.viewer.run?.meta?.kind === 'node_sets';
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


  // ── 1-2. node_sets: 이동 지점(버스트 시작 노드) 목록 · 커서 ────────────────
  //   n / p 가 옮겨 다니는 곳 = 지금 고른 노드 집합의 버스트 첫 노드 (burst_first). 실시간에 아는 사건이다.
  const jumpFilter = { dir: '' };
  const BURST_GAP = 15 * 60;            // 버스트 = 같은 방향 & 간격 ≤ 15분 (fork6 common.bursts)
  function rebuildJumps() {
    const run = window.viewer.run;
    if (!run || !isNodeSets()) { window.viewer.jumps = []; return; }
    const f = jumpFilter;
    const nodes = (run.markers || []).filter((m) => m.type === 'node' && chart.inNodeSet(m)).sort((a, b) => a.time - b.time);
    // A·C·D·F 는 B 행을 tier 로 걸러낸 것이라 내보낸 burst_first(=B 기준) 를 그대로 쓸 수 없다.
    // 고른 집합의 노드 열에서 버스트 첫 노드를 다시 센다. 전체 보기는 정의가 섞이므로 내보낸 값을 쓴다.
    const single = chart.nodeSet !== 'ALL';
    const out = [];
    let prev = null;
    for (const m of nodes) {
      const first = single ? (!prev || m.dir !== prev.dir || m.time - prev.time > BURST_GAP) : m.burst_first === 1;
      if (first && (!f.dir || m.dir === Number(f.dir))) out.push(m.time);
      prev = m;
    }
    window.viewer.jumps = [...new Set(out)].sort((a, b) => a - b);
    $('jumpCount').textContent = `${window.viewer.jumps.length.toLocaleString()}곳`;
  }

  /** 커서를 time 으로 옮기고 화면 CURSOR_FRAC 지점에 둔다. 버퍼 밖이면 그 주변을 새로 받는다 */
  async function gotoTime(time, reload = false) {
    const i = reload ? -1 : chart.indexOf(time);
    if (i >= 0) { chart.setCursor(time); chart.centerOn(i, CURSOR_FRAC, JUMP_BARS); showCursor(); return; }
    // 버퍼 밖 — time 이 페이지 가운데 오도록 앞에서부터 받는다
    const step = MINUTES[page.interval] * 60;
    const start = new Date((time - Math.round(PAGE * 0.5) * step) * 1000).toISOString();   // 커서를 페이지 가운데 두고 받는다
    await loadFresh('start', { start, cursor: time });
  }

  /** , / . — 화면 마지막 시간을 기준으로 앞뒤로 민다 (커서와 무관).
   *  minutes 를 주면 그만큼(현재 해상도의 봉 수로 환산), 없으면 1봉. 오른쪽 끝에 닿으면 이어 받는다 */
  function stepView(dir, minutes) {
    if (!chart.candles.length) return;
    const bars = minutes ? Math.max(1, Math.round(minutes / MINUTES[page.interval])) : 1;
    chart.shiftView(dir * bars);
    showEdge();                       // frontier 는 즉시 바뀐다 (화면 범위는 다음 프레임)
    // 이어 받기는 onVisibleRangeChange 가 맡는다. 여기서 직접 부르면
    // 아직 적용되지 않은(다음 프레임에 반영되는) 범위를 읽어 한 페이지씩 튄다 (2026-09-25)
    if (chart.frontier >= chart.candles.length - EDGE) loadNewer();
  }

  /** 화면 오른쪽 끝(여백 제외) 봉 시각을 상태줄에 */
  function showEdge() {
    const c = chart.candles;
    if (!isNodeSets() || !c.length || chart.frontier == null) { $('cursorLine').innerHTML = ''; return; }
    $('cursorLine').innerHTML = `화면 끝 ${describeBar(c[chart.frontier].time)}`;
  }

  function nextJump(dir) {
    const list = window.viewer.jumps;
    if (!list.length) return say('필터에 맞는 버스트 시작이 없다', true);
    const cur = chart.cursor ?? (chart.candles.length ? chart.candles[Math.round(chart.visibleBars() / 2)]?.time : null) ?? 0;
    let idx;
    if (dir > 0) { idx = list.findIndex((t) => t > cur); if (idx < 0) return say('마지막 버스트 시작이다'); }
    else { idx = list.length - 1 - [...list].reverse().findIndex((t) => t < cur); if (idx >= list.length) return say('첫 버스트 시작이다'); }
    say('');
    gotoTime(list[idx]).catch((err) => say(`오류: ${err.message}`, true));
  }

  const fmtT = (sec) => new Date(sec * 1000).toISOString().slice(0, 16).replace('T', ' ');
  const SET_NAME = { A: 'A', B: 'B', C: 'C', D: 'D', E: 'E', F: 'F', G: 'G' };
  function describeBar(time) {
    const ms = chart.markersAt(time);
    const parts = [`<b>${fmtT(time)}</b>`];
    if (ms.length) {
      const nodes = ms.filter((m) => m.type === 'node').map((m) => (m.def === 'B' ? `${m.tier}${m.band ? 'ᵇ' : ''}` : m.def) + (m.dir > 0 ? '↑' : '↓') + (m.burst_first ? '·시작' : ''));
      if (nodes.length) parts.push(`노드 <b>${nodes.join(' ')}</b>`);
      const ext = ms.filter((m) => m.type === 'extreme').map((m) => `${m.def} ${m.label === 'mfe' ? '순방향' : '역방향'} 극점 ${m.pct > 0 ? '+' : ''}${Number(m.pct).toFixed(2)}%`);
      if (ext.length) parts.push(`<b>${ext.join(' · ')}</b>`);
    }
    return parts.join(' · ');
  }
  function showCursor() {
    $('hoverLine').innerHTML = chart.cursor != null ? `커서 ${describeBar(chart.cursor)}` : '';
  }
  chart.onCrosshair((time) => {
    if (!isNodeSets()) return;
    if (time != null) $('hoverLine').innerHTML = describeBar(time);
    else showCursor();
  });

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
    if (!run) { $('runMeta').innerHTML = ''; return; }
    const head = `<span class="kv"><b>${run.run_id}</b> ${run.meta.symbol} ${TF_NAME[run.meta.tf_min] || run.meta.tf_min + 'm'}` +
        ` · ${run.meta.period?.train_start?.slice(0, 10)}~${run.meta.period?.train_end?.slice(0, 10)}</span>`;
    $('runMeta').innerHTML = isNodeSets()
      ? head + `<span class="kv">${chart.nodeSet === 'ALL' ? '전체' : chart.nodeSet} · 버퍼 내 마커 <b>${s.markers}</b></span>`
      : head + `<span class="kv">버퍼 내 마커 <b>${s.markers}</b> · 국면 봉 <b>${s.regime}</b></span>`;
  }

  /** run 선택 → meta 로 조회 조건을 맞추고 캔들을 다시 받은 뒤 오버레이 */
  async function selectRun(key) {
    if (!key) {
      window.viewer.run = null;
      document.body.classList.remove('node-sets');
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
    document.body.classList.toggle('node-sets', run.meta.kind === 'node_sets');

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
    if (m.kind === 'node_sets') {
      chart.setOverlay({ kind: 'node_sets', markers: run.markers || [], channel: run.channel || [] });
      rebuildJumps();
    } else {
      chart.setOverlay({ tfMin: m.tf_min, markers: run.markers || [], trades: run.trades || [], equity: run.equity || [] });
    }
    await loadFresh('start');
    showRunMeta();
  }

  /** 버퍼 교체. anchor='end' 면 천장에서 뒤로, 'start' 면 바닥에서 앞으로.
   *  opts.start: 바닥 대신 이 시각부터 (결정 지점 점프). opts.cursor: 받은 뒤 커서를 여기에 두고 70% 지점에 */
  async function loadFresh(anchor, opts = {}) {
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
      const from = opts.start && (!page.floor || new Date(opts.start) > new Date(page.floor)) ? opts.start : page.floor;
      const r = await fetchKlines({ symbol: page.symbol, interval: page.interval, start: from, end: page.ceiling, dir });
      if (gen !== page.gen) return;
      // 커서 점프면 커서를 먼저 두고(캔들 색) 그 봉이 화면 70% 에 오게 받는다
      const ci = opts.cursor != null ? r.candles.findIndex((k) => k.time === opts.cursor) : -1;
      if (ci >= 0) chart.cursor = opts.cursor;
      chart.setCandles(r.candles, ci >= 0 ? { view: 'index', index: ci, frac: CURSOR_FRAC, showLast: JUMP_BARS } : { view: anchor });
      if (anchor === 'start') { page.hasNewer = r.meta.has_more; page.hasOlder = from !== page.floor; }
      else { page.hasOlder = r.meta.has_more; page.hasNewer = false; }
      if (opts.cursor != null) showCursor();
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
    if (isNodeSets()) showEdge();
  });

  // ── 2-1. 키보드 ────────────────────────────────────────────────────────────
  //   ← →              보이는 폭의 10% 이동
  //   Ctrl + ← →        한 화면(보이는 폭) 이동
  //   Ctrl+Shift + ← →  요청 범위의 처음 / 끝
  //   node_sets:  n / p  다음 / 이전 버스트 시작
  //               , / .  화면을 1봉 뒤/앞으로   Shift 15분   Alt 60분      Esc 커서 해제
  //               c 채널   x 극점   m 노드 마커   (레이어 칩과 같다)
  const LAYER_KEYS = { c: 'channel', x: 'extremes', m: 'markers' };
  const help = $('helpPanel');
  const toggleHelp = (on) => { help.hidden = on == null ? !help.hidden : !on; };
  $('helpBtn').addEventListener('click', () => toggleHelp());
  $('helpClose').addEventListener('click', () => toggleHelp(false));
  document.addEventListener('keydown', (e) => {
    const tag = document.activeElement && document.activeElement.tagName;
    if (tag === 'INPUT' || tag === 'SELECT' || tag === 'TEXTAREA') return;
    if (!e.ctrlKey && !e.altKey && !e.metaKey && (e.key === 'h' || e.key === 'H' || e.key === '?')) { e.preventDefault(); return toggleHelp(); }
    if (e.key === 'Escape' && !help.hidden) return toggleHelp(false);
    if (isNodeSets() && !e.ctrlKey && !e.metaKey) {
      const k = e.key.toLowerCase();
      if (k === 'n' || k === 'p') { e.preventDefault(); return nextJump(k === 'n' ? 1 : -1); }
      if (e.key === '.' || e.key === '>' || e.key === ',' || e.key === '<') {
        e.preventDefault();
        if (page.loading) return;
        const dir = (e.key === '.' || e.key === '>') ? 1 : -1;
        const min = e.shiftKey ? STEP_MIN.shift : (e.altKey ? STEP_MIN.alt : 0);
        return stepView(dir, min);
      }
      if (e.key === 'Escape') { chart.setCursor(null); showCursor(); return; }
      if (k in LAYER_KEYS && !e.shiftKey) { e.preventDefault(); return toggleChip(LAYER_KEYS[k]); }
    }
    if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return;
    e.preventDefault();
    if (page.loading) return;                     // 이어 받는 중(≈150ms)에는 키 이동을 무시 — 받는 동안 화면이 계속 나가면 도착 뒤 위치가 달라 보인다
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
    if (isNodeSets() && chart.cursor != null) {
      // 커서가 있으면 새 해상도의 봉으로 내림해 그 자리를 다시 받는다
      page.interval = intervalSelect.value;
      const step = MINUTES[page.interval] * 60;
      return gotoTime(Math.floor(chart.cursor / step) * step, true).catch((err) => say(`오류: ${err.message}`, true));
    }
    if (window.viewer.run) return loadFresh('start');
    const endSec = Math.floor(new Date(endInput.value).getTime() / 1000);
    if (endSec) startInput.value = toDate(endSec - (DEFAULT_SPAN_DAYS[intervalSelect.value] || 180) * 86400);
    load();
  });
  loadBtn.addEventListener('click', load);
  runSelect.addEventListener('change', () => selectRun(runSelect.value).catch((err) => say(`오류: ${err.message}`, true)));
  function setChip(chip, on) {
    chip.classList.toggle('on', on);
    chip.classList.toggle('off', !on);
    chart.setLayer(chip.dataset.layer, on);
    if (chip.dataset.layer === 'equity') $('equityContainer').hidden = !on || !window.viewer.run?.equity?.length;
    showRunMeta();
  }
  function toggleChip(layer) {
    const chip = document.querySelector(`.chip.layer[data-layer="${layer}"]`);
    if (chip) setChip(chip, !chip.classList.contains('on'));
  }
  document.querySelectorAll('.chip.layer').forEach((chip) => {
    const on = chart.layers[chip.dataset.layer] !== false;
    chip.classList.toggle('on', on);
    chip.classList.toggle('off', !on);
    chip.addEventListener('click', () => setChip(chip, !chip.classList.contains('on')));
  });
  // 결정 지점 필터
  $('nodeSet').addEventListener('change', (e) => {
    chart.setNodeSet(e.target.value);
    rebuildJumps();
    showRunMeta();
    e.target.blur();
  });
  $('jfDir').addEventListener('change', (e) => { jumpFilter.dir = e.target.value; rebuildJumps(); e.target.blur(); });
  $('prevJump').addEventListener('click', () => nextJump(-1));
  $('nextJump').addEventListener('click', () => nextJump(1));
  $('utcToggle').addEventListener('change', (e) => chart.setUtc(e.target.checked));
  [startInput, endInput].forEach((el) => el.addEventListener('keydown', (e) => { if (e.key === 'Enter') load(); }));

  // ── 4. 초기화 ─────────────────────────────────────────────────────────────
  (async () => {
    try {
      await loadSymbols();
      await loadRuns();
      refreshIntervals(symbolSelect.value);
      await resetRange(symbolSelect.value);
      // 새로 고침하면 언제나 데이터 처음(요청 범위의 시작)에서 시작한다
      if (runs.some((r) => `${r.strategy}/${r.run_id}` === DEFAULT_RUN)) {
        runSelect.value = DEFAULT_RUN;
        await selectRun(DEFAULT_RUN);
      } else await load();
    } catch (err) {
      statusBadge.textContent = '연결 실패';
      say(`초기화 실패: ${err.message}`, true);
    }
  })();
});
