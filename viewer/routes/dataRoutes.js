const express = require('express');
const c = require('../controllers/dataController');

const router = express.Router();
router.get('/symbols', c.listSymbols);
router.get('/symbols/:symbol/range', c.getRange);
router.get('/klines', c.getKlines);

module.exports = router;
