const $ = (id) => document.getElementById(id);
const ASSET_VERSION = 'dashboard-1.4.54';
const CRT_SPRITES = Object.freeze({
  powerAwake: 'assets/crt-button-power-awake.png',
  powerSleep: 'assets/crt-button-power-sleep.png',
  powerPressed: 'assets/crt-button-power-pressed.png',
  eyesUnpressed: 'assets/crt-button-eyes-unpressed.png',
  eyesPressed: 'assets/crt-button-eyes-pressed.png',
  statusUnpressed: 'assets/crt-button-status-unpressed.png',
  statusPressed: 'assets/crt-button-status-pressed.png',
  batteryKnob: 'assets/crt-battery-knob.png',
});
const STATIC_CRT_SPRITES = Object.freeze(Object.values(CRT_SPRITES));
const BATTERY_KNOB_REFERENCE_PERCENT = 20;
const BATTERY_KNOB_SWEEP_DEGREES = 270;

function assetUrl(path) {
  return `${path}?v=${ASSET_VERSION}`;
}

function setSpriteSource(id, path) {
  const sprite = $(id);
  if (!sprite) return null;
  const nextSource = assetUrl(path);
  if (sprite.dataset) {
    if (sprite.dataset.assetPath === path) return sprite;
    sprite.dataset.assetPath = path;
  } else if (sprite.src === nextSource) {
    return sprite;
  }
  if (sprite.getAttribute && sprite.getAttribute('src') === nextSource) return sprite;
  sprite.src = nextSource;
  return sprite;
}

function preloadSpriteAssets(paths = STATIC_CRT_SPRITES) {
  if (typeof Image === 'undefined') return 0;
  paths.forEach((path) => {
    const image = new Image();
    image.decoding = 'async';
    image.src = assetUrl(path);
  });
  return paths.length;
}

function pad(value) { return String(value).padStart(2, '0'); }
function formatUptime(total) {
  total = Math.max(0, Number(total) || 0);
  const days = Math.floor(total / 86400);
  const hours = Math.floor((total % 86400) / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const seconds = Math.floor(total % 60);
  return `${days ? `${days}D ` : ''}${pad(hours)}:${pad(minutes)}:${pad(seconds)}`;
}
function setRing(id, value) {
  const pct = Math.max(0, Math.min(100, Number(value) || 0));
  $(id).style.background = `radial-gradient(circle,#f7fcff 58%,transparent 60%),conic-gradient(var(--mint) ${pct}%,#d7edf9 ${pct}%)`;
}
let lastBatteryPercent = null;
let lastBatteryVoltage = null;

function coercePercent(value) {
  if (value == null || value === '') return null;
  const number = Number(value);
  if (!Number.isFinite(number)) return null;
  return Math.max(0, Math.min(100, Math.round(number)));
}

function batteryKnobRotation(percent) {
  return (percent - BATTERY_KNOB_REFERENCE_PERCENT) * BATTERY_KNOB_SWEEP_DEGREES / 100;
}

function setBatteryKnob(value) {
  const pct = coercePercent(value);
  const knob = $('battery-knob');
  if (pct == null || !knob) return lastBatteryPercent;
  if (lastBatteryPercent === pct) return pct;
  lastBatteryPercent = pct;
  if (knob.style) {
    knob.style.setProperty('--battery-angle', `${batteryKnobRotation(pct).toFixed(2)}deg`);
  }
  knob.setAttribute?.('aria-label', `Battery ${pct}%`);
  return pct;
}
function updateClock() {
  if (document.querySelector('.dashboard')?.dataset.view === 'overview') return;
  const now = new Date();
  $('clock').textContent = now.toLocaleTimeString([], {hour:'2-digit', minute:'2-digit', hour12:false});
  $('date').textContent = now.toLocaleDateString([], {weekday:'short', day:'2-digit', month:'short'}).toUpperCase();
}

function setTextIfChanged(id, value) {
  const element = $(id);
  if (element && element.textContent !== value) element.textContent = value;
}

function setTelemetryValue(id, value, digits = 1) {
  $(id).textContent = Number.isFinite(Number(value)) ? Number(value).toFixed(digits) : '—';
}

const robotAnimation = {
  current: [0, 0, 0, 0, 0, 0],
  target: [0, 0, 0, 0, 0, 0],
};

const personality = {
  temperature: null,
  lastJoints: null,
  armMovingUntil: 0,
  lastTelemetry: null,
  lastActivityAt: Date.now(),
  lastMood: 'idle',
  expressionUntil: 0,
  nextBlinkAt: Date.now() + 3200,
  nextIdleExpressionAt: Date.now() + 8500,
  manualExpressionUntil: 0,
  eyesSleeping: false,
  gazeTargetX: 0,
  gazeTargetY: 0,
  nextGazeAt: Date.now() + 8000,
  returnGazeAt: 0,
  gazeIndex: 0,
  eyesElement: null,
  lastCommandSequence: 0,
  commandHappyUntil: 0,
  lastMoodSequence: 0,
  ignoreEyeClickUntil: 0,
};

let pendingTelemetry = null;
let telemetryRenderQueued = false;
let renderedTelemetrySignature = '';
let crtScanTimer = 0;

function triggerCrtScan() {
  const dashboard = document.querySelector('.dashboard');
  if (!dashboard || dashboard.dataset.view !== 'overview') return;
  dashboard.classList.remove('crt-scan');
  void dashboard.offsetWidth;
  dashboard.classList.add('crt-scan');
  window.clearTimeout(crtScanTimer);
  crtScanTimer = window.setTimeout(() => dashboard.classList.remove('crt-scan'), 1350);
}

function telemetrySignature(telemetry) {
  if (!telemetry?.available) return 'offline';
  const joints = telemetry.joints?.values?.map((joint) => Math.round(Number(joint.degrees) * 4) / 4) || [];
  const motion = telemetry.motion || {};
  const battery = telemetry.battery || {};
  const command = telemetry.command || {};
  const speech = telemetry.speech || {};
  const mood = telemetry.mood || {};
  return JSON.stringify([
    joints,
    Math.round((Number(motion.linear_mps) || 0) * 100),
    Math.round((Number(motion.angular_dps) || 0)),
    battery.available ? Number(battery.percent) : null,
    Number(command.sequence) || 0,
    Boolean(command.active),
    Boolean(speech.speaking),
    speech.speaking ? String(speech.text || '') : '',
    mood.available ? String(mood.name || 'default') : '',
    Number(mood.sequence) || 0,
  ]);
}

function queueTelemetryRender(telemetry) {
  const signature = telemetrySignature(telemetry);
  if (signature === renderedTelemetrySignature) return;
  renderedTelemetrySignature = signature;
  pendingTelemetry = telemetry;
  if (telemetryRenderQueued) return;
  telemetryRenderQueued = true;
  const render = () => {
    telemetryRenderQueued = false;
    const latest = pendingTelemetry;
    pendingTelemetry = null;
    updateTelemetry(latest);
    triggerCrtScan();
  };
  if (typeof requestIdleCallback === 'function') {
    requestIdleCallback(render, {timeout: 180});
  } else {
    window.setTimeout(render, 0);
  }
}

const idleExpressions = [
  ['happy', 1300],
  ['laugh', 850],
  ['confused', 650],
  ['wink-left', 720],
  ['wink-right', 720],
  ['surprised', 950],
];

function setPowerSprite(pressed = false) {
  const path = pressed
    ? CRT_SPRITES.powerPressed
    : personality.eyesSleeping
      ? CRT_SPRITES.powerSleep
      : CRT_SPRITES.powerAwake;
  setSpriteSource('crt-power-sprite', path);
}

function setStatusSprite(pressed = false) {
  setSpriteSource('crt-status-sprite', pressed ? CRT_SPRITES.statusPressed : CRT_SPRITES.statusUnpressed);
}

function setEyesSprite(pressed = false) {
  setSpriteSource('crt-eyes-sprite', pressed ? CRT_SPRITES.eyesPressed : CRT_SPRITES.eyesUnpressed);
}

function randomBetween(minimum, maximum) {
  return minimum + Math.random() * (maximum - minimum);
}

function showExpression(face, expression, duration = 0, now = Date.now()) {
  if (face.dataset.expression !== expression) face.dataset.expression = expression;
  personality.expressionUntil = duration ? now + duration : 0;
}

function animationBlend(elapsed, timeConstant) {
  return 1 - Math.exp(-Math.max(0, elapsed) / Math.max(1, timeConstant));
}

function updateExpression(face, mood, now, angular = 0) {
  const previousMood = personality.lastMood;
  if (personality.eyesSleeping) {
    face.dataset.mood = 'sleeping';
    showExpression(face, 'closed');
    personality.lastMood = 'sleeping';
    return;
  }
  if (personality.manualExpressionUntil > now) {
    personality.lastMood = mood;
    return;
  }
  if (mood !== previousMood) personality.expressionUntil = 0;

  if (mood === 'speaking') {
    showExpression(face, 'excited');
  } else if (mood === 'moving') {
    showExpression(face, 'excited');
  } else if (mood === 'command') {
    showExpression(face, 'happy');
  } else if (mood === 'happy') {
    showExpression(face, 'happy');
  } else if (mood === 'tired') {
    showExpression(face, 'tired');
  } else if (mood === 'angry') {
    showExpression(face, 'angry');
  } else if (mood === 'arm') {
    showExpression(face, 'excited');
  } else if (mood === 'wondering') {
    showExpression(face, personality.gazeTargetX < 0 ? 'curious-left' : 'curious-right');
  } else if (mood === 'bored') {
    showExpression(face, 'half-lidded');
  } else if (mood === 'sleeping') {
    showExpression(face, 'closed');
  } else if (mood === 'low') {
    showExpression(face, 'low-power');
  } else if (mood === 'hot') {
    showExpression(face, 'worried');
  } else if (mood === 'offline') {
    showExpression(face, 'neutral');
  } else if (mood === 'awake') {
    const justWoke = previousMood === 'bored' || previousMood === 'sleeping' || previousMood === 'offline';
    if (justWoke) {
      showExpression(face, 'happy', 1500, now);
      personality.nextBlinkAt = now + randomBetween(3200, 5200);
      personality.nextIdleExpressionAt = now + randomBetween(8000, 13000);
    } else if (personality.expressionUntil > now) {
      // Let short eye gestures finish instead of resetting them every telemetry tick.
    } else if (now >= personality.nextBlinkAt) {
      showExpression(face, Math.random() < 0.18 ? 'double-blink' : 'blink', 520, now);
      personality.nextBlinkAt = now + randomBetween(3400, 6800);
    } else if (now >= personality.nextIdleExpressionAt) {
      const [expression, duration] = idleExpressions[Math.floor(Math.random() * idleExpressions.length)];
      showExpression(face, expression, duration, now);
      personality.nextIdleExpressionAt = now + randomBetween(8500, 15500);
    } else {
      showExpression(face, 'neutral');
    }
  }
  personality.lastMood = mood;
}

function applyGaze(face, lookX, lookY, active) {
  if (!personality.eyesElement) personality.eyesElement = face.querySelector('.eyes');
  const nextX = `${lookX.toFixed(2)}px`;
  const nextY = `${lookY.toFixed(2)}px`;
  if (personality.eyesElement?.style.getPropertyValue('--look-x') !== nextX) {
    personality.eyesElement.style.setProperty('--look-x', nextX);
  }
  if (personality.eyesElement?.style.getPropertyValue('--look-y') !== nextY) {
    personality.eyesElement.style.setProperty('--look-y', nextY);
  }
  const motionState = active ? 'active' : 'idle';
  if (face.dataset.motion !== motionState) face.dataset.motion = motionState;
}

function clamp(value, minimum, maximum) {
  return Math.max(minimum, Math.min(maximum, value));
}

function setRobotPose(joints) {
  if (!joints || joints.length < 6) return;
  // The artwork was drawn at the robot's common home pose. Joint deltas are
  // scaled slightly so the full physical range remains legible in 2D.
  robotAnimation.target = [
    clamp((joints[0] - 90) * 0.5, -50, 50),
    clamp((joints[1] - 125) * 0.65, -70, 70),
    clamp((joints[2] - 3) * 0.65, -75, 75),
    clamp(joints[3] * 0.5, -65, 65),
    clamp((joints[4] - 90) * 0.7, -70, 70),
    clamp(Math.abs(joints[5]) * 0.12, 0, 11),
  ];
}

function animateRobot() {
  robotAnimation.current = robotAnimation.current.map((value, index) => {
    const next = value + (robotAnimation.target[index] - value) * 0.12;
    return Math.abs(robotAnimation.target[index] - next) < 0.01 ? robotAnimation.target[index] : next;
  });
  const [base, shoulder, elbow, wrist, tool, grip] = robotAnimation.current;
  $('robot-joint-1').setAttribute('transform', `rotate(${base.toFixed(2)} 280 208)`);
  $('robot-joint-2').setAttribute('transform', `rotate(${shoulder.toFixed(2)} 280 208)`);
  $('robot-joint-3').setAttribute('transform', `rotate(${elbow.toFixed(2)} 354 97)`);
  $('robot-joint-4').setAttribute('transform', `rotate(${wrist.toFixed(2)} 430 142)`);
  $('robot-joint-5').setAttribute('transform', `rotate(${tool.toFixed(2)} 489 102)`);
  $('robot-claw-upper').setAttribute('transform', `translate(0 ${(-grip).toFixed(2)})`);
  $('robot-claw-lower').setAttribute('transform', `translate(0 ${grip.toFixed(2)})`);
  requestAnimationFrame(animateRobot);
}

function updatePersonality(telemetry) {
  personality.lastTelemetry = telemetry;
  const face = $('robot-face');
  const live = Boolean(telemetry?.available);
  const motion = telemetry?.motion;
  const battery = telemetry?.battery;
  const speech = telemetry?.speech;
  const command = telemetry?.command;
  const moodCommand = telemetry?.mood;
  const pose = telemetry?.end_effector;
  const now = Date.now();
  const speaking = live && Boolean(speech?.speaking && speech?.text);
  const linear = live && motion?.available ? Number(motion.linear_mps) || 0 : 0;
  const angular = live && motion?.available ? Number(motion.angular_dps) || 0 : 0;
  const moving = Math.abs(linear) > 0.015 || Math.abs(angular) > 2;
  const armMoving = now < personality.armMovingUntil;
  const commandSequence = Number(command?.sequence) || 0;
  if (commandSequence && commandSequence !== personality.lastCommandSequence) {
    personality.lastCommandSequence = commandSequence;
    personality.commandHappyUntil = now + 1100;
  }
  const commandRecent = live && Number(command?.received) > 0 && now / 1000 - Number(command.received) < 1.2;
  const commandHappy = commandRecent && now < personality.commandHappyUntil;
  const moodName = moodCommand?.available ? String(moodCommand.name || 'default') : 'default';
  const moodSequence = Number(moodCommand?.sequence) || 0;
  if (moodSequence && moodSequence !== personality.lastMoodSequence) {
    personality.lastMoodSequence = moodSequence;
    const oneShots = {laugh: 850, confused: 650, blink: 440};
    if (oneShots[moodName]) {
      personality.manualExpressionUntil = now + oneShots[moodName];
      showExpression(face, moodName, oneShots[moodName], now);
    }
  }
  const commandedMood = ['happy', 'tired', 'angry'].includes(moodName) ? moodName : null;
  const active = speaking || moving || armMoving || commandRecent || Boolean(commandedMood);
  if (active) personality.lastActivityAt = now;
  const inactiveFor = now - personality.lastActivityAt;
  const lowBattery = live && battery?.available && Number(battery.percent) <= 20;
  const hot = Number(personality.temperature) >= 75;

  let mood = 'awake';
  let state = 'READY';
  let message = 'Ready when you are.';
  if (!live) {
    mood = 'offline'; state = 'WAITING FOR ROS'; message = 'I’m waking up…';
  } else if (speaking) {
    mood = 'speaking'; state = 'SPEAKING'; message = speech.text;
  } else if (lowBattery) {
    mood = 'low'; state = 'LOW ENERGY'; message = 'A little energy would be nice.';
  } else if (hot) {
    mood = 'hot'; state = 'RUNNING WARM'; message = 'It’s getting warm in here.';
  } else if (moving) {
    mood = 'moving'; state = 'IN MOTION'; message = Math.abs(angular) > 5 ? 'Turning—wheee!' : 'On my way!';
  } else if (armMoving) {
    mood = 'arm'; state = 'ARM IN MOTION'; message = 'Careful—precision work.';
  } else if (commandedMood) {
    mood = commandedMood;
    state = `MOOD · ${commandedMood.toUpperCase()}`;
    message = commandedMood === 'happy' ? 'Feeling happy!' : commandedMood === 'tired' ? 'Taking it easy.' : 'Angry mood selected.';
  } else if (commandHappy) {
    mood = 'command'; state = 'COMMAND RECEIVED'; message = 'Got it!';
  } else if (inactiveFor >= 120000) {
    mood = 'sleeping'; state = 'NAPPING'; message = 'Zzz…';
  } else if (inactiveFor >= 35000) {
    mood = 'bored'; state = 'WAITING'; message = 'Hmm… anything fun to do?';
  } else if (inactiveFor >= 12000) {
    mood = 'wondering'; state = 'WONDERING'; message = 'I wonder what we’ll do next…';
  } else if (inactiveFor >= 2500) {
    state = 'QUIET'; message = 'Quietly waiting.';
  }

  const retainSpeech = live && Boolean(speech?.text) && inactiveFor < 30000;
  if (retainSpeech) message = speech.text;

  const idleMood = mood === 'awake' || mood === 'wondering' || mood === 'bored';
  if (idleMood && personality.returnGazeAt && now >= personality.returnGazeAt) {
    personality.gazeTargetX = 0;
    personality.gazeTargetY = 0;
    personality.returnGazeAt = 0;
    personality.nextGazeAt = now + randomBetween(mood === 'wondering' ? 1800 : 4200, mood === 'wondering' ? 3600 : 8000);
  } else if (idleMood && !personality.returnGazeAt && now >= personality.nextGazeAt) {
    const positions = [
      [-44,-12], [44,8], [-34,14], [34,-10], [0,-16],
    ];
    [personality.gazeTargetX, personality.gazeTargetY] = positions[personality.gazeIndex % positions.length];
    personality.gazeIndex += 1;
    personality.returnGazeAt = now + randomBetween(mood === 'wondering' ? 1100 : 650, mood === 'wondering' ? 1800 : 950);
  }
  let lookX = moving ? clamp(angular * 2.7, -52, 52) : idleMood ? personality.gazeTargetX : 0;
  let lookY = idleMood ? personality.gazeTargetY : 0;
  if (moving && Number(motion?.linear_x) > 0.01) lookY = -10;
  if (armMoving && pose?.available && !moving) {
    lookX = clamp(Number(pose.position_m?.[1]) * 75, -8, 8);
    lookY = clamp((0.27 - Number(pose.position_m?.[2])) * 45, -6, 6);
  }
  personality.gazeTargetX = lookX;
  personality.gazeTargetY = lookY;
  applyGaze(face, lookX, lookY, moving || speaking || armMoving || commandHappy);
  if (face.dataset.mood !== mood) face.dataset.mood = mood;
  const gazeDirection = lookX < -12 ? 'left' : lookX > 12 ? 'right' : 'center';
  if (face.dataset.gaze !== gazeDirection) face.dataset.gaze = gazeDirection;
  updateExpression(face, mood, now, angular);
  face.classList.toggle('show-caption', speaking || retainSpeech);
  if ($('face-state-text').textContent !== state) $('face-state-text').textContent = state;
  if ($('speech-text').textContent !== message) $('speech-text').textContent = message;
  $('speech-card').classList.toggle('long-speech', message.length > 120);
  $('speech-card').classList.toggle('very-long-speech', message.length > 240);
  setTextIfChanged('overview-battery', lastBatteryPercent == null ? '—%' : `${lastBatteryPercent}%`);
  setTextIfChanged('overview-speed', motion?.available ? `${linear.toFixed(2)} m/s` : '— m/s');
  setTextIfChanged('overview-arm', telemetry?.joints?.available ? (armMoving ? 'MOVING' : 'READY') : 'WAITING');
}

function wakePersonality() {
  personality.lastActivityAt = Date.now();
  if (personality.eyesSleeping) return;
  if (personality.lastTelemetry) updatePersonality(personality.lastTelemetry);
}

function setEyesSleeping(sleeping, now = Date.now()) {
  const dashboard = document.querySelector('.dashboard');
  const powerButton = $('power-button');
  const face = $('robot-face');
  personality.eyesSleeping = Boolean(sleeping);
  dashboard.dataset.eyesPower = personality.eyesSleeping ? 'sleep' : 'awake';
  powerButton.setAttribute('aria-pressed', String(personality.eyesSleeping));
  powerButton.setAttribute('aria-label', personality.eyesSleeping ? 'Wake eyes' : 'Put eyes to sleep');
  setPowerSprite(false);
  if (personality.eyesSleeping) {
    personality.manualExpressionUntil = Number.POSITIVE_INFINITY;
    face.dataset.mood = 'sleeping';
    showExpression(face, 'closed', 0, now);
    personality.lastMood = 'sleeping';
  } else {
    personality.manualExpressionUntil = 0;
    personality.nextBlinkAt = now + randomBetween(3200, 5200);
    personality.nextIdleExpressionAt = now + randomBetween(8000, 13000);
    face.dataset.mood = 'awake';
    showExpression(face, 'happy', 900, now);
    personality.lastMood = 'awake';
    if (personality.lastTelemetry) updatePersonality(personality.lastTelemetry);
  }
}

function beginEyePress(eye, event) {
  event?.preventDefault?.();
  event?.stopPropagation?.();
  const now = Date.now();
  if (event?.type === 'pointerdown') personality.ignoreEyeClickUntil = now + 800;
  if (personality.eyesSleeping) setEyesSleeping(false, now);
  wakePersonality();
  eye.dataset.pressedAt = String(now);
  eye.classList.add('is-pressed');
  if (event?.pointerId != null) eye.setPointerCapture?.(event.pointerId);
}

function endEyePress(eye, event) {
  event?.preventDefault?.();
  event?.stopPropagation?.();
  if (event?.type?.startsWith('pointer')) personality.ignoreEyeClickUntil = Date.now() + 800;
  const pressedAt = Number(eye.dataset.pressedAt) || Date.now();
  // Even a very quick tap remains a clearly visible dash for a moment.
  const delay = Math.max(0, 240 - (Date.now() - pressedAt));
  setTimeout(() => {
    eye.classList.remove('is-pressed');
    delete eye.dataset.pressedAt;
  }, delay);
}

function clickEye(eye, event) {
  if (Date.now() < personality.ignoreEyeClickUntil) {
    event?.preventDefault?.();
    return;
  }
  beginEyePress(eye, event);
  endEyePress(eye, event);
}

function updateTelemetry(telemetry) {
  const live = telemetry && telemetry.available;
  const joints = telemetry?.joints;
  const jointLive = live && joints?.available;
  const overview = document.querySelector('.dashboard')?.dataset.view === 'overview';
  const battery = telemetry?.battery;
  if (jointLive) {
    const currentJoints = joints.values.map((joint) => Number(joint.degrees));
    if (personality.lastJoints && currentJoints.some((value, index) => Math.abs(value - personality.lastJoints[index]) > 0.25)) {
      personality.armMovingUntil = Date.now() + 1400;
    }
    personality.lastJoints = currentJoints;
    setRobotPose(currentJoints);
  }

  if (overview) {
    if (battery?.available) {
      lastBatteryPercent = setBatteryKnob(battery.percent);
      lastBatteryVoltage = Number.isFinite(Number(battery.voltage)) ? Number(battery.voltage) : lastBatteryVoltage;
    }
    updatePersonality(telemetry);
    return;
  }

  $('joint-status').textContent = jointLive ? 'LIVE' : 'WAITING';
  $('joint-status').classList.toggle('offline', !jointLive);
  for (let index = 0; index < 6; index += 1) {
    setTelemetryValue(`joint-${index + 1}`, jointLive ? joints.values[index]?.degrees : null);
  }

  const pose = telemetry?.end_effector;
  const poseLive = live && pose?.available;
  ['x','y','z'].forEach((axis, index) => setTelemetryValue(`pose-${axis}`, poseLive ? pose.position_m[index] : null, 3));
  ['roll','pitch','yaw'].forEach((axis, index) => setTelemetryValue(`pose-${axis}`, poseLive ? pose.orientation_deg[index] : null));

  const motion = telemetry?.motion;
  setTelemetryValue('linear-speed', live && motion?.available ? motion.linear_mps : null, 2);
  setTelemetryValue('angular-speed', live && motion?.available ? motion.angular_dps : null);

  const batteryLive = live && battery?.available;
  if (batteryLive) {
    lastBatteryPercent = setBatteryKnob(battery.percent);
    lastBatteryVoltage = Number.isFinite(Number(battery.voltage)) ? Number(battery.voltage) : lastBatteryVoltage;
  }
  const displayBatteryPercent = lastBatteryPercent;
  const displayBatteryVoltage = lastBatteryVoltage;
  $('battery-percent').textContent = displayBatteryPercent == null ? '—' : displayBatteryPercent;
  $('battery-voltage').textContent = Number.isFinite(displayBatteryVoltage) ? `${displayBatteryVoltage.toFixed(2)} V` : '— V';
  $('battery-meter').style.width = `${displayBatteryPercent == null ? 0 : displayBatteryPercent}%`;
  $('battery-caption').textContent = batteryLive ? 'Estimated from live pack voltage' : displayBatteryPercent == null ? 'Waiting for /battery' : 'Showing last battery estimate';
  updatePersonality(telemetry);
}

async function refreshTelemetry() {
  try {
    const response = await fetch('/api/telemetry', {cache:'no-store'});
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    queueTelemetryRender(await response.json());
  } catch (error) {
    queueTelemetryRender(null);
  }
}

function telemetryRefreshDelay() {
  if (document.querySelector('.dashboard')?.dataset.view !== 'overview') return 1000;
  const active = ['speaking', 'moving', 'command', 'arm'].includes(personality.lastMood);
  // A CRT repaint is expensive on WebKit2GTK. During quiet periods we sample
  // ROS slowly; recent activity gets a faster, still non-overlapping cadence.
  return active ? 900 : 2500;
}

function scheduleTelemetryRefresh() {
  refreshTelemetry().finally(() => {
    window.setTimeout(scheduleTelemetryRefresh, telemetryRefreshDelay());
  });
}

function startTelemetryStream() {
  if (typeof EventSource === 'undefined') {
    scheduleTelemetryRefresh();
    return;
  }
  const stream = new EventSource('/api/telemetry/stream');
  stream.onmessage = (event) => {
    try { queueTelemetryRender(JSON.parse(event.data)); } catch (error) { /* ignore malformed event */ }
  };
  stream.onerror = () => {
    stream.close();
    window.setTimeout(scheduleTelemetryRefresh, 2000);
  };
}

let displayedUptime = 0;
async function refresh() {
  const refreshButton = $('refresh-button');
  refreshButton.classList.add('loading');
  refreshButton.disabled = true;
  try {
    const response = await fetch('/api/status', {cache:'no-store'});
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const data = await response.json();
    const sys = data.system;
    const tegra = sys.tegrastats || {};
    const tegraLive = Boolean(tegra.available);
    const tegraTemperatures = Object.values(tegra.temperatures_c || {}).map(Number).filter(Number.isFinite);
    const displayedTemperature = tegraTemperatures.length ? Math.max(...tegraTemperatures) : sys.temperature;
    const displayedCpu = tegraLive ? Number(tegra.cpu_percent) : Number(sys.cpu_percent);
    personality.temperature = displayedTemperature;
    displayedUptime = sys.uptime_seconds;
    if (document.querySelector('.dashboard')?.dataset.view === 'overview') {
      queueTelemetryRender(data.telemetry);
      return;
    }
    $('robot-name').textContent = data.robot.name;
    $('robot-serial').textContent = data.robot.serial;
    $('software').textContent = data.robot.software;
    $('temperature').textContent = displayedTemperature ?? '—';
    $('temp-meter').style.width = `${Math.min(displayedTemperature ?? 0, 100)}%`;
    $('temp-caption').textContent = displayedTemperature == null ? 'Thermal sensor unavailable' : tegraLive ? `TJ ${tegra.temperatures_c?.tj ?? '—'}° · GPU ${tegra.temperatures_c?.gpu ?? '—'}° · CPU ${tegra.temperatures_c?.cpu ?? '—'}°` : displayedTemperature < 70 ? 'Thermals within nominal range' : 'Elevated temperature detected';
    $('cpu').textContent = Number.isFinite(displayedCpu) ? Math.round(displayedCpu) : '—';
    $('cpu-meter').style.width = `${Number.isFinite(displayedCpu) ? clamp(displayedCpu, 0, 100) : 0}%`;
    const cores = Array.isArray(tegra.cpu_cores) ? tegra.cpu_cores : [];
    for (let index = 0; index < 6; index += 1) {
      const core = cores[index];
      const coreElement = $(`core-${index + 1}`);
      coreElement.style.setProperty('--core-load', `${core?.online ? clamp(Number(core.percent), 0, 100) : 0}%`);
      coreElement.classList.toggle('offline', Boolean(core && !core.online));
      coreElement.dataset.value = core?.online ? `${core.percent}%` : 'OFF';
      coreElement.setAttribute('aria-label', core?.online ? `Core ${index + 1}, ${core.percent} percent at ${core.mhz} megahertz` : `Core ${index + 1}, offline`);
      coreElement.title = core?.online ? `Core ${index + 1}: ${core.percent}% at ${core.mhz} MHz` : `Core ${index + 1}: offline`;
    }
    const onlineCores = cores.filter((core) => core.online);
    const peakClock = onlineCores.length ? Math.max(...onlineCores.map((core) => Number(core.mhz) || 0)) : 0;
    $('cpu-clock').textContent = tegraLive ? `${onlineCores.length} CORES · ${peakClock} MHz` : 'SYSTEM LOAD';
    const gpu = tegraLive ? Number(tegra.gpu_percent) : NaN;
    $('gpu').textContent = Number.isFinite(gpu) ? Math.round(gpu) : '—';
    $('gpu-meter').style.width = `${Number.isFinite(gpu) ? clamp(gpu, 0, 100) : 0}%`;
    $('gpu-caption').textContent = tegraLive ? `GPU ${tegra.temperatures_c?.gpu ?? '—'}°C · Live tegrastats` : 'Waiting for tegrastats…';
    $('memory').textContent = sys.memory.percent;
    $('memory-detail').textContent = `${sys.memory.used_gb} / ${sys.memory.total_gb} GB`;
    setRing('memory-ring', sys.memory.percent);
    $('swap-detail').textContent = tegra.swap ? `SWAP ${tegra.swap.used_mb} / ${tegra.swap.total_mb} MB` : 'SWAP — / — MB';
    $('disk').textContent = sys.disk_percent;
    $('disk-detail').textContent = `${sys.disk_free_gb} GB FREE`;
    setRing('disk-ring', sys.disk_percent);
    const jetsonPower = sys.jetson_power || {};
    const powerLive = Boolean(jetsonPower.available);
    $('jetson-power').textContent = powerLive ? Number(jetsonPower.power_w).toFixed(2) : '—';
    $('jetson-voltage').textContent = powerLive ? `${Number(jetsonPower.voltage_v).toFixed(3)} V` : '— V';
    $('jetson-current').textContent = powerLive ? `${Math.round(jetsonPower.current_ma)} mA` : '— mA';
    const rails = tegra.power_rails || {};
    $('cpu-gpu-power').textContent = rails.VDD_CPU_GPU_CV ? `${(rails.VDD_CPU_GPU_CV.current_mw / 1000).toFixed(2)} W` : '— W';
    $('soc-power').textContent = rails.VDD_SOC ? `${(rails.VDD_SOC.current_mw / 1000).toFixed(2)} W` : '— W';
    const network = data.network || {};
    const wifi = network.wifi || {};
    const networkOnline = Boolean(network.online);
    $('hostname').textContent = (network.hostname || '—').toUpperCase();
    $('network-state').textContent = networkOnline ? String(network.connection || 'ONLINE').toUpperCase() : 'OFFLINE';
    $('network-state').style.color = networkOnline ? 'var(--mint)' : 'var(--amber)';
    $('network-interface').textContent = network.interface || '—';
    $('network-link').textContent = networkOnline
      ? `${String(network.connection || 'LINK').toUpperCase()}${network.speed_mbps ? ` · ${network.speed_mbps} Mbps` : ''}`
      : '—';
    $('ip').textContent = network.ip || 'Offline';
    $('wifi-state').textContent = wifi.connected ? 'CONNECTED' : wifi.available ? 'DISCONNECTED' : 'UNAVAILABLE';
    $('wifi-state').style.color = wifi.connected ? 'var(--mint)' : 'var(--amber)';
    $('wifi-ssid').textContent = wifi.ssid || '—';
    const signalPercent = Number(wifi.signal_percent);
    const signalDbm = Number(wifi.signal_dbm);
    $('wifi-signal-text').textContent = wifi.connected && Number.isFinite(signalPercent)
      ? `${Math.round(signalPercent)}%${Number.isFinite(signalDbm) ? ` · ${Math.round(signalDbm)} dBm` : ''}`
      : '—';
    $('wifi-signal').dataset.level = wifi.connected && Number.isFinite(signalPercent)
      ? String(Math.max(1, Math.min(4, Math.ceil(signalPercent / 25))))
      : '0';
    $('connectivity-dot').classList.toggle('offline', !networkOnline);
    $('ros-nodes').textContent = data.ros.nodes;
    $('ros-state').textContent = data.ros.online ? 'ONLINE' : 'STANDBY';
    $('ros-state').style.color = data.ros.online ? 'var(--mint)' : 'var(--amber)';
    $('overall-state').textContent = data.ros.online ? 'SYSTEM READY' : 'SYSTEM STANDBY';
    $('last-sync').textContent = `SYNC ${new Date(data.timestamp * 1000).toLocaleTimeString([], {hour12:false})}`;
    updateTelemetry(data.telemetry);
  } catch (error) {
    $('overall-state').textContent = 'TELEMETRY OFFLINE';
    $('last-sync').textContent = 'RECONNECTING…';
  } finally {
    refreshButton.classList.remove('loading');
    refreshButton.disabled = false;
  }
}

function statusRefreshDelay() {
  return document.querySelector('.dashboard')?.dataset.view === 'overview' ? 15000 : 5000;
}

function scheduleStatusRefresh() {
  refresh().finally(() => {
    window.setTimeout(scheduleStatusRefresh, statusRefreshDelay());
  });
}

function initializeDashboard() {
  const dashboard = document.querySelector('.dashboard');
  dashboard.dataset.view = 'overview';
  dashboard.dataset.eyesPower = 'awake';
  preloadSpriteAssets();
  setPowerSprite(false);
  setEyesSprite(false);
  setStatusSprite(false);
  document.querySelectorAll('.nav-button').forEach((button) => {
    button.addEventListener('click', () => {
      wakePersonality();
      dashboard.dataset.view = button.dataset.view;
      if (button.dataset.view === 'status') refresh();
      setEyesSprite(false);
      setStatusSprite(false);
      document.querySelectorAll('.nav-button').forEach((item) => {
        const active = item === button;
        item.classList.toggle('active', active);
        item.setAttribute('aria-pressed', String(active));
      });
    });
  });
  document.addEventListener('pointerdown', wakePersonality, {passive:true});
  document.querySelectorAll('.eye-slot').forEach((eye) => {
    eye.addEventListener('pointerdown', (event) => beginEyePress(eye, event));
    eye.addEventListener('pointerup', (event) => endEyePress(eye, event));
    eye.addEventListener('pointercancel', (event) => endEyePress(eye, event));
    eye.addEventListener('click', (event) => clickEye(eye, event));
    eye.addEventListener('keydown', (event) => {
      if ((event.key === 'Enter' || event.key === ' ') && !event.repeat) beginEyePress(eye, event);
    });
    eye.addEventListener('keyup', (event) => {
      if (event.key === 'Enter' || event.key === ' ') endEyePress(eye, event);
    });
  });
  const statusButton = document.querySelector('.nav-button[data-view="status"]');
  if (statusButton) {
    statusButton.addEventListener('pointerdown', () => {
      if (dashboard.dataset.view === 'overview') setStatusSprite(true);
    });
    ['pointerup', 'pointercancel', 'pointerleave', 'blur'].forEach((eventName) => {
      statusButton.addEventListener(eventName, () => setStatusSprite(false));
    });
  }
  $('power-button').addEventListener('pointerdown', (event) => {
    event.stopPropagation();
    setPowerSprite(true);
  });
  ['pointerup', 'pointercancel', 'pointerleave', 'blur'].forEach((eventName) => {
    $('power-button').addEventListener(eventName, () => setPowerSprite(false));
  });
  $('power-button').addEventListener('click', (event) => {
    event.preventDefault();
    event.stopPropagation();
    setEyesSleeping(!personality.eyesSleeping);
  });
  $('refresh-button').addEventListener('click', refresh);
  $('exit-button').addEventListener('click', () => $('exit-dialog').showModal());
  $('cancel-exit').addEventListener('click', () => $('exit-dialog').close());
  $('exit-dialog').addEventListener('click', (event) => {
    if (event.target === $('exit-dialog')) $('exit-dialog').close();
  });
  $('confirm-exit').addEventListener('click', async () => {
    $('confirm-exit').disabled = true;
    $('confirm-exit').textContent = 'EXITING…';
    try {
      await fetch('/api/exit', {method:'POST'});
    } catch (error) {
      $('exit-dialog').close();
    }
  });

  updateClock();
  scheduleStatusRefresh();
  setInterval(updateClock, 1000);
  setInterval(() => {
    displayedUptime += 1;
    if (dashboard.dataset.view !== 'overview') setTextIfChanged('uptime', formatUptime(displayedUptime));
  }, 1000);
  startTelemetryStream();
}

if (typeof document !== 'undefined') initializeDashboard();

if (typeof module !== 'undefined' && module.exports) {
  module.exports = {
    clamp,
    formatUptime,
    parseRobotPose: (joints) => {
      setRobotPose(joints);
      return [...robotAnimation.target];
    },
    randomBetween,
    animationBlend,
    showExpression,
    setEyesSleeping,
    setBatteryKnob,
    batteryKnobRotation,
    assetUrl,
    preloadSpriteAssets,
    CRT_SPRITES,
  };
}
