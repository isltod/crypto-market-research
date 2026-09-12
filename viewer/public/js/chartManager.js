/**
 * TradingView Lightweight Charts 차트 제어 전용 모듈
 */
class ChartManager {
  constructor(containerId) {
    this.container = document.getElementById(containerId);
    this.chart = null;
    this.candlestickSeries = null;
    this.volumeSeries = null;
    this.candles = [];
    this.initChart();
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
        // 십자선 툴팁의 시간을 로컬 타임존(KST)으로 포맷팅
        timeFormatter: (timestamp) => {
          const date = new Date(timestamp * 1000);
          const pad = (n) => String(n).padStart(2, '0');
          const yyyy = date.getFullYear();
          const mm = pad(date.getMonth() + 1);
          const dd = pad(date.getDate());
          const hh = pad(date.getHours());
          const min = pad(date.getMinutes());
          return `${yyyy}-${mm}-${dd} ${hh}:${min}`;
        },
      },
      rightPriceScale: {
        borderColor: '#2b3648',
      },
      timeScale: {
        borderColor: '#2b3648',
        timeVisible: true,
        secondsVisible: false,
        // 가로 X축 눈금 시간도 로컬 타임존(KST)으로 포맷팅
        tickMarkFormatter: (time) => {
          const date = new Date(time * 1000);
          const pad = (n) => String(n).padStart(2, '0');
          const mm = pad(date.getMonth() + 1);
          const dd = pad(date.getDate());
          const hh = pad(date.getHours());
          const min = pad(date.getMinutes());
          return `${mm}/${dd} ${hh}:${min}`;
        },
      },
    });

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

    // 창 크기 조절 시 자동 리사이징 (가로·세로 모두)
    const resize = () => {
      if (this.chart && this.container) {
        this.chart.applyOptions({ width: this.container.clientWidth, height: this.container.clientHeight });
      }
    };
    window.addEventListener('resize', resize);
    if (typeof ResizeObserver !== 'undefined') new ResizeObserver(resize).observe(this.container);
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
   * 캔들 전체 교체. 처음 불러올 때 쓴다.
   * 봉이 많으면 최근 일부만 보이게 두고, 나머지는 왼쪽으로 스크롤해 본다.
   */
  setCandles(candles, { showLast = 500 } = {}) {
    if (!this.chart || !Array.isArray(candles)) return;
    this.candles = [...candles].sort((a, b) => a.time - b.time);
    const { candleData, volumeData } = this._toSeries(this.candles);
    this.candlestickSeries.setData(candleData);
    this.volumeSeries.setData(volumeData);
    const n = this.candles.length;
    if (n <= showLast) {
      this.chart.timeScale().fitContent();
    } else {
      this.chart.timeScale().setVisibleLogicalRange({ from: n - showLast, to: n + 2 });
    }
  }

  /**
   * 이전 구간을 앞에 붙인다. 보고 있던 위치가 그대로 유지된다.
   * Lightweight Charts 는 setData 가 뷰를 초기화하므로, 논리 범위를 추가된 봉 수만큼 밀어 복원한다.
   */
  prependCandles(older) {
    if (!this.chart || !Array.isArray(older) || older.length === 0) return 0;
    const firstTime = this.candles.length ? this.candles[0].time : Infinity;
    const fresh = older.filter((c) => c.time < firstTime).sort((a, b) => a.time - b.time);
    if (fresh.length === 0) return 0;

    const range = this.chart.timeScale().getVisibleLogicalRange();
    this.candles = fresh.concat(this.candles);
    const { candleData, volumeData } = this._toSeries(this.candles);
    this.candlestickSeries.setData(candleData);
    this.volumeSeries.setData(volumeData);
    if (range) {
      this.chart.timeScale().setVisibleLogicalRange({ from: range.from + fresh.length, to: range.to + fresh.length });
    }
    return fresh.length;
  }

  /** 하위 호환 — 옛 호출자용 */
  renderData(rawKlines) { this.setCandles(rawKlines); }

  /**
   * 보이는 범위가 바뀔 때 호출. 왼쪽 끝(logical from)이 0 에 가까워지면 이전 구간을 받을 때다.
   * @param {(range:{from:number,to:number}) => void} cb
   */
  onVisibleRangeChange(cb) {
    if (this.chart) this.chart.timeScale().subscribeVisibleLogicalRangeChange(cb);
  }

  /**
   * 매수/매도 포지션 마커(Markers) 표시 (추후 백테스팅 시각화 대비)
   * @param {Array} markers - [{ time: 1234567, position: 'belowBar', color: '#2196F3', shape: 'arrowUp', text: 'BUY' }]
   */
  setMarkers(markers) {
    if (this.candlestickSeries && Array.isArray(markers)) {
      this.candlestickSeries.setMarkers(markers);
    }
  }
}

// 전역 인스턴스용 export
window.ChartManager = ChartManager;
