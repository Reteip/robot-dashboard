'use strict';

const assert = require('node:assert/strict');
const {
  CRT_SPRITES,
  assetUrl,
  clamp,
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

assert.equal(assetUrl('assets/example.png'), 'assets/example.png?v=dashboard-1.4.31');
assert.equal(CRT_SPRITES.statusPressed, 'assets/crt-button-status-pressed.png');

const preloaded = [];
global.Image = class {
  set src(value) { preloaded.push(value); }
};
assert.equal(preloadSpriteAssets(['assets/a.png', 'assets/b.png']), 2);
assert.deepEqual(preloaded, [
  'assets/a.png?v=dashboard-1.4.31',
  'assets/b.png?v=dashboard-1.4.31',
]);
delete global.Image;

const knob = {src: ''};
global.document = {getElementById: (id) => id === 'battery-knob' ? knob : null};
assert.equal(setBatteryKnob(73.6), 74);
assert.match(knob.src, /battery-074\.png\?v=dashboard-1\.4\.31/);
assert.equal(setBatteryKnob(null), 74);
assert.match(knob.src, /battery-074\.png\?v=dashboard-1\.4\.31/);
delete global.document;

console.log('frontend behavior tests: ok');
