#!/usr/bin/env node
// verify_firmware_v6.mjs - runs pieces of the v6 sketch (stage 11) on the desk.
// The functions are pulled out of the .ino by name and the C types are stripped, so the real
// firmware text runs in node against a small model of the chip. It proves logic, not timing
// and not electronics: nothing here replaces the glove tests F1 to F7.
//   1. constants: frame, scales, range registers and mask bits agree with the dashboard
//   2. mask round trip: sendFrame() -> the dashboard's onNotify() and parseFrame()
//   3. malformed BLE data: 20-byte chunks, cut frames, flipped bits, junk, false sync bytes
//   4. GPREGRET2 is never written directly once the SoftDevice is on (it owns NRF_POWER)
//   5. SCL held low at boot: no finger bus traffic, so no reset loop
//   6. two absent sensors: the late-init retry reaches both
// Usage: node tools/verify_firmware_v6.mjs [sketch.ino]
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join, resolve } from "node:path";
import { loadPage } from "./selftest_replay_lib.mjs";

const here = dirname(fileURLToPath(import.meta.url));
const sketch = process.argv[2] ? resolve(process.argv[2])
  : join(here, "..", "11-firmware-watchdog", "11_firmware_watchdog", "11_firmware_watchdog.ino");
const ino = readFileSync(sketch, "utf8").replace(/\r/g, "").replace(/\/\*[\s\S]*?\*\//g, "").replace(/\/\/.*$/gm, "");
const html = readFileSync(join(here, "handrig_dashboard.html"), "utf8").replace(/\r/g, "");
let failed = 0;
const check = (ok, msg) => { console.log((ok ? "ok   " : "FAIL ") + msg); if (!ok) failed++; };

// ---- C function -> JS source ----
function cBody(name) {   // text between the braces of a function definition, null if there is none
  const m = ino.match(new RegExp("^[a-z][\\w ]* " + name + "\\([^;{]*\\)\\s*\\{", "m"));
  if (!m) return null;
  const start = m.index + m[0].length;
  let i = start, depth = 1;
  for (; depth; i++) { if (ino[i] === "{") depth++; if (ino[i] === "}") depth--; }
  return ino.slice(start, i - 1);
}
const toJs = (c) => c
  .replace(/\b(uint8_t|int16_t) (\w+)\[(\d+)\];/g, "let $2=new Array($3).fill(0);")
  .replace(/\((int|uint32_t|uint8_t)\)/g, "")
  .replace(/\b(static )?(const )?(uint8_t|uint16_t|uint32_t|bool) (?=\w+ *=)/g, "let ")
  .replace(/->/g, ".")
  .replace(/\b(0x[0-9A-Fa-f]+|\d+)u\b/g, "$1");
const cFn = (name, args) => {
  const b = cBody(name);
  return b === null ? "" : `function ${name}(${args}){${toJs(b)}}`;
};
const def = (n) => Number(ino.match(new RegExp("#define " + n + "\\s+([\\d.]+)"))[1]);
const page = (n) => Number(html.match(new RegExp("\\b" + n + "=(0x[0-9A-Fa-f]+|[0-9.]+)"))[1]);

// ---- 1. constants ----
check(def("ACC_SCALE") === page("ACC_SCALE") && page("ACC_SCALE") === 32768 / 4, "ACC_SCALE matches the dashboard, +-4 g over int16");
check(def("GYR_SCALE") === page("GYR_SCALE") && page("GYR_SCALE") === 32768 / 2000, "GYR_SCALE matches the dashboard, +-2000 dps over int16");
check(/wReg\(R_GYRO_CFG, 0x18\)/.test(ino) && /\(gc & 0x18\) != 0x18/.test(ino) && /gyroRange = 2000/.test(ino),
  "fingers (written and read back) and hand are set to +-2000 dps");
check(/wReg\(R_ACC_CFG,\s+0x08\)/.test(ino) && /accelRange = 4/.test(ino), "fingers and hand are set to +-4 g");
check(page("FRAME_LEN") === 80 && page("SYNC") === 0xAB, "dashboard expects 80 bytes, sync 0xAB");

// ---- 2. sendFrame() round trip ----
const iNotify = html.indexOf("function onNotify(e){");
const pageOnNotify = html.slice(iNotify, html.indexOf("\n}", iNotify) + 2);
function sendFrames(n, { absent = [], dog = false } = {}) {
  const out = [];
  new Function("out", "absent", `const NUM_SENSORS=6;let seq=200,now=1000,accReadUs=0,accWriteUs=0,accN=0,txFail=0,busDeadRun=0,bootedByDog=${dog};
    const present=[0,1,2,3,4,5].map(i=>!absent.includes(i)),failRun=new Array(6).fill(0);
    const millis=()=>now,micros=()=>0,touch=()=>{},untouch=()=>{},updateStuck=()=>false,sizeof=()=>80;
    const readSensor=(sid,raw)=>{for(let k=0;k<6;k++)raw[k]=(sid*1000+k*37-400+now)*(k%2?-1:1);return true;};
    const Bluefruit={connected:()=>true},bleuart={notifyEnabled:()=>true,write:(b)=>{out.push(Uint8Array.from(b));return 80;}};
    ${cFn("sendFrame", "")}
    for(let i=0;i<${n};i++){sendFrame();now+=20;}`)(out, absent);
  return out;
}
function receiver() {   // the page's own onNotify in front of its own parseFrame
  const L = loadPage(), errors = [], got = [];
  const io = new Function("parseFrame", "noteError", `let bytesWin=0,rxBuf=new Uint8Array(0),badFrames=0;const SYNC=0xAB,FRAME_LEN=80;
    ${pageOnNotify}
    return {feed(b){const c=Uint8Array.from(b);onNotify({target:{value:new DataView(c.buffer)}});},bad:()=>badFrames,left:()=>rxBuf.length};`)(
    (f) => { const c = Uint8Array.from(f); got.push(c); L.T.now += 20; L.parseFrame(c); }, (w, e) => errors.push(e));
  return { L, errors, got, ...io };
}
const flat = (frames) => frames.flatMap((f) => [...f]);
for (const [opt, want, what] of [[{}, 0x7F, "six sensors"], [{ dog: true }, 0xFF, "after a watchdog reset"],
  [{ absent: [5] }, 0x5F, "pinky absent"], [{ absent: [0] }, 0x7E, "hand absent"]]) {
  const fr = sendFrames(30, opt), r = receiver();
  fr.forEach((f) => r.feed(f));
  const drops = [0, 1, 2, 3, 4, 5].filter((s) => r.L.S[s].dropCount > 0).join(), f = r.L.flags();
  check(r.got.length === 30 && f.lastMask === want && !r.bad() && !r.errors.length && f.dogSeen === !!opt.dog && !f.scaleWarned
    && drops === (opt.absent || []).join(), `${what}: mask 0x${want.toString(16)} sent and read back, ${drops ? "sid " + drops + " dropped" : "nothing dropped"}`);
}
{
  const r = receiver(), fr = sendFrames(2);
  fr.forEach((f) => r.feed(f));
  const v = new DataView(fr[1].buffer);
  check(Math.abs(r.L.S[1].g[0] * 16.384 - v.getInt16(7 + 12 + 6, true)) < 1e-6 && v.getUint32(2, true) === 1020, "thumb gx and the timestamp survive the trip");
}

// ---- 3. malformed data ----
{
  const fr = sendFrames(40), known = (g) => fr.some((f) => f.every((v, k) => v === g[k]));
  let r = receiver();
  const all = flat(fr);
  for (let i = 0; i < all.length; i += 20) r.feed(all.slice(i, i + 20));
  check(r.got.length === 40 && !r.bad() && !r.left(), "20-byte packets: every frame reassembled");
  r = receiver();
  fr.forEach((f, i) => r.feed(i === 10 ? f.slice(0, 41) : f));
  check(r.got.length === 39 && r.got.every(known), `one frame cut to 41 bytes: the other 39 are read, none invented (${r.got.length})`);
  r = receiver();
  fr.forEach((f, i) => { const b = Uint8Array.from(f); if (i === 5) b[33] ^= 0x10; r.feed(b); });
  check(r.got.length === 39 && r.got.every(known) && r.bad() >= 1, "one flipped bit: that frame is rejected, the rest are read");
  r = receiver();
  r.feed([1, 2, 0xAB, 0xAB, 0xAB]);
  fr.forEach((f) => r.feed(f));
  check(r.got.length === 40 && r.got.every(known), "junk with false sync bytes in front: nothing lost");
  r = receiver();
  [[], [0xAB], fr[0].slice(0, 78)].forEach((c) => r.feed(c));
  check(r.got.length === 0 && !r.errors.length, "empty, 1-byte and 78-byte packets: no frame, no error");
}

// ---- 4. GPREGRET2 and the SoftDevice ----
{
  // After Bluefruit.begin() the SoftDevice owns NRF_POWER. A direct write from the sketch is
  // NRF_FAULT_ID_APP_MEMACC (nrf_sdm.h), so this model throws there.
  const chip = new Function(`let sd=false,reg=0;
    const NRF_POWER={get GPREGRET2(){return reg;},set GPREGRET2(v){if(sd)throw new Error("direct NRF_POWER write with the SoftDevice on");reg=v&0xFF;}};
    const sd_power_gpregret_clr=(id,m)=>{if(!sd||id!==1)throw new Error("bad clr");reg&=~m&0xFF;};
    const sd_power_gpregret_set=(id,m)=>{if(!sd||id!==1)throw new Error("bad set");reg|=m&0xFF;};
    let sdOn=false;
    ${cFn("retWrite", "v")}${cFn("touch", "code")}${cFn("untouch", "")}${cFn("skipBit", "sid")}
    return {touch,untouch,skipBit,on(){sd=true;sdOn=true;},reg:()=>reg,poke(v){reg=v;}};`)();
  const tryIt = (fn) => { try { fn(); return ""; } catch (e) { return " -> " + e.message; } };
  chip.poke(0x40);                                      // sid 4 skipped from an earlier boot
  let e = tryIt(() => chip.touch(3));
  check(!e && chip.reg() === 0x43, "before the SoftDevice: touch(3) keeps the skip bits" + e);
  chip.untouch(); chip.on();
  e = tryIt(() => chip.touch(5));
  check(!e && chip.reg() === 0x45, "with the SoftDevice on: touch(5) goes through the SoftDevice" + e);
  e = tryIt(() => chip.touch(2));
  check(!e && chip.reg() === 0x42, "touch(2) after touch(5) leaves no old code bits" + e);
  e = tryIt(() => chip.untouch());
  check(!e && chip.reg() === 0x40 && !!chip.skipBit(4) && !chip.skipBit(3), "untouch() leaves only the skip bits" + e);
  const setup = cBody("setup"), iOn = setup.indexOf("sdOn = true"), iBegin = setup.indexOf("Bluefruit.begin(");
  check(iBegin > 0 && iOn > iBegin, "setup() switches to the SoftDevice calls after Bluefruit.begin()");
}

// ---- 5. SCL held low at boot ----
{
  // The PCA9548A keeps its channel across an MCU reset (its RST is wired to 3V3). With that
  // channel's SCL shorted, the first Wire transaction after the reset hangs with code 7, so no
  // sid is ever blamed and the glove resets forever.
  const setup = cBody("setup"), iGuard = setup.indexOf("sclLow()"), iFirst = setup.indexOf("tcaDisable()");
  check(iGuard > 0 && iGuard < iFirst, "setup() reads the SCL level before the first finger-bus transaction");
  check(/if\(!busHeld\) *tcaDisable\(\)/.test(setup) && /if\(busHeld \|\| skipBit\(sid\)\)/.test(setup), "a held bus leaves the fingers absent, untouched");
}

// ---- 6. absent retry ----
{
  const run = (absent, revive, scl = false) => new Function("absent", "revive", "scl", `
    const NUM_SENSORS=6,RECOVER_MS=2000,ABSENT_RETRY_MS=5000,CH=[0,1,2,3,4];
    let now=0,lastRecoverMs=0,lastAbsentTryMs=0,busDeadRun=0,nextAbsent=0;const tried=[],z=()=>new Array(6).fill(0);
    const present=[0,1,2,3,4,5].map(i=>!absent.includes(i)),sameCount=z(),failRun=z(),stuck=z(),recoveries=z();
    const millis=()=>now,touch=()=>{},untouch=()=>{},skipBit=()=>false,needsRecovery=()=>false,sclLow=()=>scl;
    const Serial={print(){},println(){}};
    const initHand=()=>{tried.push(0);return revive.includes(0);},initFinger=(sid)=>{tried.push(sid);return revive.includes(sid);},initFingerOnce=initFinger;
    ${cFn("serviceRecovery", "")}
    for(;now<60000;now+=20)serviceRecovery();
    return {tried:[...new Set(tried)].join(),present};`)(absent, revive, scl);
  const a = run([2, 5], [5]);
  check(a.present[5], `index dead, pinky plugged back in: the retry reaches the pinky (tried sid ${a.tried})`);
  const b = run([0, 1, 2, 3, 4, 5], [0], true);
  check(b.tried === "0" && b.present[0], `SCL held low: only the hand (Wire1) is retried (tried sid ${b.tried})`);
}
process.exit(failed ? 1 : 0);
