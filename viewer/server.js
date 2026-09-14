/**
 * viewer — datalake 캔들 + 실험 산출물 오버레이 검사기
 *
 * 역할 (architecture.md §7): 바이낸스에서 받는 뷰어가 아니라, 이미 있는 것을 보는 뷰어.
 *   1) datalake/ 의 캔들을 원하는 해상도로 본다
 *   2) artifacts/ 의 실험 산출물을 캔들 위에 겹쳐 본다      (architecture.md §7-5, 첫 예제 ceiling)
 */
const express = require('express');
const path = require('path');
const { PORT, DATALAKE_ROOT } = require('./config/constants');
const dataRoutes = require('./routes/dataRoutes');

const app = express();
app.use(express.json());
app.use(express.static(path.join(__dirname, 'public')));
app.use('/api', dataRoutes);

app.get('/api/health', (req, res) => {
  res.json({ status: 'ok', datalake: DATALAKE_ROOT, timestamp: new Date().toISOString() });
});

app.use((err, req, res, next) => {
  console.error(err.stack);
  res.status(500).json({ success: false, error: err.message || 'Internal Server Error' });
});

app.listen(PORT, () => {
  console.log(`viewer  http://localhost:${PORT}`);
  console.log(`datalake ${DATALAKE_ROOT}`);
});
