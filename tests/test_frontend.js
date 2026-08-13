'use strict';

const assert = require('node:assert/strict');
const {
  CRT_SPRITES,
  assetUrl,
  animationBlend,
  batteryKnobRotation,
  clamp,
  chartPath,
  finiteNumber,
  formatUptime,
  parseRobotPose,
  preloadSpriteAssets,
  randomBetween,
  setBatteryKnob,
  showExpression,
} = require('../app.js');

assert.equal(clamp(120, 0, 100), 100);
assert.equal(clamp(-2, 0, 100), 0);
assert.equal(formatUptime(0), '00:00:00');
assert.equal(formatUptime(90061), '1D 01:01:01');
assert.equal(animationBlend(0, 360), 0);
assert.ok(animationBlend(100, 360) > 0 && animationBlend(100, 360) < 1);
assert.ok(animationBlend(500, 360) > animationBlend(100, 360));

const pose = parseRobotPose([90, 125, 3, 0, 90, 0]);
assert.deepEqual(pose, [0, 0, 0, 0, 0, 0]);
assert.deepEqual(parseRobotPose([1000, -1000, 1000, 1000, -1000, 1000]), [50, -70, 75, 65, -70, 11]);

for (let index = 0; index < 100; index += 1) {
  const value = randomBetween(4, 9);
  assert.ok(value >= 4 && value <= 9);
}

const face = {dataset: {}};
showExpression(face, 'happy', 500, 1000);
assert.equal(face.dataset.expression, 'happy');

assert.equal(assetUrl('assets/example.png'), 'assets/example.png?v=dashboard-1.5.7');
assert.equal(CRT_SPRITES.statusPressed, 'assets/crt-button-status-pressed.png');
assert.equal(CRT_SPRITES.batteryKnob, 'assets/crt-battery-knob.png');

const preloaded = [];
global.Image = class {
  set src(value) { preloaded.push(value); }
};
assert.equal(preloadSpriteAssets(['assets/a.png', 'assets/b.png']), 2);
assert.deepEqual(preloaded, [
  'assets/a.png?v=dashboard-1.5.7',
  'assets/b.png?v=dashboard-1.5.7',
]);
delete global.Image;

assert.equal(batteryKnobRotation(20), 0);
assert.equal(batteryKnobRotation(0), -54);
assert.equal(batteryKnobRotation(100), 216);

const knob = {
  src: '',
  style: {
    values: {},
    setProperty(name, value) { this.values[name] = value; },
  },
  attributes: {},
  setAttribute(name, value) { this.attributes[name] = value; },
};
global.document = {getElementById: (id) => id === 'battery-knob' ? knob : null};
assert.equal(setBatteryKnob(73.6), 74);
assert.equal(knob.style.values['--battery-angle'], '145.80deg');
assert.equal(knob.attributes['aria-label'], 'Battery 74%');
assert.equal(setBatteryKnob(null), 74);
assert.equal(knob.style.values['--battery-angle'], '145.80deg');
delete global.document;

assert.equal(finiteNumber(null), null);
assert.equal(finiteNumber(''), null);
assert.equal(finiteNumber('42.5'), 42.5);
const historyPath = chartPath([
  {timestamp: 100, cpu_percent: 0},
  {timestamp: 105, cpu_percent: 50},
  {timestamp: 110, cpu_percent: null},
  {timestamp: 115, cpu_percent: 100},
], 'cpu_percent', 100, 115, 0, 100);
assert.match(historyPath, /^M36\.0,148\.0 L220\.0,80\.0 M588\.0,12\.0$/);

console.log('frontend behavior tests: ok');
