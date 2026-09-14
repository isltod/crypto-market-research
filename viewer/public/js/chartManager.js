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
    this.overlay = null;                   // { tfMin, markers, trades, equity }
    this.layers = { markers: true, regime: true, equity: true };
    this.initChart();
  }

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
    if (this.equityChart) this.equityChart.timeScale().setVisibleLogicalRange(r);
  }

  /** 두 차트의 논리 범위를 서로 맞춘다. 재귀 방지용 플래그 */
  _syncTimeScales() {
    let busy = false;
    const link = (from, to) => from.timeScale().subscribeVisibleLogicalRangeChange((r) => {
      if (busy || !r || this._muted) return;        // setData 중의 뷰 리셋은 전파하지 않는다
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
   * @param {'end'|'start'} view  end: 최근 showLast 봉이 보이게 / start: 처음 showLast 봉이 보이게
   */
  setCandles(candles, { showLast = 500, view = 'end' } = {}) {
    if (!this.chart || !Array.isArray(candles)) return;
    this.candles = [...candles].sort((a, b) => a.time - b.time);
    this._push();
    const n = this.candles.length;
    // setData 는 뷰 리셋을 다음 프레임에 적용한다. 그 뒤에 우리 범위를 적용해야 덮어써지지 않는다.
    requestAnimationFrame(() => {
      if (n <= showLast) { this.chart.timeScale().fitContent(); if (this.equityChart) this.equityChart.timeScale().fitContent(); }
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
  setOverlay(overlay) {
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
    this._applyOverlay();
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
    this._stats = { markers: 0, regime: 0, equity: 0 };
    if (!ov || !c.length) {
      this.candlestickSeries.setMarkers([]);
      this.regimeSeries.setData([]);
      if (this.equitySeries) { this.equitySeries.setData([]); this.drawdownSeries.setData([]); }
      return;
    }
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

  /** 보이는 범위를 봉 단위로 이동. 음수면 왼쪽. */
  shiftView(bars) {
    const r = this.chart && this.chart.timeScale().getVisibleLogicalRange();
    if (!r) return;
    this._setLogicalRange({ from: r.from + bars, to: r.to + bars });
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
