/**
 * TradingView Lightweight Charts 차트 제어 전용 모듈
 *
 * 캔들 버퍼(창 방식) 위에 실험 산출물(artifacts/ §7-2)을 겹친다.
 *   마커      markers.csv  L/S/X 화살표. 텍스트 = 진입가
 *   국면 배경 trades.csv   side 구간을 배경색으로 (상수값 히스토그램 — LWC 에 배경 밴드가 없다)
 *   자산곡선  equity.csv   하단 별도 차트, 시간축 동기화
 *
 * 스냅 규칙 — 규약의 time 은 봉 시가 시각이고 체결은 그 봉 종가다.
 *   앵커 = 체결 시각 = time + tf_min·60.  표시 봉 = 체결 시각 − 1초 를 담는 버퍼 봉.
 *   5m 뷰면 그 봉, 1m 뷰면 5m 버킷의 마지막 1m 봉(체결 봉), 1h 뷰면 담고 있는 1h 봉.
 *   라이브러리의 암묵 스냅에 맡기지 않는다.
 *
 * kind=node_sets (extreme_breakout, 2026-09-21) — 거래가 아니라 사건·상태를 겹친다.
 *   계층 마커  markers.csv type=node   글자만(도형 없음). B 노드는 숫자 1~4 = 동의한 정의 수(4 = D·A·C·B 넷 다, 가장 드물고 강함), G 는 'G', E 는 'E'.
 *                                      롱은 봉 아래 하늘색, 숏은 봉 위 노란색, 밴드 자격은 색 농도. 1m 뷰는 노드마다, 그 위는 봉당 하나(최대 계층 + 개수).
 *   극점       markers.csv type=extreme 세그먼트(첫 노드 → 반대 신호 봉)의 순방향 극점 '+1.2'(흰색) / 역방향 극점 '−0.4'(회색), 진입 대비 %. G 는 'G' 접두.
 *   채널       channel.csv             화면 오른쪽 끝 봉 시각의 시간 블록 파라미터로 직전 24h 위에 고·저 OLS 회귀선(실선) 과 ±σ 밴드(점선).
 *   커서       setCursor               n/p 점프가 놓는 기준 시각. 흰 줄로 표시.
 *
 * 노드 집합 선택 (setNodeSet, 2026-09-25): 'ALL' 이면 B 계층 숫자 1~4 + G + E 를 한 번에.
 *   A~G 하나를 고르면 그 정의만 ▲▼ 기호로. D⊂A⊂C⊂B 중첩이라 A·C·D·F 는 B 행의 tier·band 로 갈라낸다.
 *
 * 국면 판정(검출기 리본·동의 배경·오라클) 은 2026-09-25 에 제거했다.
 */
class ChartManager {
  constructor(containerId, equityContainerId) {
    this.container = document.getElementById(containerId);
    this.equityContainer = equityContainerId ? document.getElementById(equityContainerId) : null;
    this.chart = null;
    this.candlestickSeries = null;
    this.volumeSeries = null;
    this.regimeSeries = null;
    this.equityChart = null;
    this.equitySeries = null;
    this.drawdownSeries = null;
    this.candles = [];
    this._muted = false;
    this.utc = true;                       // 표시 시간대. artifacts·datalake 는 UTC 다
    this.overlay = null;                   // { tfMin, markers, trades, equity } 또는 { kind:'node_sets', ... }
    this.layers = { markers: true, regime: true, equity: true, extremes: true, channel: true };
    this.nodeSet = 'ALL';                  // 'ALL' 또는 'A'~'G'
    this.frontier = null;                  // 그려 둘 마지막 봉의 버퍼 인덱스. 그 뒤는 비워 여백을 만든다 (null = 전부)
    this.cursor = null;                    // node_sets: 기준 시각 (epoch 초, 봉 시가)
    this.channelSeries = [];               // [상0, 하0, 상1, 하1]
    this._crosshairCb = null;
    this.initChart();
  }

  // node_sets 상수 — B 행의 tier(동의한 정의 수)·band 로 A·C·D·F 를 갈라낸다 (D⊂A⊂C⊂B 실측 100% 중첩)
  static get NODE_SETS() {
    return {
      ALL: { label: '전체' },
      A: { label: 'A 1.0%/3.0x/ER.50', tier: 3 },
      B: { label: 'B 0.5%/2.0x/ER.40', tier: 1 },
      C: { label: 'C 0.7%/2.5x/ER.45', tier: 2 },
      D: { label: 'D 1.4%/3.7x/ER.60', tier: 4 },
      E: { label: 'E 밴드 2 전이', def: 'E' },
      F: { label: 'F = C ∧ 밴드', tier: 2, band: true },
      G: { label: 'G 1m 폭발 ∧ 밴드', def: 'G' },
    };
  }
  /** 화면 오른쪽에 비워 두는 폭 (보이는 봉 수의 비율). 마지막 봉이 가격축에 붙지 않게 한다 */
  static get RIGHT_MARGIN() { return 0.05; }
  // 캔들 가격축 여백 (리본을 없앴으므로 node_sets 도 기본과 같다)
  static get CANDLE_MARGINS() { return { default: { top: 0.15, bottom: 0.12 }, node_sets: { top: 0.1, bottom: 0.18 } }; }
  static get VOLUME_TOP() { return { default: 0.8, node_sets: 0.84 }; }

  /** 시각 포맷 — utc 플래그에 따라 UTC / 로컬 */
  _fmt(timestamp, withDate = true) {
    const d = new Date(timestamp * 1000);
    const pad = (n) => String(n).padStart(2, '0');
    const g = this.utc
      ? { y: d.getUTCFullYear(), mo: d.getUTCMonth() + 1, d: d.getUTCDate(), h: d.getUTCHours(), mi: d.getUTCMinutes() }
      : { y: d.getFullYear(), mo: d.getMonth() + 1, d: d.getDate(), h: d.getHours(), mi: d.getMinutes() };
    return withDate
      ? `${g.y}-${pad(g.mo)}-${pad(g.d)} ${pad(g.h)}:${pad(g.mi)}`
      : `${pad(g.mo)}/${pad(g.d)} ${pad(g.h)}:${pad(g.mi)}`;
  }

  setUtc(on) {
    this.utc = !!on;
    // 포맷터는 this 를 닫아 두었으므로 다시 그리기만 하면 된다
    if (this.chart) this.chart.applyOptions({});
    if (this.equityChart) this.equityChart.applyOptions({});
  }

  /**
   * 차트 인스턴스 및 시리즈 초기화
   */
  initChart() {
    if (!this.container || typeof LightweightCharts === 'undefined') {
      console.warn('LightweightCharts 라이브러리가 로드되지 않았거나 컨테이너가 없습니다.');
      return;
    }

    // 기존 차트 제거
    this.container.innerHTML = '';

    // 차트 생성 (다크 테마 및 로컬 타임존 포맷터 적용)
    // 컨테이너가 남는 화면 전부를 차지하므로 높이도 컨테이너에서 가져온다
    this.chart = LightweightCharts.createChart(this.container, {
      width: this.container.clientWidth,
      height: this.container.clientHeight,
      layout: {
        background: { color: '#131722' },
        textColor: '#d1d4dc',
      },
      grid: {
        vertLines: { color: '#1f293d' },
        horzLines: { color: '#1f293d' },
      },
      crosshair: {
        mode: LightweightCharts.CrosshairMode.Normal,
      },
      localization: {
        dateFormat: 'yyyy-MM-dd',
        // 십자선 툴팁 — 기본 UTC (artifacts 와 대조하기 위해). setUtc(false) 면 로컬
        timeFormatter: (timestamp) => this._fmt(timestamp, true),
      },
      rightPriceScale: {
        borderColor: '#2b3648',
      },
      timeScale: {
        borderColor: '#2b3648',
        timeVisible: true,
        secondsVisible: false,
        // 마지막 봉과 가격축 사이를 비워 둔다 (보이는 폭의 RIGHT_MARGIN). 봉 수 단위라 확대에 따라 _syncRightOffset 이 다시 맞춘다
        rightOffset: 12,
        tickMarkFormatter: (time) => this._fmt(time, false),
      },
    });

    // 0. 국면 배경 (캔들보다 먼저 추가해야 뒤에 깔린다) — 값 1 의 히스토그램을 전용 스케일(여백 0)에 그려 봉마다 배경색을 칠한다
    this.regimeSeries = this.chart.addHistogramSeries({
      priceScaleId: 'regime',
      priceFormat: { type: 'volume' },
      lastValueVisible: false,
      priceLineVisible: false,
      base: 0,
    });
    this.chart.priceScale('regime').applyOptions({ visible: false, scaleMargins: { top: 0, bottom: 0 } });

    // 1. 캔들스틱 시리즈 추가
    this.candlestickSeries = this.chart.addCandlestickSeries({
      upColor: '#26a69a',
      downColor: '#ef5350',
      borderVisible: false,
      wickUpColor: '#26a69a',
      wickDownColor: '#ef5350',
    });

    // 2. 거래량(Volume) 히스토그램 시리즈 추가 (하단 오버레이)
    this.volumeSeries = this.chart.addHistogramSeries({
      color: '#26a69a',
      priceFormat: {
        type: 'volume',
      },
      priceScaleId: '', // 별도 하단 스케일
    });

    this.volumeSeries.priceScale().applyOptions({
      scaleMargins: {
        top: 0.8, // 거래량이 차트 하단 20% 영역에만 위치하도록 조정
        bottom: 0,
      },
    });

    // 3-1. 채널 — 고점·저점 회귀선(k=0) 실선, 밴드 자격선(k=1 = 회귀선 ± σ) 가는 점선. 순서: 상0, 하0, 상1, 하1
    for (const [color, style] of [['#e2e8f0', 0], ['#e2e8f0', 0], ['#64748b', 2], ['#64748b', 2]]) {
      this.channelSeries.push(this.chart.addLineSeries({
        color, lineWidth: 1, lineStyle: style, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false,
        autoscaleInfoProvider: () => null,        // 채널이 화면 밖으로 나가도 캔들 축을 늘리지 않는다 (급변 뒤 채널이 넓어져 캔들이 납작해졌다)
      }));
    }
    this.chart.subscribeCrosshairMove((param) => {
      if (this._crosshairCb) this._crosshairCb(param && param.time != null ? Number(param.time) : null);
    });
    // 채널은 화면 오른쪽 끝 봉을 따른다 — 범위가 바뀔 때마다 (프레임당 한 번) 다시 그린다
    this.chart.timeScale().subscribeVisibleLogicalRangeChange(() => {
      if (this._muted || this.overlay?.kind !== 'node_sets' || this._channelPending) return;
      this._channelPending = true;
      requestAnimationFrame(() => { this._channelPending = false; this._drawChannel(); });
    });

    // 4. 자산곡선 — 하단 별도 차트. 시간축은 논리 범위로 양방향 동기화한다.
    //    등간격 논리축이라 시간이 성긴 equity 를 그대로 넣으면 캔들과 x 가 어긋난다.
    //    그래서 equity 를 캔들 시각 격자에 계단식으로 펼쳐서 두 차트의 시간 배열을 같게 만든다.
    if (this.equityContainer) {
      this.equityChart = LightweightCharts.createChart(this.equityContainer, {
        width: this.equityContainer.clientWidth,
        height: this.equityContainer.clientHeight,
        layout: { background: { color: '#131722' }, textColor: '#d1d4dc' },
        grid: { vertLines: { color: '#1f293d' }, horzLines: { color: '#1f293d' } },
        crosshair: { mode: LightweightCharts.CrosshairMode.Normal },
        localization: { timeFormatter: (t) => this._fmt(t, true) },
        rightPriceScale: { borderColor: '#2b3648', scaleMargins: { top: 0.1, bottom: 0.1 } },
        timeScale: { borderColor: '#2b3648', timeVisible: true, secondsVisible: false, tickMarkFormatter: (t) => this._fmt(t, false) },
      });
      this.equitySeries = this.equityChart.addLineSeries({
        color: '#4ade80', lineWidth: 2, priceLineVisible: false, lastValueVisible: true,
        priceFormat: { type: 'custom', formatter: (v) => `${v.toFixed(1)}%`, minMove: 0.01 },
      });
      this.drawdownSeries = this.equityChart.addHistogramSeries({
        color: 'rgba(239, 83, 80, 0.6)', priceScaleId: 'dd', priceLineVisible: false, lastValueVisible: false,
        priceFormat: { type: 'custom', formatter: (v) => `${v.toFixed(2)}%`, minMove: 0.01 }, base: 0,
      });
      this.equityChart.priceScale('dd').applyOptions({ visible: false, scaleMargins: { top: 0.7, bottom: 0 } });
      this._syncTimeScales();
    }

    // 창 크기 조절 시 자동 리사이징 (가로·세로 모두)
    const resize = () => {
      if (this.chart && this.container) {
        this.chart.applyOptions({ width: this.container.clientWidth, height: this.container.clientHeight });
        this._syncRightOffset();
      }
      if (this.equityChart && this.equityContainer) {
        this.equityChart.applyOptions({ width: this.equityContainer.clientWidth, height: this.equityContainer.clientHeight });
      }
    };
    window.addEventListener('resize', resize);
    if (typeof ResizeObserver !== 'undefined') {
      new ResizeObserver(resize).observe(this.container);
      if (this.equityContainer) new ResizeObserver(resize).observe(this.equityContainer);
    }
  }

  /** 논리 범위를 두 차트에 함께 적용 (_muted 중에는 동기화 콜백이 막혀 있으므로 직접 맞춘다) */
  _setLogicalRange(r) {
    this._syncRightOffset();
    this.chart.timeScale().setVisibleLogicalRange(r);
    if (this._equityLive()) this.equityChart.timeScale().setVisibleLogicalRange(r);
  }

  /** 자산곡선 판이 보이고 데이터가 있을 때만 동기화한다. 숨겨진 빈 차트(node_sets)와 동기화하면
   *  그쪽 콜백이 옛 범위를 되돌려 보내 커서 이동이 무시된다 (2026-09-21) */
  _equityLive() { return !!this.equityChart && this.equityContainer && !this.equityContainer.hidden; }

  /** 두 차트의 논리 범위를 서로 맞춘다. 재귀 방지용 플래그 */
  _syncTimeScales() {
    let busy = false;
    const link = (from, to) => from.timeScale().subscribeVisibleLogicalRangeChange((r) => {
      if (busy || !r || this._muted || !this._equityLive()) return;        // setData 중의 뷰 리셋은 전파하지 않는다
      busy = true;
      try { to.timeScale().setVisibleLogicalRange(r); } finally { busy = false; }
    });
    link(this.chart, this.equityChart);
    link(this.equityChart, this.chart);
  }

  /** { time(초), open, high, low, close, volume } -> Lightweight Charts 시리즈 포맷 */
  _toSeries(candles) {
    const candleData = [];
    const volumeData = [];
    for (const item of candles) {
      const time = item.time != null ? Number(item.time) : Math.floor(Number(item.timestamp) / 1000);
      candleData.push({ time, open: item.open, high: item.high, low: item.low, close: item.close });
      volumeData.push({
        time, value: item.volume,
        color: item.close >= item.open ? 'rgba(38, 166, 154, 0.5)' : 'rgba(239, 83, 80, 0.5)',
      });
    }
    return { candleData, volumeData };
  }

  /**
   * 캔들 전체 교체.
   * @param {'end'|'start'|'index'} view  end: 최근 showLast 봉이 보이게 / start: 처음 showLast 봉이 보이게
   *                                      index: 봉 `index` 가 화면 `frac` 위치에 오게 (결정 지점 점프)
   */
  setCandles(candles, { showLast = 500, view = 'end', index = 0, frac = 0.7 } = {}) {
    if (!this.chart || !Array.isArray(candles)) return;
    this.candles = [...candles].sort((a, b) => a.time - b.time);
    const n0 = this.candles.length;
    const pad0 = this.rightPad(showLast);
    // 처음 그릴 때의 frontier: 'start' 면 첫 화면 오른쪽 끝, 'index' 면 그 봉 뒤로 한 화면, 'end' 면 마지막 봉
    this.frontier = view === 'index' ? Math.min(n0 - 1, index + Math.round(showLast * (1 - frac)) - pad0)
      : view === 'start' ? Math.min(n0 - 1, showLast - pad0)
        : n0 - 1;
    this._push();
    const n = this.candles.length;
    // setData 는 뷰 리셋을 다음 프레임에 적용한다. 그 뒤에 우리 범위를 적용해야 덮어써지지 않는다.
    requestAnimationFrame(() => {
      const pad = this.rightPad(showLast);
      const f = this.frontier == null ? n - 1 : this.frontier;
      if (view === 'index') this._setLogicalRange({ from: index - showLast * frac, to: index + showLast * (1 - frac) });
      else if (n <= showLast) { this.chart.timeScale().fitContent(); if (this.equityChart) this.equityChart.timeScale().fitContent(); }
      else if (view === 'start') this._setLogicalRange({ from: f + pad - showLast, to: f + pad });
      else this._setLogicalRange({ from: f + pad - showLast, to: f + pad });
    });
  }

  /**
   * 버퍼를 시리즈에 반영.
   * setData 는 뷰를 끝으로 리셋하고 그 범위 변경 콜백을 다음 프레임에 쏜다. 그 콜백이
   * "오른쪽 끝에 닿았다"로 오인되어 불필요한 로딩을 유발하므로, 반영이 끝날 때까지 콜백을 막는다.
   */
  _push() {
    this._muted = true;
    // frontier 까지만 그린다. 그 뒤를 비워야 마지막 봉과 가격축 사이에 여백이 생긴다
    const drawn = this.frontier == null ? this.candles : this.candles.slice(0, this.frontier + 1);
    const { candleData, volumeData } = this._toSeries(drawn);
    this.candlestickSeries.setData(candleData);
    this.volumeSeries.setData(volumeData);
    this._applyOverlay();
    // 숨은 탭에서는 rAF 가 멈춰 _muted 가 풀리지 않으므로 타임아웃으로도 푼다.
    // 막혀 있는 동안 끌기가 끝나면 마지막 범위가 처리되지 않아 빈 칸이 남는다 — 풀릴 때 한 번 다시 처리한다
    const unmute = () => {
      if (!this._muted) return;
      this._muted = false;
      if (this._rangeDirty) { this._rangeDirty = false; this._onRange(); }
    };
    requestAnimationFrame(() => requestAnimationFrame(unmute));
    setTimeout(unmute, 250);
  }

  // ── 오버레이 ──────────────────────────────────────────────────────────────

  /**
   * 실험 run 을 올린다. 버퍼가 바뀔 때마다(_push) 버퍼 범위로 잘라 다시 그린다.
   * @param {{tfMin:number, markers:Array, trades:Array, equity:Array}|null} overlay  시각은 UTC epoch 초(봉 시가)
   */
  /** run 종류에 따라 캔들·거래량 여백을 바꾼다 (node_sets 는 리본 자리를 비운다) */
  _applyMargins(kind) {
    const m = ChartManager.CANDLE_MARGINS[kind] || ChartManager.CANDLE_MARGINS.default;
    this.candlestickSeries.priceScale().applyOptions({ scaleMargins: m });
    // 마커 글자 크기는 layout.fontSize 를 따른다 (LWC 에 마커 전용 크기가 없다). node_sets 는 글자만 쓰므로 한 단계 키운다 (11 → 13)
    this.chart.applyOptions({ layout: { fontSize: kind === 'node_sets' ? 13 : 11 } });
    this.volumeSeries.priceScale().applyOptions({ scaleMargins: { top: ChartManager.VOLUME_TOP[kind] || ChartManager.VOLUME_TOP.default, bottom: 0 } });
  }

  setOverlay(overlay) {
    this.cursor = null;
    this._applyMargins(overlay && overlay.kind);
    if (overlay && overlay.kind === 'node_sets') {
      const all = overlay.markers || [];
      this.overlay = {
        kind: 'node_sets', tfMin: 1,
        nodes: all.filter((m) => m.type === 'node').sort((a, b) => a.time - b.time),   // type=decision 행은 쓰지 않는다 (2026-09-21 제거)
        extremes: all.filter((m) => m.type === 'extreme').sort((a, b) => a.time - b.time),
        channel: new Map((overlay.channel || []).map((r) => [r.time, r])),
        trades: [], equity: [], markers: [],
      };
      this._applyOverlay();
      return;
    }
    this.overlay = overlay && {
      tfMin: overlay.tfMin,
      markers: [...(overlay.markers || [])].sort((a, b) => a.time - b.time),
      trades: [...(overlay.trades || [])].sort((a, b) => a.entry_time - b.entry_time),
      equity: [...(overlay.equity || [])].sort((a, b) => a.time - b.time),
      entryPrice: new Map((overlay.trades || []).map((t) => [t.entry_time, t.entry])),
    };
    this._applyOverlay();
  }

  setLayer(name, on) {
    this.layers[name] = !!on;
    this._keepView(() => this._applyOverlay());
  }

  /** 시리즈 setData 는 뷰를 끝으로 밀 수 있다. 보고 있던 논리 범위를 지키며 fn 을 실행한다 */
  _keepView(fn) {
    const r = this.chart && this.chart.timeScale().getVisibleLogicalRange();
    fn();
    if (r) this._setLogicalRange(r);
  }

  /** 화면에 보일 노드 집합. 'ALL' 또는 'A'~'G' */
  setNodeSet(name) {
    this.nodeSet = ChartManager.NODE_SETS[name] ? name : 'ALL';
    this._keepView(() => this._applyOverlay());
  }

  /** 마커 행이 지금 고른 집합에 드는가. B 행은 tier·band 로 A·C·D·F 를 갈라낸다 */
  inNodeSet(m) {
    const set = this.nodeSet;
    if (set === 'ALL') return m.def !== 'E';        // 전체 보기에서는 E 를 뺀다 (부적합 판정)
    const spec = ChartManager.NODE_SETS[set];
    if (spec.def) return m.def === spec.def;
    if (m.def !== 'B') return false;
    return m.tier >= spec.tier && (!spec.band || m.band === 1);
  }

  /** node_sets: 기준 시각. 결정 지점 점프·키보드 걸음이 옮긴다. null 이면 없음 */
  setCursor(time) {
    this.cursor = time == null ? null : Number(time);
    this._keepView(() => this._applyOverlay());
  }

  /** 십자선이 가리키는 봉 시각 (없으면 null) */
  onCrosshair(cb) { this._crosshairCb = cb; }

  /** 버퍼에서 time 의 인덱스 (정확히 그 봉). 없으면 -1 */
  indexOf(time) {
    const c = this.candles;
    let lo = 0, hi = c.length - 1;
    while (lo <= hi) { const mid = (lo + hi) >> 1; if (c[mid].time === time) return mid; if (c[mid].time < time) lo = mid + 1; else hi = mid - 1; }
    return -1;
  }

  /** 논리 인덱스 i 가 화면의 frac 위치(0=왼쪽, 1=오른쪽)에 오도록 이동. width 를 주면 그 봉 수로 확대, 없으면 폭 유지 */
  centerOn(i, frac = 0.7, width = null) {
    const w = width || this.visibleBars();
    const pad = this.rightPad(w);
    this.setFrontier(i + Math.round(w * (1 - frac)) - pad);      // 커서 뒤로 한 화면만큼 그려 둔다
    this._setLogicalRange({ from: i - w * frac, to: i + w * (1 - frac) });
  }

  /** 버퍼 봉 time 에 찍힌 노드·결정 행들 — 십자선 텍스트용 */
  markersAt(time) {
    return (this._barIndexCache && this._barIndexCache.get(time)) || [];
  }

  /** 체결 시각(봉 시가 + tf) 이 속하는 버퍼 봉의 인덱스. 없으면 -1 */
  _barIndexForFill(openTime, tfMin) {
    const anchor = openTime + tfMin * 60 - 1;
    const c = this.candles;
    if (!c.length || anchor < c[0].time) return -1;
    let lo = 0, hi = c.length - 1;
    while (lo < hi) {                       // 마지막 time <= anchor
      const mid = (lo + hi + 1) >> 1;
      if (c[mid].time <= anchor) lo = mid; else hi = mid - 1;
    }
    return lo;
  }

  /** 버퍼 안에 실제로 그려진 오버레이 개수 (검증용) */
  overlayStats() { return this._stats || { markers: 0, regime: 0, equity: 0 }; }

  /** 버퍼 범위의 마커·국면·자산곡선을 시리즈에 반영 */
  _applyOverlay() {
    const ov = this.overlay;
    const c = this.frontier == null ? this.candles : this.candles.slice(0, this.frontier + 1);
    this._stats = { markers: 0, regime: 0, equity: 0, states: 0 };
    if (!ov || !c.length) {
      this.candlestickSeries.setMarkers([]);
      this.regimeSeries.setData([]);
      if (this.equitySeries) { this.equitySeries.setData([]); this.drawdownSeries.setData([]); }
      this._clearNodeLayers();
      return;
    }
    if (ov.kind === 'node_sets') return this._applyNodeSets();
    this._clearNodeLayers();
    const first = c[0].time;
    const step = c.length > 1 ? c[1].time - c[0].time : ov.tfMin * 60;   // 버퍼 봉 간격
    const bufEnd = c[c.length - 1].time + step;                           // 마지막 봉의 마감
    const tf = ov.tfMin;

    // 마커 — 체결 봉에 찍는다. 같은 봉에 여러 개면 모두 남긴다 (합치지 않는다)
    const markers = [];
    if (this.layers.markers) {
      for (const m of ov.markers) {
        const anchor = m.time + tf * 60 - 1;                              // 체결 시각 − 1초
        if (anchor < first || anchor >= bufEnd) continue;
        const i = this._barIndexForFill(m.time, tf);
        if (i < 0) continue;
        const px = ov.entryPrice.get(m.time);
        const text = px != null ? `${m.label} ${px}` : m.label;
        if (m.label === 'L') markers.push({ time: c[i].time, position: 'belowBar', shape: 'arrowUp', color: '#22c55e', text });
        else if (m.label === 'S') markers.push({ time: c[i].time, position: 'aboveBar', shape: 'arrowDown', color: '#ef4444', text });
        else markers.push({ time: c[i].time, position: 'inBar', shape: 'circle', color: '#facc15', text });
      }
    }
    this.candlestickSeries.setMarkers(markers);
    this._stats.markers = markers.length;

    // 국면 배경 — 봉 t 가 어느 거래 안에 있는지. 거래는 [진입 체결, 청산 체결) 구간
    const regime = [];
    if (this.layers.regime && ov.trades.length) {
      const tr = ov.trades;
      let j = 0;
      for (const bar of c) {
        const t = bar.time + 1;                                // 봉 시작 직후 시점
        while (j < tr.length && tr[j].exit_time + tf * 60 <= t) j++;
        const cur = tr[j];
        if (cur && cur.entry_time + tf * 60 <= t) {
          regime.push({ time: bar.time, value: 1, color: cur.side === 'L' ? 'rgba(34,197,94,0.10)' : 'rgba(239,68,68,0.10)' });
        }
      }
    }
    this.regimeSeries.setData(regime);
    this._stats.regime = regime.length;

    // 자산곡선 — 캔들 격자에 계단식으로 펼친다 (청산 체결 시점 이후부터 그 값, 첫 청산 전은 0).
    // 버퍼의 모든 봉에 값을 넣어야 두 차트의 논리 인덱스가 같다 — 앞을 비우면 x 가 어긋난다.
    if (this.equitySeries) {
      const eq = [], dd = [];
      if (this.layers.equity && ov.equity.length) {
        const e = ov.equity;
        let k = -1;
        for (const bar of c) {
          const t = bar.time + 1;
          while (k + 1 < e.length && e[k + 1].time + tf * 60 <= t) k++;
          eq.push({ time: bar.time, value: k >= 0 ? e[k].equity : 0 });
          dd.push({ time: bar.time, value: k >= 0 ? -e[k].drawdown : 0 });
        }
      }
      this.equitySeries.setData(eq);
      this.drawdownSeries.setData(dd);
      this._stats.equity = eq.length;
      if (this.equityChart) {
        const r = this.chart.timeScale().getVisibleLogicalRange();
        if (r) this.equityChart.timeScale().setVisibleLogicalRange(r);
      }
    }
  }

  // ── node_sets ─────────────────────────────────────────────────────────────

  _clearNodeLayers() {
    for (const sr of this.channelSeries) sr.setData([]);
    this._barIndexCache = null;
    this._channelHour = null;
  }

  /**
   * 계층 마커 · 리본 · 동의 배경 · 채널 을 버퍼 범위로 잘라 그린다.
   * 노드는 1m 사건 — 담고 있는 버퍼 봉에 찍는다 (tf=1 스냅). 1m 뷰는 노드마다, 그 위는 봉당 하나로 합친다.
   */
  _applyNodeSets() {
    const ov = this.overlay;
    const c = this.frontier == null ? this.candles : this.candles.slice(0, this.frontier + 1);
    if (!c.length) return;
    const first = c[0].time;
    const step = c.length > 1 ? c[1].time - c[0].time : 60;
    const bufEnd = c[c.length - 1].time + step;
    const L = this.layers;
    const set = this.nodeSet;
    const single = set !== 'ALL';
    const aggregate = step > 60;

    // 봉별로 모은다: time → { b:[], g:[], e:[], x:[] }
    const per = new Map();
    const bucket = (t) => { let o = per.get(t); if (!o) { o = { b: [], g: [], e: [], x: [] }; per.set(t, o); } return o; };
    const inBuf = (m) => m.time + 59 >= first && m.time + 59 < bufEnd;
    if (L.markers) {
      for (const m of ov.nodes) {
        if (!inBuf(m)) continue;
        if (single ? !this.inNodeSet(m) : m.def === 'E') continue;      // 전체 보기에서는 E 를 뺀다 (부적합 판정)
        const i = this._barIndexForFill(m.time, 1);
        if (i < 0) continue;
        const o = bucket(c[i].time);
        (m.def === 'B' ? o.b : m.def === 'G' ? o.g : o.e).push(m);
      }
    }
    if (L.extremes) {
      for (const m of ov.extremes) {
        if (!inBuf(m)) continue;
        // 극점은 정의마다 세그먼트가 다르다. 전체 보기는 B·G 만 (섞이면 읽을 수 없다)
        if (single ? m.def !== set : (m.def !== 'B' && m.def !== 'G')) continue;
        const i = this._barIndexForFill(m.time, 1);
        if (i >= 0) bucket(c[i].time).x.push(m);
      }
    }
    this._barIndexCache = new Map([...per].map(([t, o]) => [t, [...o.b, ...o.g, ...o.e, ...o.x]]));

    // 글자만 (도형 size 0). 롱 = 봉 아래 하늘색, 숏 = 봉 위 노란색. 진한 색 = 방향쪽 밴드 z≥1
    const col = (dir, band) => (dir > 0 ? (band ? '#38bdf8' : 'rgba(56,189,248,0.5)') : (band ? '#facc15' : 'rgba(250,204,21,0.5)'));
    const lbl = (dir, color, txt) => ({ position: dir > 0 ? 'belowBar' : 'aboveBar', shape: 'circle', size: 0, color, text: txt });
    const sym = (dir) => (dir > 0 ? '▲' : '▼');
    const markers = [];
    for (const [time, o] of per) {
      const nodes = [...o.b, ...o.g, ...o.e];
      if (single && nodes.length) {
        // 정의 하나만 볼 때는 숫자 대신 기호. 같은 봉에 여러 개면 개수만 덧붙인다
        const m = nodes[0];
        const band = nodes.some((x) => x.band === 1);
        markers.push({ time, ...lbl(m.dir, col(m.dir, band), nodes.length > 1 ? `${sym(m.dir)}${nodes.length}` : sym(m.dir)) });
      } else {
        if (o.b.length) {
          if (!aggregate) {
            for (const m of o.b) markers.push({ time, ...lbl(m.dir, col(m.dir, m.band), String(m.tier)) });
          } else {
            const best = o.b.reduce((a, m) => (m.tier > a.tier ? m : a), o.b[0]);   // 동의 수가 가장 큰 것이 대표
            const band = o.b.some((m) => m.band);
            markers.push({ time, ...lbl(best.dir, col(best.dir, band), o.b.length > 1 ? `${best.tier}×${o.b.length}` : String(best.tier)) });
          }
        }
        if (o.g.length) {
          const m = o.g[0];
          markers.push({ time, ...lbl(m.dir, col(m.dir, true), o.g.length > 1 ? `G×${o.g.length}` : 'G') });
        }
      }
      for (const m of o.x) {
        // 극점 — 고가 극점은 봉 위, 저가 극점은 봉 아래. 순방향(mfe) 흰색 / 역방향(mae) 회색. 글자 = 진입 대비 %
        const isHigh = (m.dir > 0) === (m.label === 'mfe');
        const txt = `${!single && m.def === 'G' ? 'G' : ''}${m.pct > 0 ? '+' : '−'}${Math.abs(Number(m.pct)).toFixed(2)}`;
        markers.push({ time, position: isHigh ? 'aboveBar' : 'belowBar', shape: 'circle', size: 0,
                       color: m.label === 'mfe' ? '#f8fafc' : '#94a3b8', text: txt });
      }
    }
    markers.sort((a, b) => a.time - b.time);
    this.candlestickSeries.setMarkers(markers);
    this._stats.markers = markers.length;

    // 배경은 커서 한 칸만 (국면 배경은 2026-09-25 제거)
    const bg = [];
    if (this.cursor != null) {
      const ci = this.indexOf(this.cursor);
      if (ci >= 0) bg.push({ time: c[ci].time, value: 1, color: 'rgba(255,255,255,0.28)' });
    }
    this.regimeSeries.setData(bg);
    this._stats.regime = bg.length;

    this._channelHour = null;                                 // 버퍼가 바뀌었을 수 있으니 채널을 다시 그린다
    this._drawChannel();
    if (this.equitySeries) { this.equitySeries.setData([]); this.drawdownSeries.setData([]); }
  }

  /** 채널 — 화면 오른쪽 끝 봉 시각의 시간 블록 파라미터. 선은 블록 시작 − 24h 부터 블록 끝까지.
   *  실선 = 고점·저점 OLS 회귀선 자체(k=0), 점선 = 회귀선 ± σ (k=1). 처음엔 k=1·k=2 만 그렸더니 뼈대가 없어 폭이 과장돼 보였다 (2026-09-21) */
  _drawChannel() {
    const ov = this.overlay;
    const c = this.frontier == null ? this.candles : this.candles.slice(0, this.frontier + 1);
    if (!ov || ov.kind !== 'node_sets' || !c.length || !this.layers.channel) { for (const sr of this.channelSeries) sr.setData([]); return; }
    const r = this.chart.timeScale().getVisibleLogicalRange();
    // 오른쪽 여백(빈 공간)은 빼고 실제로 보이는 마지막 봉을 기준으로 삼는다
    const i = r ? Math.min(c.length - 1, Math.max(0, Math.floor(r.to) - this.rightPad(r.to - r.from))) : c.length - 1;
    const hour = Math.floor(c[i].time / 3600) * 3600;
    if (hour === this._channelHour) return;                   // 같은 시간 블록이면 그대로
    const p = ov.channel.get(hour);
    if (!p) { this._channelHour = null; for (const sr of this.channelSeries) sr.setData([]); return; }
    this._channelHour = hour;
    const x0 = hour - 24 * 3600;
    const lines = [[], [], [], []];
    for (const bar of c) {
      if (bar.time < x0 || bar.time >= hour + 3600) continue;
      const x = (bar.time - x0) / 3600;
      const up = p.up0 + p.up1 * x, lo = p.lo0 + p.lo1 * x;
      lines[0].push({ time: bar.time, value: up });                 // 고점 회귀선
      lines[1].push({ time: bar.time, value: lo });                 // 저점 회귀선
      lines[2].push({ time: bar.time, value: up + p.up_s });        // 밴드 1 (노드 자격 z≥1 의 경계)
      lines[3].push({ time: bar.time, value: lo - p.lo_s });
    }
    this.channelSeries.forEach((sr, i2) => sr.setData(lines[i2].length >= 2 ? lines[i2] : []));
  }

  /**
   * 이전 구간을 앞에 붙이고, 버퍼가 max 를 넘으면 오른쪽(최신)을 버린다 — 창 방식.
   * 보고 있던 위치는 그대로다. setData 가 뷰를 초기화하므로 논리 범위를 추가된 봉 수만큼 밀어 복원한다.
   * @returns {{added:number, dropped:number}}
   */
  prependCandles(older, { max = Infinity } = {}) {
    if (!this.chart || !Array.isArray(older)) return { added: 0, dropped: 0 };
    const firstTime = this.candles.length ? this.candles[0].time : Infinity;
    const fresh = older.filter((c) => c.time < firstTime).sort((a, b) => a.time - b.time);
    if (!fresh.length) return { added: 0, dropped: 0 };

    const range = this.chart.timeScale().getVisibleLogicalRange();
    let buf = fresh.concat(this.candles);
    const dropped = Math.max(0, buf.length - max);
    if (dropped) buf = buf.slice(0, max);
    this.candles = buf;
    if (this.frontier != null) this.frontier = Math.min(buf.length - 1, this.frontier + fresh.length);
    this._push();
    if (range) {
      const from = range.from + fresh.length;
      const to = Math.min(range.to + fresh.length, buf.length + 2);
      this._setLogicalRange({ from, to });
    }
    return { added: fresh.length, dropped };
  }

  /**
   * 이후 구간을 뒤에 붙이고, 버퍼가 max 를 넘으면 왼쪽(오래된 것)을 버린다.
   * 왼쪽을 버린 만큼 논리 범위가 당겨지므로 그만큼 빼서 복원한다.
   */
  appendCandles(newer, { max = Infinity } = {}) {
    if (!this.chart || !Array.isArray(newer)) return { added: 0, dropped: 0 };
    const lastTime = this.candles.length ? this.candles[this.candles.length - 1].time : -Infinity;
    const fresh = newer.filter((c) => c.time > lastTime).sort((a, b) => a.time - b.time);
    if (!fresh.length) return { added: 0, dropped: 0 };

    const range = this.chart.timeScale().getVisibleLogicalRange();
    let buf = this.candles.concat(fresh);
    const dropped = Math.max(0, buf.length - max);
    if (dropped) buf = buf.slice(dropped);
    this.candles = buf;
    if (this.frontier != null) this.frontier = Math.max(0, Math.min(buf.length - 1, this.frontier - dropped));
    this._push();
    if (range) {
      this._setLogicalRange({ from: range.from - dropped, to: range.to - dropped });
    }
    return { added: fresh.length, dropped };
  }

  /** 화면 오른쪽에 비워 둘 봉 수 (보이는 폭의 RIGHT_MARGIN).
   *  LWC 는 **데이터가 있는 곳까지** 그리므로 rightOffset 만으로는 과거 구간에서 여백이 생기지 않는다 (실측 2026-09-25).
   *  그래서 `frontier` 까지만 그리고 그 뒤를 rightOffset 으로 비운다 */
  rightPad(width) {
    const w = width || this.visibleBars();
    return Math.max(2, Math.round(w * ChartManager.RIGHT_MARGIN));
  }

  /** 그려 둘 마지막 봉을 옮긴다. place=true 면 그 봉이 오른쪽 여백 바로 앞에 오도록 화면도 맞춘다 */
  setFrontier(i, { place = false, width = null } = {}) {
    const n = this.candles.length;
    if (!n) return;
    const next = Math.min(n - 1, Math.max(0, Math.round(i)));
    const changed = next !== this.frontier;
    this.frontier = next;
    if (changed) this._push();
    if (place) {
      const w = width || this.visibleBars();
      const pad = this.rightPad(w);
      this._setLogicalRange({ from: next + pad - w, to: next + pad });
    }
  }

  /** 마우스로 오른쪽 끝에 닿으면 그만큼 더 그려 준다 (뒤로 갈 때는 지우지 않는다 — 지우면 화면이 깜빡인다) */
  _growFrontier() {
    const r = this.chart && this.chart.timeScale().getVisibleLogicalRange();
    if (!r || this._muted || this.frontier == null) return;
    // 오른쪽 여백(rightPad)만큼은 비워 둔다. 화면 끝까지 그리면 키보드 이동이 만든 5% 여백도 메워진다
    const want = Math.floor(r.to) - this.rightPad(r.to - r.from);
    if (want <= this.frontier) return;
    // LWC 기본값(shiftVisibleRangeOnNewBar)은 봉이 늘면 화면을 그만큼 밀어 빈 칸이 계속 앞에 남는다
    // (실측 2026-10-06: +800봉 끌기 → +2,640봉 이동). 늘릴 때만 잠깐 끈다
    const ts = this.chart.timeScale();
    ts.applyOptions({ shiftVisibleRangeOnNewBar: false });
    try { this.setFrontier(want); } finally { ts.applyOptions({ shiftVisibleRangeOnNewBar: true }); }
  }

  /** 확대 배율이 바뀌면 여백 봉 수도 바뀐다. 보이는 폭의 5% 로 rightOffset 을 다시 맞춘다.
   *  (여백을 만드는 것은 논리 범위가 아니라 rightOffset 이다 — 실측 2026-09-25: 18봉 → 오른쪽 5.2%) */
  _syncRightOffset() {
    if (!this.chart) return;
    const ts = this.chart.timeScale();
    const want = this.rightPad();
    if (Math.abs((ts.options().rightOffset || 0) - want) >= 2) ts.applyOptions({ rightOffset: want });
  }

  /** 보이는 범위를 봉 단위로 이동. 음수면 왼쪽. 오른쪽은 마지막 봉 + 여백까지만 —
   *  더 나가 있으면 이어 받은 봉이 그 자리를 채워 "앞으로 튄" 것처럼 보인다 (2026-09-21) */
  shiftView(bars) {
    const r = this.chart && this.chart.timeScale().getVisibleLogicalRange();
    if (!r || this.frontier == null) return;
    const w = r.to - r.from;
    const n = this.candles.length;
    // 기준은 지금 화면의 오른쪽 끝 봉이다. frontier 는 왼쪽으로 끌어도 줄지 않으므로 그대로 쓰면
    // 끌기 뒤 → 가 화면 한 칸이 아니라 frontier 너머로 튄다 (2026-10-06)
    const cur = Math.min(this.frontier, Math.round(r.to) - this.rightPad(w));
    const next = Math.min(n - 1, Math.max(0, cur + bars));
    this.setFrontier(next, { place: true, width: w });
  }

  /** 보이는 봉 수 */
  visibleBars() {
    const r = this.chart && this.chart.timeScale().getVisibleLogicalRange();
    return r ? Math.max(1, Math.round(r.to - r.from)) : 300;
  }

  /** 버퍼의 처음/끝으로 이동 */
  viewEdge(edge) {
    const n = this.candles.length;
    if (!n) return;
    const w = this.visibleBars();
    if (edge === 'start') { this.setFrontier(w - this.rightPad(w)); this._setLogicalRange({ from: -2, to: w }); }
    else this.setFrontier(n - 1, { place: true, width: w });
  }

  /** 하위 호환 — 옛 호출자용 */
  renderData(rawKlines) { this.setCandles(rawKlines); }

  /**
   * 보이는 범위가 바뀔 때 호출. 왼쪽 끝(logical from)이 0 에 가까워지면 이전 구간을 받을 때다.
   * @param {(range:{from:number,to:number}) => void} cb
   */
  onVisibleRangeChange(cb) {
    if (this.chart) {
      this._rangeCb = cb;
      this.chart.timeScale().subscribeVisibleLogicalRangeChange(() => {
        if (this._muted) { this._rangeDirty = true; return; }
        this._onRange();
      });
    }
  }

  _onRange() {
    this._growFrontier();                     // 마우스로 오른쪽 끝에 닿으면 그만큼 더 그린다
    if (this._rangeCb) this._rangeCb(this.chart.timeScale().getVisibleLogicalRange());
  }

  /** 원시 마커 직접 지정 (디버깅용). 실험 run 은 setOverlay 를 쓴다 */
  setMarkers(markers) {
    if (this.candlestickSeries && Array.isArray(markers)) {
      this.candlestickSeries.setMarkers(markers);
    }
  }
}

// 전역 인스턴스용 export
window.ChartManager = ChartManager;
