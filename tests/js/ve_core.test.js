// Unit tests for the shared formatters in dashboard/static/js/ve-core.js.
//   node --test tests/js
'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');

// Minimal browser globals: ve-core only touches the DOM inside handlers.
global.window = global;
global.document = {
  addEventListener() {}, querySelector() { return null; }, querySelectorAll() { return []; },
  documentElement: { style: {} }, hidden: false,
};
require(path.join(__dirname, '..', '..', 'dashboard', 'static', 'js', 've-core.js'));
const { fmt } = window.VE;
const DASH = '—';

test('unknown values render a dash, never zero', () => {
  for (const v of [null, undefined, '', NaN, 'abc']) {
    assert.equal(fmt.money(v), DASH);
    assert.equal(fmt.signed(v), DASH);
    assert.equal(fmt.pct(v), DASH);
    assert.equal(fmt.price(v), DASH);
  }
});

test('money and signed money', () => {
  assert.equal(fmt.money(1843.27), '$1,843.27');
  assert.equal(fmt.money(-5), '-$5.00');
  assert.equal(fmt.signed(4.2), '+$4.20');
  assert.equal(fmt.signed(-4.2), '-$4.20');
  assert.equal(fmt.signed(0), '$0.00');
});

test('values that round to zero are neutral, never "-$0.00"', () => {
  assert.equal(fmt.signed(-0.004), '$0.00');
  assert.equal(fmt.signed(0.004), '$0.00');
  assert.equal(fmt.pct(-0.04), '0.0%');
  assert.equal(window.VE.tone(-0.004), 'text-fg');
  assert.equal(window.VE.tone(-0.01), 'text-loss');
  assert.equal(window.VE.tone(0.3), 'text-profit');
});

test('percent', () => {
  assert.equal(fmt.pct(1.234, 2), '+1.23%');
  assert.equal(fmt.pct(-0.5), '-0.5%');
  assert.equal(fmt.pct(3.2, 1, false), '3.2%');
});

test('price precision scales with price', () => {
  assert.equal(fmt.price(64210.5), '64,210.50');
  assert.equal(fmt.price(3.14159), '3.1416');
  assert.equal(fmt.price(0.52131), '0.52131');
});

test('durations', () => {
  assert.equal(fmt.duration(45 * 1000), '45s');
  assert.equal(fmt.duration(12 * 60000), '12m');
  assert.equal(fmt.duration((3 * 60 + 12) * 60000), '3h 12m');
  assert.equal(fmt.duration(26 * 3600000), '1d 2h');
  assert.equal(fmt.duration(-1), DASH);
});

test('server timestamps without offset are UTC', () => {
  assert.equal(window.VE.parseUTC('2026-09-29T10:00:00').toISOString(), '2026-09-29T10:00:00.000Z');
  assert.equal(window.VE.parseUTC('2026-09-29T10:00:00+00:00').toISOString(), '2026-09-29T10:00:00.000Z');
  assert.equal(window.VE.parseUTC('garbage'), null);
});

test('escaping', () => {
  assert.equal(window.VE.esc('<b>"x"</b>'), '&lt;b&gt;&quot;x&quot;&lt;/b&gt;');
});
