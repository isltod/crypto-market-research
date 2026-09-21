const express = require('express');
const c = require('../controllers/dataController');

const router = express.Router();
router.get('/symbols', c.listSymbols);
router.get('/symbols/:symbol/range', c.getRange);
router.get('/klines', c.getKlines);
router.get('/runs', c.listRuns);
router.get('/runs/:strategy/:run_id', c.getRun);
router.get('/runs/:strategy/:run_id/states', c.getStates);

module.exports = router;
