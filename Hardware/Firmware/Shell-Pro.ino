// Shell-Pro v0.52 | Arduino Uno + CNC Shield V3
// G0 = fully closed (0 mm). G90 = fully open (50 mm).
// Start fully closed. No automatic gripper homing.
// 265 full steps per stroke. DEG fields use the logical G scale.
// URY high closes, low opens. Joystick motor direction preserved from v0.50.
// Joystick and G+ / G- jogs have no travel limits.
// S or SW during a serial jog sets the stop position as G0.
// Send HELP at 115200 baud with a newline.
// PING reports a command count and uptime. TEST90 checks a virtual stroke.
// All TX uses the foreground UART writer. Keep Serial for receive only.

#include <Arduino.h>
#include <avr/pgmspace.h>
#if !defined(__AVR_ATmega328P__) || F_CPU != 16000000UL
#error "Shell-Pro needs the classic 16 MHz ATmega328P Arduino Uno (Uno R3)."
#endif

#include <ctype.h>
#include <stdlib.h>
#include <string.h>

// -----------------------------------------------------------------------------
// CNC SHIELD V3 PIN MAP
// -----------------------------------------------------------------------------

const uint8_t X_STEP_PIN = 2;
const uint8_t X_DIR_PIN  = 5;

const uint8_t Y_STEP_PIN = 3;
const uint8_t Y_DIR_PIN  = 6;

const uint8_t Z_STEP_PIN = 4;
const uint8_t Z_DIR_PIN  = 7;

const uint8_t A_STEP_PIN = 12; // A-axis (gripper). Needs A jumpers set to D12/D13.
const uint8_t A_DIR_PIN  = 13; // Note: D13 also drives the on-board LED.

const uint8_t ENABLE_PIN = 8;  // Active LOW, shared by all drivers
const uint8_t LIMIT_PIN  = 10; // Y+ on CNC Shield V3. HIGH = pressed = BELOW (NC wiring)

const uint8_t JOY_URX_PIN = A0; // Abort on CNC Shield V3: Z jog (v0.42)
const uint8_t JOY_URY_PIN = A1; // Hold on CNC Shield V3: gripper jog (v0.42)
const uint8_t JOY_SW_PIN  = 9;  // X+ on CNC Shield V3, active LOW: stop everything

const unsigned long SERIAL_BAUD = 115200UL;

// Serial.begin configures the Uno USART and the Arduino RX interrupt.
// All outgoing text goes to this Print sink, NEVER to Serial.write/print.
// Only loop() drains it, so no UART TX interrupt can cycle through old text.
// A line is visible only after LF. The indices advance linearly, never wrap.
// No UART wait, heap allocation or output from a timer interrupt.
class ShellOutput : public Print {
  static const uint16_t CAP = 512;
  uint8_t bytes[CAP];
  uint16_t sent = 0, complete = 0, end = 0;
  bool rejecting = false, midLine = false;

  void check() {
    if (sent <= complete && complete <= end && end <= CAP) return;
    sent = complete = end = 0;
    rejecting = false;
    ++lost;
  }
public:
  uint16_t lost = 0;
  using Print::write;

  uint16_t room() {
    check();
    return CAP - (end - sent);
  }

  // Reserve space for a stop or completion during a flood of status queries.
  // If necessary finish the current line and discard later queued lines.
  void priority(uint16_t needed) {
    if (room() >= needed) return;
    uint16_t keep = sent;
    if (midLine) {
      while (keep < complete && bytes[keep++] != '\n') {}
    }
    for (uint16_t i = keep; i < complete; ++i) if (bytes[i] == '\n') ++lost;
    end = complete = keep;
    rejecting = false;
  }

  size_t write(uint8_t c) override {
    check();
    if (!rejecting && end == CAP && sent != 0) {
      memmove(bytes, bytes + sent, end - sent);
      end -= sent;
      complete -= sent;
      sent = 0;
    }
    if (!rejecting && end == CAP) {
      end = complete;
      rejecting = true;
      ++lost;
    }
    if (!rejecting) bytes[end++] = c;
    if (c == '\n') {
      complete = end;
      rejecting = false;
    }
    return 1;
  }

  void pump() {
    check();
    if (UCSR0B & _BV(UDRIE0)) UCSR0B &= (uint8_t)~_BV(UDRIE0);
    if (sent == complete || !(UCSR0A & _BV(UDRE0))) return;
    uint8_t c = bytes[sent++];
    UDR0 = c;
    midLine = c != '\n';
    if (sent == end) sent = complete = end = 0;
  }
};

ShellOutput replies;
unsigned long commandCount = 0;
bool helpPending = false;
uint16_t helpOffset = 0;
bool testActive = false;
long testSavedSteps = 0;
unsigned long testStartMs = 0;
uint16_t testEdges = 0;

// -----------------------------------------------------------------------------
// MOTION CONFIGURATION
// -----------------------------------------------------------------------------

// Values carried forward from the recorded v0.14 configuration.
const unsigned long XY_HALF_PERIOD_US      = 2672UL;
const unsigned long XY_SLOW_HALF_PERIOD_US = XY_HALF_PERIOD_US * 3UL;

const bool INVERT_X_DIRECTION = true;
const bool INVERT_Y_DIRECTION = false;
const bool INVERT_Z_DIRECTION = false;

// In the recorded v0.14 direction mapping, HIGH means Z up.
const uint8_t Z_UP_DIR_LEVEL = HIGH;

const unsigned int DIR_SETTLE_US = 50;

// X/Y step rates (steps per second) derived from the half periods above.
// One step = two half periods (HIGH + LOW).
const float XY_RATE      = 500000.0f / (float)XY_HALF_PERIOD_US;      // ~187 steps/s
const float XY_SLOW_RATE = 500000.0f / (float)XY_SLOW_HALF_PERIOD_US; // ~62 steps/s

// X/Y acceleration / deceleration in steps/s^2 (0 -> full speed in ~0.47 s).
const float XY_ACCEL = 400.0f;

// X/Y start / stop rate. Motion starts at this rate and finishes
// deceleration here. Kept below the slow XY rate so Q commands also ramp.
const float MIN_RATE = 25.0f;

// -----------------------------------------------------------------------------
// Z AXIS CONFIGURATION (v0.45)
// -----------------------------------------------------------------------------

// v0.46 confirmed hardware: A4988 drivers with NO microstepping (full step),
// leadscrew 2 mm pitch / 8 mm lead, about 200 g lifted, 12 V supply.
// Speeds are set in mm/s and converted to steps here (25 full steps per mm).
// Full step is roughest at about 50-200 steps/s (resonance: every 1.8 deg step
// jolts the axis and rings). Z therefore starts at 150 steps/s, accelerates
// through that range in about 0.15 s, and cruises above it at 375 steps/s.
// If microstepping jumpers are fitted later, set Z_MICROSTEP to match them.
const uint16_t Z_MOTOR_FULL_STEPS_PER_REV = 200;
const uint8_t  Z_MICROSTEP = 1;   // 1 = full step (no jumpers)
const float    Z_LEAD_MM_PER_REV = 8.0f;
const float    Z_STEPS_PER_MM =
  (float)Z_MOTOR_FULL_STEPS_PER_REV * (float)Z_MICROSTEP / Z_LEAD_MM_PER_REV;  // 25

// HU and HD use the SAME profile on purpose: the PC app runs HU for as long
// as HD took (AUTO_PICKUP_HU_SCALE = 1.0), so the lift returns the full way.
const float Z_SPEED_MM_S       = 15.0f;  // Top speed, above the rough range (Shell 1.5 speed)
const float Z_JOY_SPEED_MM_S   = 15.0f;  // Joystick top speed
const float Z_START_SPEED_MM_S = 6.0f;   // Every Z move starts and ends here
const float Z_ACCEL_MM_S2      = 60.0f;  // Speed-up: through the rough range in ~0.15 s
const float Z_DECEL_MM_S2      = 60.0f;  // Slow-down for a normal stop or reversal

const float Z_TOP_RATE   = Z_SPEED_MM_S * Z_STEPS_PER_MM;        // 375 steps/s
const float Z_JOY_RATE   = Z_JOY_SPEED_MM_S * Z_STEPS_PER_MM;    // 375 steps/s
const float Z_START_RATE = Z_START_SPEED_MM_S * Z_STEPS_PER_MM;  // 150 steps/s
const float Z_ACCEL_RATE = Z_ACCEL_MM_S2 * Z_STEPS_PER_MM;       // 1500 steps/s^2
const float Z_DECEL_RATE = Z_DECEL_MM_S2 * Z_STEPS_PER_MM;       // 1500 steps/s^2

// -----------------------------------------------------------------------------
// A-AXIS GRIPPER CONFIGURATION
// Ramp based on Shell 1.5 (HOS repo, Hardware/Firmware/Shell_1.5.ino).
// -----------------------------------------------------------------------------

// Steps per revolution = motor full steps x microstepping (no gearing).
// Shell 1.5: 200-step motor, full step. Change these to match your hardware.
const uint16_t A_MOTOR_FULL_STEPS_PER_REV = 200;
const uint8_t  A_MICROSTEP = 1;   // 1 = full step (no jumpers)
const long A_STEPS_PER_REV = (long)A_MOTOR_FULL_STEPS_PER_REV * A_MICROSTEP;

// Shell 1.5 ramp: step delay goes linearly from START to CRUISE over the
// first A_ACCEL_STEPS steps, and back from CRUISE to START over the last
// A_ACCEL_STEPS steps. Short moves use half the move for each ramp.
// The delay is applied to both the HIGH and the LOW half of each step.
// v0.30: 2x slower than v0.29 (start 25 steps/s before the direction factor).
// v0.33: more acceleration. Start/stop speed unchanged (gentle contact), peak
// mid-move speed 2x higher. Speed range 2:1 -> 4:1.
const unsigned long A_START_STEP_DELAY_US  = 20000UL;
// v0.34: 3x more acceleration (avg 6.3 -> 19.2 steps/s^2).
// v0.35: with the 15 deg ramp, cruise is reached: peak ~69 steps/s.
// v0.36: slower top speed, ~21 steps/s (was ~69).
const unsigned long A_CRUISE_STEP_DELAY_US = 6000UL;

// Ramp length in motor degrees, converted to steps.
// v0.30-v0.34: 45 deg (25 steps), speed changed on every step of a full move.
// v0.35: 15 deg (8 steps) for ~4x more acceleration. Speeds up over the
// first 15 deg, cruises, slows down over the last 15 deg. Moves of 30 deg or
// less still change speed on every step (Shell 1.5 half-move rule).
// v0.36: 2 deg (1 step): one slow start step, then straight to cruise;
// one slow final step at the end. Sharpest speed-up and slow-down.
const unsigned long A_ACCEL_DEG = 2;
const unsigned long A_ACCEL_STEPS = (A_ACCEL_DEG * A_STEPS_PER_REV + 180L) / 360L;

// Speed factor per direction (every delay is multiplied by it; higher = slower).
// Both directions 4x slower (v0.31). Closing slowly gives more torque and a
// gentler hit on the object.
const uint8_t A_TOWARD_HIGHER_ANGLE_FACTOR = 4;  // Opening, toward G90
const uint8_t A_TOWARD_LOWER_ANGLE_FACTOR  = 4;  // Closing, toward G0

// Shell 1.5: DIR setup time before the first step of a move.
const unsigned int A_DIR_SETUP_US = 100;

const float A_MIN_DEG     = 0.0f;   // G0  = closed (0 mm)
const float A_MAX_DEG     = 90.0f;  // G90 = open (50 mm)
const float A_STARTUP_DEG = 0.0f;   // Assumed position at power-on/reset (fully closed)

// Set true if G90 turns the gripper the wrong way.
const bool INVERT_A_DIRECTION = false;

// -----------------------------------------------------------------------------
// LIMIT SWITCH CONFIGURATION
// -----------------------------------------------------------------------------

// Reported BELOW/ABOVE state changes only after this much stable reading.
// The Z-down stop itself does not wait for this (it is immediate).
const unsigned long LIMIT_STABLE_TIME_MS = 20UL;

// v0.42: switch type. LOW = normally-open switch wired C + NO (pressed
// pulls D10 to GND). Use HIGH for a normally-closed switch wired C + NC.
// If READ says PRESSED while the switch is not touched, change this.
const uint8_t LIMIT_PRESSED_LEVEL = HIGH;  // v0.43: swapped (D10 HIGH = BELOW)
const unsigned long LIMIT_SAMPLE_INTERVAL_MS = 0UL; // 0 = read on every loop (fastest stop)

// -----------------------------------------------------------------------------
// JOYSTICK CONFIGURATION
// -----------------------------------------------------------------------------

// Set false if no joystick is connected (floating inputs can cause motion).
const bool JOYSTICK_ENABLED = true;

const int JOY_X_CENTER = 512;
const int JOY_Y_CENTER = 512;
const int JOY_DEADZONE = 150;   // Counts from centre before the stick counts as moved

// URY high closes toward G0, low opens toward G90.
const bool JOY_INVERT_GRIPPER = true;
// v0.42 default: URX low = Z up, URX high = Z down.
const bool JOY_INVERT_Z = false;

const unsigned long JOY_SAMPLE_INTERVAL_MS = 5UL;

// SW stop: pressing SW stops everything. SW counts as released again after
// this long of continuous release (stops bounce from re-triggering).
const bool JOY_SW_STOP_ENABLED = true;

// v0.41: false = the joystick prints nothing (SW stop, ready/centre state,
// joystick Z stops and blocks). Serial commands and JREAD still reply.
const bool JOY_MESSAGES = false;
const unsigned long JOY_SW_RELEASE_MS = 50UL;

// Live joystick readings for the PC app (same format as JREAD).
const bool JOY_STREAM = false;  // v0.39: off, joystick values are not printed
const int JOY_STREAM_DELTA = 8;                  // Counts of change that trigger a line
const unsigned long JOY_STREAM_MIN_MS = 100UL;   // At most 10 lines per second

// Gripper jog target distance. Refreshed while the stick is held, so the
// gripper keeps going for as long as it is held.
const long A_JOG_FAR_STEPS = 100000L;

// -----------------------------------------------------------------------------
// RUNTIME STATE
// -----------------------------------------------------------------------------

bool motionRunning = false;    // X/Y serial motion (main engine)

// Active X/Y motion
char activeAxis = 'X';
uint8_t activeStepPin = X_STEP_PIN;
uint8_t activeDirPin  = X_DIR_PIN;
bool activeDirLevel = LOW;     // Physical DIR pin level (after inversion)
bool activeSlow = false;
float activeAccel = XY_ACCEL;
float currentRate = 0.0f;      // steps/s
float targetRate = 0.0f;       // steps/s; 0 = decelerate to stop
bool stepState = LOW;
unsigned long lastStepMicros = 0;
unsigned long lastRampMicros = 0;

// Pending motion, started after the active motion has decelerated to a stop.
bool pendingValid = false;
char pendingAxis = 'X';
bool pendingDirLevel = LOW;
bool pendingSlow = false;
float pendingRate = 0.0f;

// Serial motion slot (one serial motion at a time, as before):
int8_t serialZCmd = 0;         // Current HU (+1) / HD (-1) / none (0). Kept until
                               // S, SW, the limit switch (HD) or another command.
int8_t pendingSerialZ = 0;     // HU/HD waiting for X/Y to slow to a stop first
bool xyWaitValid = false;      // X/Y waiting for a serial HU/HD to slow to a stop
char xyWaitAxis = 'X';
bool xyWaitDirLevel = LOW;
float xyWaitRate = 0.0f;
bool xyWaitSlow = false;

// A-axis gripper state (independent of the XYZ engine above)
bool aRunning = false;
long aPositionSteps = 0;       // Tracked in software, counted on each rising edge
long aTargetSteps = 0;
long aLimitSteps = 0;          // Farthest point allowed in the current direction
int8_t aMoveDir = 0;           // +1 toward higher angle, -1 toward lower, 0 idle
bool aStepState = LOW;
unsigned long aStepIndex = 0;  // Steps done in this move (Shell 1.5 "fromStart")
unsigned long aLevel = 0;      // Ramp position of the last step
bool aReversing = false;       // Decelerating before a direction change
unsigned long aDecelLeft = 0;  // Steps left in that deceleration
unsigned long aHalfUs = 0;     // Current HIGH/LOW half duration
unsigned long aLastStepMicros = 0;
bool aSerialJog = false;           // v0.47: G+ / G- jog in progress
bool aZeroedByStop = false;        // v0.48: the last stop re-zeroed the gripper
bool aSerialTargetValid = false;   // A G move is in progress (resumes after a jog)
long aSerialTargetSteps = 0;

// Limit switch state
bool limitRawPressed = false;    // Latest single reading
bool zBelow = false;             // Debounced: true = BELOW (pressed)
bool limitCandidateActive = false;
unsigned long limitCandidateSinceMs = 0;
unsigned long lastLimitSampleMs = 0;

// Z engine (v0.45): serial HU/HD and the joystick share it.
int8_t joyZCmd = 0;              // +1 up / -1 down while the stick is held, else 0
bool joyZBlockedReported = false;
bool zRunning = false;           // Z step timer running
bool zUp = true;                 // Current Z direction
float zRate = 0.0f;              // steps/s
float zTargetRate = 0.0f;        // 0 = slow down to a stop
unsigned long zLastRampMicros = 0;

// Shared with the Timer1 interrupt.
volatile uint16_t zIsrTicks = 1999;       // Timer ticks (0.5 us) per step, minus 1
volatile bool zIsrCheckLimit = false;     // true while moving down
volatile bool zIsrLimitStop = false;      // set when the interrupt stopped Z at BELOW
volatile uint32_t zIsrSteps = 0;          // Z steps made (for STATUS)

// Joystick state
bool joyRequireNeutral = true;   // Stick must be centred before it is used
bool joyNeutralReported = false;
unsigned long joyLastSampleMs = 0;
int joyUrx = 512;
int joyUry = 512;
bool joySwPressed = false;
int8_t joyGripDir = 0;           // Current gripper jog: +1, -1, 0 none

// SW stop state
bool joySwStopLatched = false;   // Set on press; cleared after a stable release
unsigned long joySwReleasedSinceMs = 0;

// Joystick stream state
int joyStreamUrx = -1000;
int joyStreamUry = -1000;
bool joyStreamSw = false;
bool joyStreamReady = false;
unsigned long joyStreamLastMs = 0;

char commandBuffer[40];
uint8_t commandLength = 0;

// Defined below and also called by the limit switch code.
void stopXY();
void zLimitStopped();

// -----------------------------------------------------------------------------
// LIMIT SWITCH READING
// -----------------------------------------------------------------------------

bool readLimitPressed() {
  return digitalRead(LIMIT_PIN) == LIMIT_PRESSED_LEVEL;
}

void printLimitTransition(bool below) {
  replies.print(F("LIMIT_CHANGED:"));
  replies.print(below ? F("PRESSED") : F("RELEASED"));
  replies.print(F(" | POSITION:"));
  replies.println(below ? F("BELOW") : F("ABOVE"));
}

// Debounce: the reported state changes only after LIMIT_STABLE_TIME_MS of
// continuous opposite readings. Any bounce back restarts the wait.
void updateLimitState(bool pressed) {
  if (pressed == zBelow) {
    limitCandidateActive = false;
    return;
  }
  unsigned long now = millis();
  if (!limitCandidateActive) {
    limitCandidateActive = true;
    limitCandidateSinceMs = now;
    return;
  }
  if ((unsigned long)(now - limitCandidateSinceMs) >= LIMIT_STABLE_TIME_MS) {
    zBelow = pressed;
    limitCandidateActive = false;
    printLimitTransition(zBelow);
  }
}

void sampleLimitSwitch(bool force) {
  unsigned long now = millis();
  if (!force && LIMIT_SAMPLE_INTERVAL_MS > 0UL &&
      (unsigned long)(now - lastLimitSampleMs) + 1UL <= LIMIT_SAMPLE_INTERVAL_MS) {
    return;
  }
  lastLimitSampleMs = now;
  limitRawPressed = readLimitPressed();

  // Fail-safe stop: Z down stops on the first pressed reading, without
  // waiting for the debounce. A bounce can stop Z early, never late.
  // (The Z step interrupt also checks the switch before every down step.)
  if (limitRawPressed && zRunning && !zUp) zLimitStopped();

  updateLimitState(limitRawPressed);
}

// Returns true when Z down is allowed at this moment.
bool zDownAllowed() {
  sampleLimitSwitch(true);
  return !limitRawPressed && !zBelow;
}

// -----------------------------------------------------------------------------
// MOTION CONTROL
// -----------------------------------------------------------------------------

void stopXY() {
  motionRunning = false;
  pendingValid = false;
  pendingSerialZ = 0;
  currentRate = 0.0f;
  targetRate = 0.0f;
  stepState = LOW;
  digitalWrite(X_STEP_PIN, LOW);
  digitalWrite(Y_STEP_PIN, LOW);
}

void axisPins(char axis, uint8_t &stepPin, uint8_t &dirPin) {
  if (axis == 'Y') { stepPin = Y_STEP_PIN; dirPin = Y_DIR_PIN; }
  else             { stepPin = X_STEP_PIN; dirPin = X_DIR_PIN; }
}

// Start an X/Y motion from standstill. DIR is only ever changed here, while
// the step output is LOW and the motor is stopped.
void beginMotion(char axis, bool dirLevel, float rate, bool slow) {
  uint8_t stepPin, dirPin;
  axisPins(axis, stepPin, dirPin);

  digitalWrite(X_STEP_PIN, LOW);
  digitalWrite(Y_STEP_PIN, LOW);
  digitalWrite(dirPin, dirLevel ? HIGH : LOW);
  delayMicroseconds(DIR_SETTLE_US);

  activeAxis = axis;
  activeStepPin = stepPin;
  activeDirPin = dirPin;
  activeDirLevel = dirLevel;
  activeSlow = slow;
  activeAccel = XY_ACCEL;
  targetRate = rate;
  currentRate = rate < MIN_RATE ? rate : MIN_RATE;
  stepState = LOW;
  lastStepMicros = micros();
  lastRampMicros = lastStepMicros;
  motionRunning = true;
}

// True while Z is still moving for a serial HU/HD (not under the joystick).
bool zSerialMoving() {
  return zRunning && joyZCmd == 0;
}

// Request an X/Y motion. Serial commands share one serial motion: a new one
// replaces the old one, in the same order as before:
//   - idle: start immediately with acceleration
//   - same axis + same direction: change target speed, keep moving
//   - otherwise (including a running HU/HD): slow to a stop, then start
void requestMotion(char axis, bool dirLevel, float rate, bool slow) {
  pendingSerialZ = 0;   // A newer X/Y command replaces a waiting HU/HD

  if (serialZCmd != 0 || xyWaitValid) {
    // HU/HD is the current serial motion: end it, start X/Y once Z stops.
    serialZCmd = 0;
    if (zSerialMoving()) {
      xyWaitValid = true;
      xyWaitAxis = axis;
      xyWaitDirLevel = dirLevel;
      xyWaitRate = rate;
      xyWaitSlow = slow;
      return;
    }
    xyWaitValid = false;
  }

  if (!motionRunning) {
    beginMotion(axis, dirLevel, rate, slow);
    return;
  }

  if (axis == activeAxis && dirLevel == activeDirLevel) {
    pendingValid = false;
    targetRate = rate;
    activeSlow = slow;
    return;
  }

  pendingValid = true;
  pendingAxis = axis;
  pendingDirLevel = dirLevel;
  pendingRate = rate;
  pendingSlow = slow;
  targetRate = 0.0f;  // Decelerate, then start the pending motion.
}

void startXY(char axis, bool positiveDirection, bool slow) {
  float rate = slow ? XY_SLOW_RATE : XY_RATE;
  if (axis == 'X') {
    // R = LOW, L = HIGH before direction inversion.
    bool dir = positiveDirection ? LOW : HIGH;
    if (INVERT_X_DIRECTION) dir = !dir;
    requestMotion('X', dir, rate, slow);
    replies.print(positiveDirection ? F("RUN:X_RIGHT") : F("RUN:X_LEFT"));
  } else if (axis == 'Y') {
    // U = LOW, D = HIGH before direction inversion.
    bool dir = positiveDirection ? LOW : HIGH;
    if (INVERT_Y_DIRECTION) dir = !dir;
    requestMotion('Y', dir, rate, slow);
    replies.print(positiveDirection ? F("RUN:Y_UP") : F("RUN:Y_DOWN"));
  }
  replies.println(slow ? F("_SLOW") : F(""));
}

void zStopNow();

// Serial HU / HD. Accepted even while the joystick holds Z: it then runs
// when the stick is released.
void startZ(bool up) {
  if (!up && !zDownAllowed()) {
    // Refuse HD while the limit switch is pressed (BELOW). As before, this
    // also ends the current serial motion.
    stopXY();
    xyWaitValid = false;
    if (zSerialMoving()) zStopNow();
    serialZCmd = 0;
    replies.println(F("BLOCKED:ALREADY_AT_DOWN_POSITION"));
    return;
  }

  int8_t cmd = up ? 1 : -1;
  xyWaitValid = false;   // HU/HD replaces an X/Y command waiting for Z
  if (motionRunning) {
    // X/Y is the current serial motion: slow it to a stop, then start Z.
    pendingValid = false;
    pendingSerialZ = cmd;
    targetRate = 0.0f;
  } else {
    serialZCmd = cmd;    // The Z engine speeds up, or reverses if needed
  }
  replies.println(up ? F("RUN:Z_UP") : F("RUN:Z_DOWN_SENSOR_STOP"));
}

// X/Y ramp and step pulses. Called every loop.
void serviceMotion() {
  // X/Y command waiting for a serial HU/HD to finish slowing down.
  if (xyWaitValid && !zSerialMoving()) {
    xyWaitValid = false;
    beginMotion(xyWaitAxis, xyWaitDirLevel, xyWaitRate, xyWaitSlow);
  }

  if (!motionRunning) return;

  unsigned long now = micros();

  // Speed ramp
  float dt = (float)(unsigned long)(now - lastRampMicros) * 1.0e-6f;
  lastRampMicros = now;
  if (currentRate < targetRate) {
    currentRate += activeAccel * dt;
    if (currentRate > targetRate) currentRate = targetRate;
  } else if (currentRate > targetRate) {
    currentRate -= activeAccel * dt;
    if (currentRate < targetRate) currentRate = targetRate;
  }

  // Deceleration to stop complete
  if (targetRate <= 0.0f && currentRate <= MIN_RATE) {
    bool hadPending = pendingValid;
    char pAxis = pendingAxis;
    bool pDir = pendingDirLevel;
    float pRate = pendingRate;
    bool pSlow = pendingSlow;
    int8_t pZ = pendingSerialZ;

    stopXY();
    if (hadPending) {
      beginMotion(pAxis, pDir, pRate, pSlow);
    } else if (pZ != 0) {
      if (pZ < 0 && !zDownAllowed()) {
        replies.println(F("BLOCKED:ALREADY_AT_DOWN_POSITION"));
      } else {
        serialZCmd = pZ;
      }
    }
    return;
  }

  // Step generation
  if (currentRate < 1.0f) return;
  unsigned long halfPeriodUs = (unsigned long)(500000.0f / currentRate);
  if ((unsigned long)(now - lastStepMicros) >= halfPeriodUs) {
    lastStepMicros = now;
    stepState = !stepState;
    digitalWrite(activeStepPin, stepState);
  }
}

// -----------------------------------------------------------------------------
// A-AXIS GRIPPER CONTROL
// Separate engine with its own state and timing, so it never blocks or is
// blocked by X/Y/Z motion. DIR is only changed while the A motor is stopped.
// -----------------------------------------------------------------------------

bool aConfigured() {
  return A_STEPS_PER_REV > 0;
}

// Round 477.5 motor degrees once, then scale the logical G positions.
const long A_TRAVEL_STEPS = (4775L * A_STEPS_PER_REV + 1800L) / 3600L;
long aDegToSteps(float deg) {
  long angle = (long)(deg + 0.5f);
  return (angle * A_TRAVEL_STEPS + 45L) / 90L;
}

float aStepsToDeg(long steps) {
  return aConfigured() ? (float)steps * 90.0f / (float)A_TRAVEL_STEPS : 0.0f;
}

void initGripperConfig() {
  if (!aConfigured()) return;
  aPositionSteps = aDegToSteps(A_STARTUP_DEG);
  aTargetSteps = aPositionSteps;
  aLimitSteps = aPositionSteps;
}

void stopGripper() {
  aRunning = false;
  aMoveDir = 0;
  aReversing = false;
  aDecelLeft = 0;
  aLevel = 0;
  aHalfUs = 0;
  aStepState = LOW;
  aTargetSteps = aPositionSteps; // Nothing resumes after a stop
  aLimitSteps = aPositionSteps;
  aSerialTargetValid = false;    // The G move is finished or cancelled
  aSerialJog = false;
  if (!testActive) digitalWrite(A_STEP_PIN, LOW);
}

// Start a move from standstill (+1 higher angle, -1 lower angle).
// DIR is only changed here, with STEP LOW and the motor stopped.
void aStartMove(int8_t dir) {
  if (!testActive) digitalWrite(A_STEP_PIN, LOW);
  bool level = dir > 0 ? HIGH : LOW;   // Shell 1.5: higher angle = HIGH
  if (INVERT_A_DIRECTION) level = !level;
  if (!testActive) digitalWrite(A_DIR_PIN, level ? HIGH : LOW);
  delayMicroseconds(A_DIR_SETUP_US);

  aMoveDir = dir;
  aStepIndex = 0;
  aLevel = 0;
  aReversing = false;
  aDecelLeft = 0;
  aLimitSteps = aTargetSteps;
  aStepState = LOW;
  aHalfUs = 0;                         // First step starts immediately
  aLastStepMicros = micros();
  aRunning = true;
}

// v0.40: true while the current gripper move came from the joystick, so it
// finishes without printing. A G command clears it.
bool aQuietMove = false;

void printGripperDone() {
  if (aQuietMove) return;
  replies.priority(48);
  replies.print(F("A_DONE:POS_DEG:"));
  replies.println(aStepsToDeg(aPositionSteps), 1);
}

// Shell 1.5 step delay for a given ramp position.
unsigned long aStepDelayUs(unsigned long level, unsigned long rampSteps) {
  if (rampSteps == 0) return A_START_STEP_DELAY_US;
  if (level >= rampSteps) return A_CRUISE_STEP_DELAY_US;
  unsigned long delayRange = A_START_STEP_DELAY_US - A_CRUISE_STEP_DELAY_US;
  return A_START_STEP_DELAY_US - (delayRange * level) / rampSteps;
}

// Gn. Safe to call at any time, including mid-move.
//   - idle: start toward target (Shell 1.5 move)
//   - moving, target still ahead: keep going, new end ramp is applied
//   - moving, target behind: ramp down over the Shell 1.5 ramp steps
//     (never past the previous target), stop, reverse, move to new target
void aSetTargetSteps(long target);

void requestGripper(float deg) {
  if (!aConfigured()) {
    replies.println(F("ERR:A_STEPS_PER_REV_NOT_SET"));
    return;
  }

  aQuietMove = false;
  aSerialJog = false;
  replies.print(F("RUN:A_TO_DEG:"));
  replies.println((int)deg);
  aSetTargetSteps(aDegToSteps(deg));
  // v0.45: remember the G target, so a joystick jog cannot cancel it.
  aSerialTargetSteps = aDegToSteps(deg);
  aSerialTargetValid = aRunning;  // false if already at the angle (done)
}

// Shared target logic for G commands and the joystick jog.
void aSetTargetSteps(long target) {
  aTargetSteps = target;

  if (!aRunning) {
    if (aTargetSteps == aPositionSteps) {
      printGripperDone();
      return;
    }
    aStartMove(aTargetSteps > aPositionSteps ? 1 : -1);
    return;
  }

  long ahead = (aTargetSteps - aPositionSteps) * (long)aMoveDir;
  if (ahead > 0) {
    aReversing = false;
    aDecelLeft = 0;
    aLimitSteps = aTargetSteps;
    return;
  }

  if (!aReversing) {
    long room = (aLimitSteps - aPositionSteps) * (long)aMoveDir;
    if (room < 0) room = 0;
    // Ramp down over at most A_ACCEL_STEPS steps (cruise level = full ramp).
    unsigned long lv = aLevel > A_ACCEL_STEPS ? A_ACCEL_STEPS : aLevel;
    aDecelLeft = lv < (unsigned long)room ? lv : (unsigned long)room;
    aReversing = true;
  }
}

void serviceGripper() {
  if (!aRunning) return;

  unsigned long now = micros();
  if ((unsigned long)(now - aLastStepMicros) < aHalfUs) return;
  aLastStepMicros = now;

  if (aStepState == HIGH) {
    // End of HIGH half: drop STEP, then wait the LOW half (same delay).
    aStepState = LOW;
    if (!testActive) digitalWrite(A_STEP_PIN, LOW);
    return;
  }

  // End of LOW half: decide the next step.
  unsigned long level;
  unsigned long rampSteps;

  if (aReversing) {
    if (aDecelLeft == 0) {
      if (aTargetSteps == aPositionSteps) {
        stopGripper();
        printGripperDone();
      } else {
        aStartMove(aTargetSteps > aPositionSteps ? 1 : -1);
      }
      return;
    }
    aDecelLeft--;
    level = aDecelLeft;
    rampSteps = A_ACCEL_STEPS;
  } else {
    long remaining = (aTargetSteps - aPositionSteps) * (long)aMoveDir;
    if (remaining <= 0) {
      // Target reached after the final LOW half (Shell 1.5 behaviour).
      stopGripper();
      printGripperDone();
      return;
    }
    // Shell 1.5: ramp = A_ACCEL_STEPS, or half the move if shorter.
    unsigned long total = aStepIndex + (unsigned long)remaining;
    rampSteps = A_ACCEL_STEPS;
    if (rampSteps * 2UL > total) rampSteps = total / 2UL;
    // Shell 1.5: edge distance = min(steps from start, steps from end).
    unsigned long fromEnd = (unsigned long)remaining - 1UL;
    level = aStepIndex < fromEnd ? aStepIndex : fromEnd;
  }

  uint8_t factor = aMoveDir > 0 ? A_TOWARD_HIGHER_ANGLE_FACTOR
                                : A_TOWARD_LOWER_ANGLE_FACTOR;
  aLevel = level;
  aHalfUs = aStepDelayUs(level, rampSteps) * (unsigned long)factor;

  // Rising edge: A4988 steps here. Count it now (Shell 1.5 behaviour).
  aStepState = HIGH;
  if (testActive) ++testEdges;
  else digitalWrite(A_STEP_PIN, HIGH);
  aPositionSteps += aMoveDir;
  aStepIndex++;
}

// v0.47: G+ (dir +1, toward G90) and G- (dir -1, away from G90). Same idea as
// the joystick jog, but started by serial: no angle limits, runs until S, SW or
// another gripper command.
void requestGripperJog(int8_t dir) {
  if (!aConfigured()) {
    replies.println(F("ERR:A_STEPS_PER_REV_NOT_SET"));
    return;
  }
  aQuietMove = true;              // No A_DONE: this move has no end angle
  aSerialJog = true;
  aSerialTargetValid = false;     // Cancels a running Gn
  replies.println(dir > 0 ? F("RUN:A_JOG_PLUS") : F("RUN:A_JOG_MINUS"));
  aSetTargetSteps(aPositionSteps + (long)dir * A_JOG_FAR_STEPS);
}

// Joystick gripper jog: keep moving in dir (+1 toward G90, -1 toward G0)
// for as long as the stick is held. No angle limits, no G target logic.
// Position is still counted, so STATUS stays meaningful.
void gripperJog(int8_t dir) {
  if (!aConfigured()) return;
  aQuietMove = true;   // v0.40: joystick moves are silent
  joyGripDir = dir;
  aSetTargetSteps(aPositionSteps + (long)dir * A_JOG_FAR_STEPS);
}

// Stick released. v0.45: if a G move was running, carry on to its angle.
// Otherwise ramp down over the ramp steps and stop where it ends.
void gripperJogRelease() {
  joyGripDir = 0;
  if (aSerialTargetValid) {
    aQuietMove = false;           // The G move reports A_DONE when it arrives
    aSetTargetSteps(aSerialTargetSteps);
    return;
  }
  if (!aRunning) return;
  long rampDown;
  if (aReversing) {
    rampDown = (long)aDecelLeft;   // Finish the ramp-down already in progress
    aReversing = false;
    aDecelLeft = 0;
  } else {
    rampDown = (long)(aLevel > A_ACCEL_STEPS ? A_ACCEL_STEPS : aLevel);
  }
  aTargetSteps = aPositionSteps + (long)aMoveDir * rampDown;
  aLimitSteps = aTargetSteps;
}

void printGripperStatus() {
  replies.print(F("A:"));
  if (!aConfigured()) {
    replies.print(F("NOT_CONFIGURED"));
    return;
  }
  replies.print(aRunning ? ((joyGripDir != 0 || aSerialJog) ? F("JOG") : F("MOVING")) : F("IDLE"));
  replies.print(F(" A_POS_DEG:"));
  replies.print(aStepsToDeg(aPositionSteps), 1);
  replies.print(F(" A_TARGET_DEG:"));
  if (aRunning && (joyGripDir != 0 || aSerialJog)) replies.print(F("JOG"));
  else replies.print(aStepsToDeg(aTargetSteps), 1);
}

// -----------------------------------------------------------------------------
// Z ENGINE (v0.45)
// One engine drives Z for serial HU/HD and the joystick. Steps come from a
// Timer1 interrupt, so step timing is exact whatever else the loop is doing.
//   - The joystick has priority while held. A running HU/HD is not cancelled:
//     it carries on when the stick is released.
//   - Same direction: speed changes smoothly. Opposite direction: slows to a
//     stop, changes DIR while stopped, then speeds up the other way.
//   - Never moves down at BELOW. While moving down the interrupt checks the
//     switch before every step and stops on the first pressed reading.
// -----------------------------------------------------------------------------

inline bool zLimitPressedFast() {
  bool high = (PINB & _BV(2)) != 0;              // D10 = PB2
  return high == (LIMIT_PRESSED_LEVEL == HIGH);
}

ISR(TIMER1_COMPA_vect) {
  if (zIsrCheckLimit && zLimitPressedFast()) {
    TIMSK1 &= (uint8_t)~_BV(OCIE1A);             // Stop at the switch, no step
    zIsrLimitStop = true;
    return;
  }
  PORTD |= _BV(4);                                // Z STEP (D4) high
  OCR1A = zIsrTicks;                              // Interval to the next step
  zIsrSteps++;
  delayMicroseconds(2);                           // A4988 needs >= 1 us high
  PORTD &= (uint8_t)~_BV(4);                      // Z STEP low
}

// Timer ticks (0.5 us each) for one step at this rate, as OCR1A wants it.
uint16_t zTicksForRate(float rate) {
  if (rate < 31.0f) rate = 31.0f;                 // Longest interval ~32 ms
  float t = 2000000.0f / rate - 1.0f;
  if (t > 65535.0f) t = 65535.0f;
  if (t < 99.0f) t = 99.0f;                       // Shortest interval 50 us
  return (uint16_t)t;
}

void zTimerStart(uint16_t ticks) {
  noInterrupts();
  TCCR1A = 0;
  TCCR1B = 0;
  TCNT1 = 0;
  OCR1A = ticks;
  zIsrTicks = ticks;
  zIsrLimitStop = false;
  TIFR1 = _BV(OCF1A);                             // Clear an old match
  TIMSK1 |= _BV(OCIE1A);
  TCCR1B = _BV(WGM12) | _BV(CS11);                // CTC on OCR1A, clk/8
  interrupts();
}

void zTimerStop() {
  noInterrupts();
  TIMSK1 &= (uint8_t)~_BV(OCIE1A);
  TCCR1B = 0;
  interrupts();
  digitalWrite(Z_STEP_PIN, LOW);
}

void zSetTicks(uint16_t ticks) {
  noInterrupts();
  zIsrTicks = ticks;
  interrupts();
}

// Immediate stop, no ramp (S, SW, limit switch).
void zStopNow() {
  zTimerStop();
  zRunning = false;
  zRate = 0.0f;
  zTargetRate = 0.0f;
}

// Start from standstill. DIR is only changed here, with the timer stopped.
void zStartMove(bool up) {
  bool dir = up ? (Z_UP_DIR_LEVEL == HIGH) : (Z_UP_DIR_LEVEL != HIGH);
  if (INVERT_Z_DIRECTION) dir = !dir;
  digitalWrite(Z_STEP_PIN, LOW);
  digitalWrite(Z_DIR_PIN, dir ? HIGH : LOW);
  delayMicroseconds(DIR_SETTLE_US);

  zUp = up;
  zRate = Z_START_RATE;
  zTargetRate = Z_START_RATE;
  zLastRampMicros = micros();
  noInterrupts();
  zIsrCheckLimit = !up;
  interrupts();
  zTimerStart(zTicksForRate(zRate));
  zRunning = true;
}

// Z reached the limit switch while moving down (seen by the interrupt or by
// the loop, whichever was first).
void zLimitStopped() {
  bool wasRunning = zRunning;
  zStopNow();
  noInterrupts();
  zIsrLimitStop = false;
  interrupts();
  if (!wasRunning) return;
  if (serialZCmd < 0) {
    serialZCmd = 0;                               // HD is complete
    replies.priority(48);
    replies.println(F("STOP:LIMIT_SWITCH_BELOW"));
  } else if (JOY_MESSAGES) {
    replies.priority(48);
    replies.println(F("STOP:LIMIT_SWITCH_BELOW"));
  }
}

// Ramp Z toward what is wanted now. Called every loop.
void serviceZ() {
  if (zIsrLimitStop) zLimitStopped();

  bool fromJoystick = joyZCmd != 0;
  int8_t cmd = fromJoystick ? joyZCmd : serialZCmd;

  // Never drive down at BELOW.
  if (cmd < 0 && (limitRawPressed || zBelow)) {
    if (!fromJoystick) {
      serialZCmd = 0;
      replies.println(F("BLOCKED:ALREADY_AT_DOWN_POSITION"));
    }
    cmd = 0;
  }

  if (!zRunning) {
    if (cmd != 0) zStartMove(cmd > 0);
    return;
  }

  unsigned long now = micros();
  float dt = (float)(unsigned long)(now - zLastRampMicros) * 1.0e-6f;
  zLastRampMicros = now;

  bool sameDir = (cmd > 0 && zUp) || (cmd < 0 && !zUp);
  zTargetRate = sameDir ? (fromJoystick ? Z_JOY_RATE : Z_TOP_RATE) : 0.0f;

  if (zRate < zTargetRate) {
    zRate += Z_ACCEL_RATE * dt;
    if (zRate > zTargetRate) zRate = zTargetRate;
  } else if (zRate > zTargetRate) {
    zRate -= Z_DECEL_RATE * dt;
    if (zRate < zTargetRate) zRate = zTargetRate;
  }

  if (zTargetRate <= 0.0f && zRate <= Z_START_RATE) {
    zStopNow();                                   // Slowed down: stop
    if (cmd != 0) zStartMove(cmd > 0);            // Then reverse if wanted
    return;
  }
  if (zRate < Z_START_RATE) zRate = Z_START_RATE;
  zSetTicks(zTicksForRate(zRate));
}

// -----------------------------------------------------------------------------
// STOP EVERYTHING (S command and joystick SW)
// -----------------------------------------------------------------------------

// v0.48: make the current gripper position G0 (count = 0). Motor must be stopped.
void aZeroHere() {
  aPositionSteps = 0;
  aTargetSteps = 0;
  aLimitSteps = 0;
}

// TEST90 runs the real gripper scheduler with D12/D13 writes suppressed.
// Only start while stationary. Restore the real position on every exit.
void finishTest(bool aborted) {
  if (!testActive) return;
  bool pass = !aborted && !aRunning && testEdges == A_TRAVEL_STEPS &&
              aPositionSteps == A_TRAVEL_STEPS && A_TRAVEL_STEPS == 265L;
  unsigned long elapsed = millis() - testStartMs;
  aPositionSteps = testSavedSteps;
  stopGripper();
  aQuietMove = false;
  testActive = false;
  joyRequireNeutral = true;
  joyNeutralReported = false;
  replies.priority(90);
  if (aborted) replies.print(F("TEST90:ABORTED"));
  else replies.print(pass ? F("TEST90:PASS") : F("TEST90:FAIL"));
  replies.print(F(" STEPS:"));
  replies.print(testEdges);
  replies.print(F(" MS:"));
  replies.println(elapsed);
}

void startTest() {
  if (aRunning || motionRunning || zRunning || serialZCmd || pendingSerialZ ||
      xyWaitValid || pendingValid || joyZCmd || joyGripDir || joySwStopLatched) {
    replies.println(F("ERR:STOP_FIRST"));
    return;
  }
  testSavedSteps = aPositionSteps;
  testActive = true;
  testEdges = 0;
  testStartMs = millis();
  joyRequireNeutral = true;
  aPositionSteps = 0;
  aQuietMove = true;
  aSerialTargetValid = false;
  aSerialJog = false;
  replies.priority(80);
  replies.println(F("TEST90:START NO_MOTION EXPECT:265"));
  aSetTargetSteps(aDegToSteps(90));
}

void printPing() {
  replies.print(F("PONG CMD:"));
  replies.print(commandCount);
  replies.print(F(" MS:"));
  replies.print(millis());
  replies.print(F(" A_STEPS:"));
  replies.print(testActive ? testSavedSteps : aPositionSteps);
  if (testActive) {
    replies.print(F(" TEST_STEPS:"));
    replies.print(testEdges);
  }
  replies.print(F(" TX_DROPPED:"));
  replies.println(replies.lost);
}

void stopEverything() {
  helpPending = false;
  if (testActive) finishTest(true);
  bool jogStopped = aSerialJog && aRunning;   // v0.48: stopping a G+ / G- jog
  joyZCmd = 0;
  serialZCmd = 0;
  zStopNow();
  stopXY();
  xyWaitValid = false;
  stopGripper();
  aZeroedByStop = false;
  if (jogStopped) {
    aZeroHere();                // The stopping point becomes G0
    aZeroedByStop = true;
  }
  joyGripDir = 0;
  joyRequireNeutral = true;   // Stick must be centred (and SW released) first
  joyNeutralReported = false;
}

// Called every loop. Pressing SW stops everything at once.
void checkJoystickSwStop() {
  if (!JOY_SW_STOP_ENABLED) return;
  bool pressed = digitalRead(JOY_SW_PIN) == LOW;
  unsigned long now = millis();
  if (pressed) {
    joySwReleasedSinceMs = now;
    if (!joySwStopLatched) {
      joySwStopLatched = true;
      stopEverything();
      if (JOY_MESSAGES) replies.println(F("STOP:JOYSTICK_SW"));
    }
  } else if (joySwStopLatched &&
             (unsigned long)(now - joySwReleasedSinceMs) >= JOY_SW_RELEASE_MS) {
    joySwStopLatched = false;
  }
}

// -----------------------------------------------------------------------------
// JOYSTICK
// -----------------------------------------------------------------------------

void printJoystickLine();
void streamJoystick();

void readJoystick() {
  joyUrx = analogRead(JOY_URX_PIN);
  joyUry = analogRead(JOY_URY_PIN);
  joySwPressed = digitalRead(JOY_SW_PIN) == LOW;
}

void updateJoystick() {
  if (!JOYSTICK_ENABLED) return;
  unsigned long now = millis();
  if ((unsigned long)(now - joyLastSampleMs) < JOY_SAMPLE_INTERVAL_MS) return;
  joyLastSampleMs = now;

  readJoystick();
  streamJoystick();

  // v0.42: axes swapped. URY now drives the gripper, URX drives Z.
  int8_t gripDir = 0;
  if (joyUry > JOY_Y_CENTER + JOY_DEADZONE) gripDir = 1;        // toward G90
  else if (joyUry < JOY_Y_CENTER - JOY_DEADZONE) gripDir = -1;  // toward G0
  if (JOY_INVERT_GRIPPER) gripDir = -gripDir;

  int8_t zDir = 0;
  if (joyUrx < JOY_X_CENTER - JOY_DEADZONE) zDir = 1;           // Z up
  else if (joyUrx > JOY_X_CENTER + JOY_DEADZONE) zDir = -1;     // Z down
  if (JOY_INVERT_Z) zDir = -zDir;

  // After power-on or S, wait for a centred stick.
  if (joyRequireNeutral) {
    if (gripDir == 0 && zDir == 0 && !joySwPressed && !joySwStopLatched) {
      joyRequireNeutral = false;
      joyNeutralReported = false;
      if (JOY_MESSAGES) replies.println(F("JOY:READY"));
    } else if (!joyNeutralReported) {
      if (JOY_MESSAGES) replies.println(F("JOY:WAITING_FOR_CENTER"));
      joyNeutralReported = true;
    }
    return;
  }

  // Gripper: URY
  if (gripDir != 0) gripperJog(gripDir);
  else if (joyGripDir != 0) gripperJogRelease();

  // Z: URX. Priority while held; a serial HU/HD carries on after release.
  if (zDir < 0 && !zDownAllowed()) {
    if (JOY_MESSAGES && !joyZBlockedReported) {
      replies.println(F("BLOCKED:LIMIT_SWITCH_BELOW"));
    }
    joyZBlockedReported = true;
    zDir = 0;
  } else {
    joyZBlockedReported = false;
  }
  joyZCmd = zDir;
}

void printJoystickLine() {
  replies.print(F("JOY_URX:"));
  replies.print(joyUrx);
  replies.print(F(" JOY_URY:"));
  replies.print(joyUry);
  replies.print(F(" JOY_SW:"));
  replies.print(joySwPressed ? F("PRESSED") : F("RELEASED"));
  replies.print(F(" JOY:"));
  if (!JOYSTICK_ENABLED) replies.println(F("DISABLED"));
  else replies.println(joyRequireNeutral ? F("WAITING_FOR_CENTER") : F("READY"));
}

void printJoystickRead() {
  readJoystick();
  printJoystickLine();
}

// Send a JREAD-format line when the readings change (rate-limited).
void streamJoystick() {
  if (!JOY_STREAM) return;
  unsigned long now = millis();
  if ((unsigned long)(now - joyStreamLastMs) < JOY_STREAM_MIN_MS) return;
  bool ready = !joyRequireNeutral;
  bool changed = abs(joyUrx - joyStreamUrx) >= JOY_STREAM_DELTA ||
                 abs(joyUry - joyStreamUry) >= JOY_STREAM_DELTA ||
                 joySwPressed != joyStreamSw ||
                 ready != joyStreamReady;
  if (!changed) return;
  joyStreamUrx = joyUrx;
  joyStreamUry = joyUry;
  joyStreamSw = joySwPressed;
  joyStreamReady = ready;
  joyStreamLastMs = now;
  printJoystickLine();
}

// -----------------------------------------------------------------------------
// STATUS / HELP
// -----------------------------------------------------------------------------

void printRead() {
  replies.print(F("LIMIT:"));
  replies.print(limitRawPressed ? F("PRESSED") : F("RELEASED"));
  replies.print(F(" POSITION:"));
  replies.print(zBelow ? F("BELOW") : F("ABOVE"));
  replies.print(F(" STABLE_MS:"));
  replies.println(LIMIT_STABLE_TIME_MS);
}

void printStatus() {
  sampleLimitSwitch(true);
  replies.print(F("MOTION:"));
  if (!motionRunning) {
    replies.print(xyWaitValid ? F("WAITING_FOR_Z") : F("STOPPED"));
  } else {
    replies.print(activeAxis == 'Y' ? F("Y") : F("X"));
    if (activeSlow) replies.print(F("_SLOW"));
    replies.print(F(" RATE:"));
    replies.print(currentRate, 1);
    replies.print(F(" TARGET:"));
    replies.print(targetRate, 1);
    if (pendingValid || pendingSerialZ != 0) replies.print(F(" SWITCHING"));
  }
  replies.print(F(" | Z:"));
  if (zRunning) {
    replies.print(zUp ? F("UP") : F("DOWN"));
    replies.print(joyZCmd != 0 ? F(" JOY") : F(" SERIAL"));
    replies.print(F(" MM_S:"));
    replies.print(zRate / Z_STEPS_PER_MM, 1);
  } else {
    replies.print(F("IDLE"));
  }
  replies.print(F(" SERIAL_Z:"));
  replies.print(serialZCmd > 0 ? F("HU") : (serialZCmd < 0 ? F("HD") : F("NONE")));
  replies.print(F(" | "));
  printGripperStatus();
  replies.print(F(" | "));
  printRead();
}

// Send at most one short line of HELP when the previous output has drained.
const char HELP_TEXT[] PROGMEM =
  "--- Shell-Pro v0.52 COMMANDS ---\r\n"
  "PING           : uptime, received commands, gripper count and TX drops\r\n"
  "TEST90         : idle only, 265 virtual steps, no motor motion (~13 s)\r\n"
  "                 S or SW cancels. Other motion commands are blocked.\r\n"
  "U/D, R/L       : XY continuous movement\r\n"
  "UQ/DQ/RQ/LQ    : XY at 3x slower speed\r\n"
  "HU             : Z up (15 mm/s, with acceleration)\r\n"
  "HD / HX        : Z down, stops when limit switch pressed (BELOW)\r\n"
  "G0             : gripper to 0 mm (closed)\r\n"
  "G1..G89        : gripper to a proportional opening\r\n"
  "G90            : gripper to 50 mm (open)\r\n"
  "G+ / G-        : gripper keeps moving toward / away from G90, no limit\r\n"
  "                 S after G+/G- makes that point the new G0\r\n"
  "GZ             : make the current gripper position G0 (when stopped)\r\n"
  "S              : stop all motion incl. gripper + joystick (immediate)\r\n"
  "READ           : limit switch state\r\n"
  "JREAD          : joystick raw values + button\r\n"
  "STATUS or V    : motion + sensor status\r\n"
  "HELP or ?      : show this help\r\n"
  "JOYSTICK:\r\n"
  "  URY          : high closes, low opens. No jog limits. G moves resume on release\r\n"
  "  URX          : Z jog while held; a running HU/HD continues after release\r\n"
  "  SW (press)   : stop everything, like S (no serial needed)\r\n"
  "  centre stick + release SW after power-on, S or SW stop\r\n"
  "Limit switch (Y+): pressed = BELOW, released = ABOVE.\r\n"
  "Z down stops immediately when pressed; refused while pressed.\r\n"
  "Switch commands anytime, no S needed:\r\n"
  "  same axis+dir (R<->RQ): smooth speed change\r\n"
  "  new dir/axis: decelerate, stop, then accelerate\r\n"
  "Gripper sweeps smoothly through each position to the target.\r\n"
  "Gripper runs independently of XYZ; any Gn can interrupt another.\r\n"
  "Gripper assumed at G0 (fully closed) at power-on.\r\n";

void printHelp() {
  if (helpPending) return;
  helpOffset = 0;
  helpPending = true;
}

void serviceHelp() {
  if (!helpPending || replies.room() < 440) return;
  while (helpOffset < sizeof(HELP_TEXT) - 1) {
    uint8_t c = pgm_read_byte(HELP_TEXT + helpOffset++);
    replies.write(c);
    if (c == '\n') break;
  }
  if (helpOffset >= sizeof(HELP_TEXT) - 1) helpPending = false;
}

// -----------------------------------------------------------------------------
// SERIAL COMMAND PARSER
// -----------------------------------------------------------------------------

void processCommand(char *line) {
  // Trim leading spaces.
  while (*line == ' ' || *line == '\t') line++;

  // Trim trailing spaces.
  size_t len = strlen(line);
  while (len > 0 && (line[len - 1] == ' ' || line[len - 1] == '\t')) {
    line[--len] = '\0';
  }
  if (len == 0) return;
  ++commandCount;

  // Commands are case-insensitive.
  for (size_t i = 0; i < len; i++) {
    line[i] = (char)toupper((unsigned char)line[i]);
  }

  if (strcmp(line, "S") == 0 || strcmp(line, "STOP") == 0) {
    stopEverything();
    replies.priority(64);
    replies.println(F("STOPPED"));
    if (aZeroedByStop) {
      aZeroedByStop = false;
      replies.println(F("A_ZERO:POS_DEG:0.0"));
    }
    return;
  }

  if (strcmp(line, "PING") == 0) { printPing(); return; }
  if (testActive) {
    if (strcmp(line, "STATUS") == 0 || strcmp(line, "V") == 0) printPing();
    else replies.println(F("ERR:TEST90_ACTIVE"));
    return;
  }

  if (strcmp(line, "READ") == 0) { sampleLimitSwitch(true); printRead(); return; }
  if (strcmp(line, "JREAD") == 0) { printJoystickRead(); return; }
  if (strcmp(line, "STATUS") == 0 || strcmp(line, "V") == 0) {
    printStatus();
    return;
  }

  if (strcmp(line, "HELP") == 0 || strcmp(line, "?") == 0) {
    printHelp();
    return;
  }

  // Allow read-only commands, but never restart a motor with SW held.
  if (joySwStopLatched) {
    replies.println(F("BLOCKED:SW_HELD"));
    return;
  }
  if (strcmp(line, "TEST90") == 0) { startTest(); return; }

  // v0.48: GZ makes the current gripper position G0.
  if (strcmp(line, "GZ") == 0) {
    if (aRunning) {
      replies.println(F("ERR:GZ_ONLY_WHEN_STOPPED"));
    } else {
      aZeroHere();
      replies.println(F("A_ZERO:POS_DEG:0.0"));
    }
    return;
  }

  // v0.47: G+ / G-: jog toward / away from G90, no limits.
  if (strcmp(line, "G+") == 0) { requestGripperJog(1); return; }
  if (strcmp(line, "G-") == 0) { requestGripperJog(-1); return; }

  // Gn: gripper to logical position n, n = 0..90 (whole numbers only).
  if (line[0] == 'G') {
    char *endPtr = NULL;
    long value = strtol(line + 1, &endPtr, 10);
    bool digitsOnly = isdigit((unsigned char)line[1]) && *endPtr == '\0';
    if (!digitsOnly || value < (long)A_MIN_DEG || value > (long)A_MAX_DEG) {
      replies.println(F("ERR:G_RANGE_0_90"));
      return;
    }
    requestGripper((float)value);
    return;
  }

  if (strcmp(line, "U") == 0)  { startXY('Y', true, false); return; }
  if (strcmp(line, "D") == 0)  { startXY('Y', false, false); return; }
  if (strcmp(line, "R") == 0)  { startXY('X', true, false); return; }
  if (strcmp(line, "L") == 0)  { startXY('X', false, false); return; }
  if (strcmp(line, "UQ") == 0) { startXY('Y', true, true); return; }
  if (strcmp(line, "DQ") == 0) { startXY('Y', false, true); return; }
  if (strcmp(line, "RQ") == 0) { startXY('X', true, true); return; }
  if (strcmp(line, "LQ") == 0) { startXY('X', false, true); return; }

  if (strcmp(line, "HU") == 0) { startZ(true); return; }
  if (strcmp(line, "HD") == 0 || strcmp(line, "HX") == 0) { startZ(false); return; }

  replies.print(F("ERR:UNKNOWN_COMMAND:"));
  replies.println(line);
}

// Do not interpret the tail of damaged or oversized frames as new commands.
// Limit work to one complete command or 12 bytes per pass. This leaves
// time for SW, the limit input and the step scheduler during heavy input.
void readSerialCommands() {
  static uint8_t badLine = 0;
  for (uint8_t n = 0; n < 12 && Serial.available() > 0; ++n) {
    int v = Serial.read();
    if (v < 0) break;
    char ch = (char)v;
    if (ch == '\r' || ch == '\n') {
      if (badLine) {
        replies.println(badLine == 1 ? F("ERR:COMMAND_TOO_LONG") : F("ERR:BAD_CHARACTER"));
        badLine = commandLength = 0;
        return;
      }
      if (!commandLength) continue;
      commandBuffer[commandLength] = '\0';
      commandLength = 0;
      processCommand(commandBuffer);
      return;
    }
    if (badLine) continue;
    if ((v < 32 && ch != '\t') || v > 126) badLine = 2;
    else if (commandLength >= sizeof(commandBuffer) - 1) badLine = 1;
    else commandBuffer[commandLength++] = ch;
  }
}

// -----------------------------------------------------------------------------
// SETUP
// -----------------------------------------------------------------------------

void setup() {
  pinMode(X_STEP_PIN, OUTPUT);
  pinMode(X_DIR_PIN, OUTPUT);
  pinMode(Y_STEP_PIN, OUTPUT);
  pinMode(Y_DIR_PIN, OUTPUT);
  pinMode(Z_STEP_PIN, OUTPUT);
  pinMode(Z_DIR_PIN, OUTPUT);
  pinMode(A_STEP_PIN, OUTPUT);
  pinMode(A_DIR_PIN, OUTPUT);
  pinMode(ENABLE_PIN, OUTPUT);
  pinMode(LIMIT_PIN, INPUT_PULLUP);
  pinMode(JOY_URX_PIN, INPUT);
  pinMode(JOY_URY_PIN, INPUT);
  pinMode(JOY_SW_PIN, INPUT_PULLUP);

  digitalWrite(ENABLE_PIN, LOW); // Enable A4988 drivers
  digitalWrite(X_STEP_PIN, LOW);
  digitalWrite(Y_STEP_PIN, LOW);
  digitalWrite(Z_STEP_PIN, LOW);
  if (!testActive) digitalWrite(A_STEP_PIN, LOW);

  stopXY();
  zStopNow();             // Timer1 off until Z is asked to move
  initGripperConfig();
  stopGripper();
  Serial.begin(SERIAL_BAUD);

  joySwStopLatched = digitalRead(JOY_SW_PIN) == LOW;
  joySwReleasedSinceMs = millis();

  limitRawPressed = readLimitPressed();
  zBelow = limitRawPressed;
  lastLimitSampleMs = millis();

  replies.println(F("Shell-Pro v0.52 READY"));
  replies.print(F("A_CONFIG: STEPS_PER_REV:"));
  replies.print(A_STEPS_PER_REV);
  replies.print(F(" STEPS_FOR_90:"));
  replies.print(aDegToSteps(90));
  replies.print(F(" ASSUMED_START_DEG:"));
  replies.println(A_STARTUP_DEG, 1);
  replies.print(F("Z_CONFIG: MICROSTEP:"));
  replies.print(Z_MICROSTEP);
  replies.print(F(" STEPS_PER_MM:"));
  replies.println(Z_STEPS_PER_MM, 0);

  replies.print(F("LIMIT_INITIAL:"));
  replies.print(limitRawPressed ? F("PRESSED") : F("RELEASED"));
  replies.print(F(" POSITION:"));
  replies.println(zBelow ? F("BELOW") : F("ABOVE"));
  if (!JOYSTICK_ENABLED) replies.println(F("JOY:DISABLED"));
  replies.println(F("HELP | PING | TEST90 (no motion)"));
}

// -----------------------------------------------------------------------------
// MAIN LOOP
// -----------------------------------------------------------------------------

void loop() {
  checkJoystickSwStop();
  sampleLimitSwitch(false);
  replies.pump();
  readSerialCommands();
  checkJoystickSwStop();
  if (!testActive) updateJoystick();
  serviceMotion();
  serviceZ();
  serviceGripper();
  if (testActive && (!aRunning || millis() - testStartMs > 20000UL)) {
    finishTest(false);
  }
  serviceHelp();
  replies.pump();
}
