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
 *   계층 마커  markers.csv type=node   글자만(도형 없음). B 노드는 숫자 1~4(D⊂A⊂C⊂B, 1 이 가장 드묾), G 는 'G', E 는 'E'.
 *                                      롱은 봉 아래 녹색, 숏은 봉 위 적색, 밴드 자격은 색 농도. 1m 뷰는 노드마다, 그 위는 봉당 하나(최소 계층 + 개수).
 *   리본       states.parquet          검출기 5 + 오라클 2 를 선 7줄로 (캔들 아래, 거래량 위). on 봉만 점 → on 블록이 선분. on 비율 = 알파.
 *   동의 배경  states.parquet agree    실시간 5종 중 on 개수를 회색 배경 알파로. 오라클이 켜지면 core 밖 = 주황.
 *   채널       channel.csv             화면 오른쪽 끝 봉 시각의 시간 블록 파라미터로 직전 24h 위에 고·저 OLS 회귀선(실선) 과 ±σ 밴드(점선).
 *                                      스크롤하면 따라 갱신된다 — "지금 보이는 마지막 봉에서 채널이 어떻게 보였나".
 *   커서       setCursor               결정 지점·키보드로 옮기는 기준 시각. 흰 줄로 표시.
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
    this.layers = { markers: true, regime: true, equity: true,
                    tiers: true, g: true, e: false, ribbon: true, agree: true, oracle: false, channel: true };
    this.states = [];                      // node_sets: 버퍼 범위의 봉별 상태 (서버가 해상도로 접은 것)
    this.stateAt = new Map();              // time → 상태 행
    this.cursor = null;                    // node_sets: 기준 시각 (epoch 초, 봉 시가)
    this.ribbonSeries = {};                // name → 히스토그램
    this.channelSeries = [];               // [상1, 하1, 상2, 하2]
    this._crosshairCb = null;
    this.initChart();
  }

  // node_sets 상수
  static get RIBBON() {
    return [
      { key: 'vr', label: 'vr', color: '56,189,248' }, { key: 'mom', label: 'mom', color: '167,139,250' },
      { key: 'ppnl', label: 'ppnl', color: '244,114,182' }, { key: 'gbm_core', label: 'gbm·c', color: '251,146,60' },
      { key: 'gbm_cusum', label: 'gbm·cs', color: '251,191,36' },
      { key: 'core', label: 'core', color: '74,222,128', oracle: true }, { key: 'cusum', label: 'cusum', color: '134,239,172', oracle: true },
    ];
  }
  static get AGREE_ALPHA() { return [0, 0.11, 0.21, 0.31, 0.42, 0.53]; }   // 동의 수 0~5 → 배경 회색 알파
  static get RIBBON_TOP() { return 0.70; }   // 리본 영역: 차트 높이의 [0.70, 0.83) — 캔들은 그 위(node_sets 에서 여백 조정), 거래량은 그 아래
  static get RIBBON_BOTTOM() { return 0.83; }
  // 캔들 가격축 여백. node_sets 는 리본과 겹치지 않게 캔들을 위 68% 에 가둔다
  static get CANDLE_MARGINS() { return { default: { top: 0.2, bottom: 0.1 }, node_sets: { top: 0.04, bottom: 0.33 } }; }
  static get VOLUME_TOP() { return { default: 0.8, node_sets: 0.85 }; }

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

    // 3. node_sets 리본 — 검출기마다 전용 스케일에 값 1 의 **선**. on 인 봉만 점이 있고 off 는 공백이라 on 블록이 선분으로 보인다.
    //    (처음엔 히스토그램이었는데 캔들과 겹쳐 모양이 비슷해 읽기 어려웠다 — 2026-09-21)
    const rows = ChartManager.RIBBON;
    const h = (ChartManager.RIBBON_BOTTOM - ChartManager.RIBBON_TOP) / rows.length;
    rows.forEach((r, i) => {
      const top = ChartManager.RIBBON_TOP + i * h;
      const sr = this.chart.addLineSeries({
        priceScaleId: `rb_${r.key}`, color: `rgb(${r.color})`, lineWidth: 3, lastValueVisible: false, priceLineVisible: false,
        crosshairMarkerVisible: false, autoscaleInfoProvider: () => ({ priceRange: { minValue: 0, maxValue: 2 } }),
      });
      this.chart.priceScale(`rb_${r.key}`).applyOptions({ visible: false, scaleMargins: { top, bottom: 1 - top - h } });
      this.ribbonSeries[r.key] = sr;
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
    this._push();
    const n = this.candles.length;
    // setData 는 뷰 리셋을 다음 프레임에 적용한다. 그 뒤에 우리 범위를 적용해야 덮어써지지 않는다.
    requestAnimationFrame(() => {
      if (view === 'index') this._setLogicalRange({ from: index - showLast * frac, to: index + showLast * (1 - frac) });
      else if (n <= showLast) { this.chart.timeScale().fitContent(); if (this.equityChart) this.equityChart.timeScale().fitContent(); }
      else if (view === 'start') this._setLogicalRange({ from: -2, to: showLast });
      else this._setLogicalRange({ from: n - showLast, to: n + 2 });
    });
  }

  /**
   * 버퍼를 시리즈에 반영.
   * setData 는 뷰를 끝으로 리셋하고 그 범위 변경 콜백을 다음 프레임에 쏜다. 그 콜백이
   * "오른쪽 끝에 닿았다"로 오인되어 불필요한 로딩을 유발하므로, 반영이 끝날 때까지 콜백을 막는다.
   */
  _push() {
    this._muted = true;
    const { candleData, volumeData } = this._toSeries(this.candles);
    this.candlestickSeries.setData(candleData);
    this.volumeSeries.setData(volumeData);
    this._applyOverlay();
    // 숨은 탭에서는 rAF 가 멈춰 _muted 가 풀리지 않으므로 타임아웃으로도 푼다
    const unmute = () => { this._muted = false; };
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

  /** node_sets: 버퍼 범위의 봉별 상태를 올린다 (서버가 해상도로 접은 것). 캔들과 같은 time_bucket 이라 봉 시각이 같다 */
  setStates(rows) {
    this.states = rows || [];
    this.stateAt = new Map(this.states.map((r) => [r.time, r]));
    this._keepView(() => this._applyOverlay());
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
    const c = this.candles;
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
    for (const sr of Object.values(this.ribbonSeries)) sr.setData([]);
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
    const c = this.candles;
    const first = c[0].time;
    const step = c.length > 1 ? c[1].time - c[0].time : 60;
    const bufEnd = c[c.length - 1].time + step;
    const L = this.layers;
    const oracle = L.oracle;
    const aggregate = step > 60;

    // 봉별로 모은다: time → { b:[], g:[], e:[] }
    const per = new Map();
    const bucket = (t) => { let o = per.get(t); if (!o) { o = { b: [], g: [], e: [] }; per.set(t, o); } return o; };
    const inBuf = (m) => m.time + 59 >= first && m.time + 59 < bufEnd;
    for (const m of ov.nodes) {
      if (!inBuf(m)) continue;
      if (m.def === 'B' && !L.tiers) continue;
      if (m.def === 'G' && !L.g) continue;
      if (m.def === 'E' && !L.e) continue;
      const i = this._barIndexForFill(m.time, 1);
      if (i < 0) continue;
      const o = bucket(c[i].time);
      (m.def === 'B' ? o.b : m.def === 'G' ? o.g : o.e).push(m);
    }
    this._barIndexCache = new Map([...per].map(([t, o]) => [t, [...o.b, ...o.g, ...o.e]]));

    // 도형 없이 글자만 (size 0 → 도형이 안 그려지고 글자만 남는다). 방향 = 위치(롱 아래 / 숏 위) 와 색, 밴드 자격 = 색 농도.
    // 색은 캔들(녹/적)과 겹치지 않게 롱 = 하늘색, 숏 = 노란색 (2026-09-21)
    const col = (dir, band) => (dir > 0 ? (band ? '#38bdf8' : 'rgba(56,189,248,0.5)') : (band ? '#facc15' : 'rgba(250,204,21,0.5)'));
    const lbl = (dir, color, txt) => ({ position: dir > 0 ? 'belowBar' : 'aboveBar', shape: 'circle', size: 0, color, text: txt });
    const markers = [];
    for (const [time, o] of per) {
      if (o.b.length) {
        if (!aggregate) {
          for (const m of o.b) markers.push({ time, ...lbl(m.dir, col(m.dir, m.band), String(m.tier)) });
        } else {
          const best = o.b.reduce((a, m) => (m.tier < a.tier ? m : a), o.b[0]);       // 가장 드문 계층이 대표
          const band = o.b.some((m) => m.band);
          markers.push({ time, ...lbl(best.dir, col(best.dir, band), o.b.length > 1 ? `${best.tier}×${o.b.length}` : String(best.tier)) });
        }
      }
      if (o.g.length) {
        const m = o.g[0];
        markers.push({ time, ...lbl(m.dir, col(m.dir, true), o.g.length > 1 ? `G×${o.g.length}` : 'G') });   // G 도 롱 녹 / 숏 적 (글자로 구분)
      }
      if (o.e.length) {
        const m = o.e[0];
        markers.push({ time, ...lbl(m.dir, '#a78bfa', o.e.length > 1 ? `E×${o.e.length}` : 'E') });
      }
    }
    markers.sort((a, b) => a.time - b.time);
    this.candlestickSeries.setMarkers(markers);
    this._stats.markers = markers.length;

    // 리본 + 동의 배경. 상태는 서버가 버퍼 해상도로 접었다: 1m 은 1/0/−1, 그 위는 on 비율(0~1)/null
    const rib = {}; for (const r of ChartManager.RIBBON) rib[r.key] = [];
    const bg = new Map();
    let n = 0;
    const cursorT = this.cursor;
    for (const bar of c) {
      const s = this.stateAt.get(bar.time);
      if (L.ribbon) {
        // 모든 봉에 값 1 의 점을 넣고 on(≥0.5) 이 아니면 **투명색**으로 그린다. LWC 선 시리즈는 공백(whitespace) 을 건너뛰어
        // 앞뒤 점을 이어 버리므로 공백으로는 선이 안 끊긴다 (2026-09-21 실측). 투명 구간은 안 보이고 on 구간만 선분으로 남는다
        for (const r of ChartManager.RIBBON) {
          if (r.oracle && !oracle) continue;
          const v = s ? s[r.key] : null;
          const on = v != null && v >= 0.5;
          rib[r.key].push({ time: bar.time, value: 1, color: on ? `rgba(${r.color},${(0.3 + 0.7 * Math.min(1, v)).toFixed(2)})` : 'rgba(0,0,0,0)' });
        }
      }
      if (s) {
        n++;
        if (L.agree && s.agree != null && s.agree > 0) {
          // 동의 수 = 회색 농도 (캔들·마커 색과 겹치지 않게). 단계 차이가 눈에 띄도록 알파 표를 쓴다 (선형 0.13→0.40 은 1·2·3 이 구분 안 됐다)
          // 접힌 해상도의 소수 동의 수는 표 사이를 보간. 오라클이 켜져 있고 core 밖이면 주황
          const k = Math.min(5, Math.max(0, s.agree)), lo = Math.floor(k), hi = Math.ceil(k);
          const alpha = ChartManager.AGREE_ALPHA[lo] + (ChartManager.AGREE_ALPHA[hi] - ChartManager.AGREE_ALPHA[lo]) * (k - lo);
          const outCore = oracle && s.core != null && s.core >= 0 && s.core < 0.5;
          const hue = outCore ? '249,115,22' : '148,163,184';
          bg.set(bar.time, { time: bar.time, value: 1, color: `rgba(${hue},${alpha.toFixed(2)})` });
        }
      }
      if (cursorT != null && bar.time === cursorT) bg.set(bar.time, { time: bar.time, value: 1, color: 'rgba(255,255,255,0.28)' });
    }
    this.regimeSeries.setData([...bg.values()]);
    for (const r of ChartManager.RIBBON) this.ribbonSeries[r.key].setData(rib[r.key]);
    this._stats.regime = bg.size;
    this._stats.states = n;

    this._channelHour = null;                                 // 버퍼가 바뀌었을 수 있으니 채널을 다시 그린다
    this._drawChannel();
    if (this.equitySeries) { this.equitySeries.setData([]); this.drawdownSeries.setData([]); }
  }

  /** 채널 — 화면 오른쪽 끝 봉 시각의 시간 블록 파라미터. 선은 블록 시작 − 24h 부터 블록 끝까지.
   *  실선 = 고점·저점 OLS 회귀선 자체(k=0), 점선 = 회귀선 ± σ (k=1). 처음엔 k=1·k=2 만 그렸더니 뼈대가 없어 폭이 과장돼 보였다 (2026-09-21) */
  _drawChannel() {
    const ov = this.overlay, c = this.candles;
    if (!ov || ov.kind !== 'node_sets' || !c.length || !this.layers.channel) { for (const sr of this.channelSeries) sr.setData([]); return; }
    const r = this.chart.timeScale().getVisibleLogicalRange();
    const i = r ? Math.min(c.length - 1, Math.max(0, Math.floor(r.to))) : c.length - 1;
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

  /** 리본 줄의 화면 y (px, 컨테이너 기준) — HTML 범례를 옆에 붙이기 위해 */
  ribbonRows() {
    if (!this.chart) return [];
    const paneH = this.container.clientHeight - this.chart.timeScale().height();
    const rows = ChartManager.RIBBON;
    const h = (ChartManager.RIBBON_BOTTOM - ChartManager.RIBBON_TOP) / rows.length;
    return rows.map((r, i) => ({ ...r, top: paneH * (ChartManager.RIBBON_TOP + i * h), height: paneH * h }));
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
    this._push();
    if (range) {
      this._setLogicalRange({ from: range.from - dropped, to: range.to - dropped });
    }
    return { added: fresh.length, dropped };
  }

  /** 보이는 범위를 봉 단위로 이동. 음수면 왼쪽. 버퍼 끝을 넘어 빈 공간으로는 안 간다 —
   *  이어 받는 동안 빈 곳으로 나가 있으면 도착한 봉이 그 자리를 채워 "앞으로 튄" 것처럼 보인다 (2026-09-21) */
  shiftView(bars) {
    const r = this.chart && this.chart.timeScale().getVisibleLogicalRange();
    if (!r) return;
    const w = r.to - r.from;
    const n = this.candles.length;
    let from = r.from + bars, to = r.to + bars;
    if (to > n + 1) { to = n + 1; from = to - w; }
    if (from < -2) { from = -2; to = from + w; }
    this._setLogicalRange({ from, to });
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
    if (edge === 'start') this._setLogicalRange({ from: -2, to: w });
    else this._setLogicalRange({ from: n - w, to: n + 2 });
  }

  /** 하위 호환 — 옛 호출자용 */
  renderData(rawKlines) { this.setCandles(rawKlines); }

  /**
   * 보이는 범위가 바뀔 때 호출. 왼쪽 끝(logical from)이 0 에 가까워지면 이전 구간을 받을 때다.
   * @param {(range:{from:number,to:number}) => void} cb
   */
  onVisibleRangeChange(cb) {
    if (this.chart) this.chart.timeScale().subscribeVisibleLogicalRangeChange((r) => { if (!this._muted) cb(r); });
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
