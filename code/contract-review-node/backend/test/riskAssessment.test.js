const test = require('node:test');
const assert = require('node:assert/strict');
const { conclusionFromHits, levelFromScore, severityWeight } = require('../services/riskControl/assessmentService');

test('risk score maps to expected enterprise risk levels', () => {
    assert.equal(levelFromScore(10), 'low');
    assert.equal(levelFromScore(30), 'medium');
    assert.equal(levelFromScore(60), 'high');
    assert.equal(levelFromScore(85), 'critical');
});

test('block action produces block conclusion', () => {
    const conclusion = conclusionFromHits(60, [{ action: 'block' }]);
    assert.equal(conclusion, 'block');
});

test('exception action produces exception required conclusion', () => {
    const conclusion = conclusionFromHits(45, [{ action: 'require_exception' }]);
    assert.equal(conclusion, 'exception_required');
});

test('Chinese AI severity weights are stable', () => {
    assert.equal(severityWeight('高'), 30);
    assert.equal(severityWeight('中'), 15);
    assert.equal(severityWeight('低'), 5);
});
