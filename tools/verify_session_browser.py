#!/usr/bin/env python3
"""verify_session_browser.py - one whole FIVE session in headless Chrome, with a fake glove.

The page runs unmodified. A stand-in for Web Bluetooth sends it real recorded frames
(10-touch-detection/calibration_2026-12-16_run2.json) at 50 Hz, and a script clicks the
same buttons as ml/data-session-guide.md: Connect, Calibrate, turn the hand, Record 60 s,
Check noise, Start batch, Space for every prompt, Export. Five recorded poses stand in for
the five letters. On the way the ring drops out for 1 s and one rep is taken back.
Then check_dataset.py reads the exported file.

Chrome's virtual clock runs the 10 min session in well under a minute.
Usage: python tools/verify_session_browser.py   (SKIP if there is no Chrome)
"""
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from verify_page_errors import CHROME

HERE = Path(__file__).resolve().parent
REC = HERE.parent / "10-touch-detection" / "calibration_2026-12-16_run2.json"
POSE = {"A": "FIST", "B": "SPREAD", "L": "TI ring", "V": "TM ring", "Y": "TP ring"}

# Runs before the page's own script: the fake glove, and no 3D drawing (slow without a GPU).
FAKE = r"""
window.__errs=[]; addEventListener("error",e=>__errs.push("uncaught: "+e.message));
addEventListener("unhandledrejection",e=>__errs.push("rejected: "+(e.reason&&e.reason.message)));
THREE.WebGLRenderer=function(){return {domElement:document.createElement("canvas"),setSize(){},setPixelRatio(){},setClearColor(){},render(){},setAnimationLoop(f){setInterval(()=>f(performance.now()),250);}};};
window.requestAnimationFrame=f=>setTimeout(()=>f(performance.now()),250);
const SEG=__SEG__;
let rnd=1; const dither=()=>{rnd=rnd*48271%2147483647;return rnd%5-2;};   // a real IMU never repeats: without this the same recorded window twice reads as a stuck sensor
const glove={seg:"STILL",i:0,dir:1,seq:0,t:1000,mask:0x7F,cb:null,on:false};
glove.play=n=>{glove.seg=n;glove.i=0;glove.dir=1;};
glove.tick=()=>{
  if(!glove.on)return;
  const rows=SEG[glove.seg], row=rows[glove.i];
  if(glove.i+glove.dir<0||glove.i+glove.dir>=rows.length)glove.dir=-glove.dir;   // back and forth: no jump where the recording ends
  glove.i+=glove.dir; glove.t+=20;
  const dv=new DataView(new ArrayBuffer(80));
  dv.setUint8(0,0xAB);dv.setUint8(1,glove.seq++&255);dv.setUint32(2,glove.t,true);dv.setUint8(6,glove.mask);
  for(let s=0;s<6;s++)for(let a=0;a<6;a++)
    dv.setInt16(7+12*s+2*a,(glove.mask>>s&1)?Math.round(row[6*s+a]*(a<3?8192:16.384))+dither():0,true);
  let ck=0;for(let k=0;k<79;k++)ck^=dv.getUint8(k);dv.setUint8(79,ck);
  glove.cb({target:{value:dv}});
};
setInterval(glove.tick,20);
const chr={addEventListener:(n,f)=>{glove.cb=f;},removeEventListener(){glove.cb=()=>{};},startNotifications:async()=>{glove.on=true;}};
const dev={name:"HandRig-6IMU-v6",addEventListener(){},removeEventListener(){},gatt:{connected:false,
  connect:async()=>{dev.gatt.connected=true;return {getPrimaryService:async()=>({getCharacteristic:async()=>chr})};},disconnect(){}}};
Object.defineProperty(navigator,"bluetooth",{value:{requestDevice:async()=>dev}});
const blobs=[]; const mk=URL.createObjectURL; URL.createObjectURL=b=>{blobs.push(b);return mk.call(URL,b);};
"""

# Runs after the page's script: the person at the desk.
DRIVE = r"""
(async()=>{
  const out={log:[]}, $=id=>document.getElementById(id), wait=ms=>new Promise(r=>setTimeout(r,ms));
  const until=async(what,f,ms)=>{const t=performance.now();while(!f()){if(performance.now()-t>ms)throw new Error("timeout: "+what+" | status: "+$("status").textContent);await wait(50);}};
  const press=code=>document.body.dispatchEvent(new KeyboardEvent("keydown",{code,bubbles:true,cancelable:true}));
  const click=id=>{if($(id).disabled)throw new Error(id+" is disabled | status: "+$("status").textContent);$(id).click();};
  const letter=()=>{const e=document.querySelector("#batchPrompt .pletter");return e&&e.textContent;};
  const total=()=>batchRows.length;
  try{
    click("conn"); await until("connect",()=>linkUp,3000); await wait(1500);
    click("cal"); await until("calibration",()=>calState==="done",25000);
    glove.play("MOVE"); await until("mount check",()=>mountChecked,30000);
    glove.play("STILL"); await wait(2000);
    click("rec"); await wait(62000); click("rec"); click("noisecheck");
    out.noise=$("noiseResult").textContent; out.noiseText=$("noisePanel").querySelector("pre").textContent; click("noiseClose");
    click("batchToggle"); await until("batch calibration",()=>batchState==="armed",25000);
    let undone=false, dropped=false;
    for(let guard=0;batchActive&&guard<70;guard++){
      const l=letter(), n=total();
      glove.play(l); await wait(1500);
      if(n===20&&!dropped){dropped=true;glove.mask=0x7F&~(1<<4);await wait(1000);glove.mask=0x7F;await wait(1500);}
      press("Space");
      await until("rep "+n+" "+l,()=>total()>n||$("batchflash").className.includes("bad"),4000);
      if(total()===n){out.log.push(l+": "+$("status").textContent);await wait(2000);continue;}
      if(n===10&&!undone){undone=true;press("Backspace");if(total()!==n||letter()!==l)throw new Error("undo: "+total()+" reps, prompt "+letter());}
      await until("recal",()=>!batchActive||batchState==="armed",7000);
    }
    // the letter model on the finished batch hand: load a model that always says A, see it on the stage
    out.letterHidden=!$("letterOut").classList.contains("show");
    out.reps=total(); out.active=batchActive; out.status=$("status").textContent;
    click("batchCsv"); out.csv=await blobs.at(-1).text(); out.left=total();
    setLetterModel({schema:1,features:"G18",classes:["A","B"],mean:Array(18).fill(0),std:Array(18).fill(1),kind:"logreg",W:[Array(18).fill(0),Array(18).fill(0)],b:[5,0],tau:0.8,margin:0.2,trainedOn:["x"]});
    glove.play("A"); await wait(2500);
    out.letter=[$("letterOut").classList.contains("show"),$("letterOut").children[0].textContent,$("letterOut").children[1].textContent];
  }catch(e){out.error=String(e&&e.message||e);}
  out.errs=__errs; out.seconds=Math.round(performance.now()/1000);
  const p=document.createElement("script");p.type="application/json";p.id="RESULT";p.textContent=btoa(unescape(encodeURIComponent(JSON.stringify(out))));
  document.body.appendChild(p);
})();
"""


def segments():
    cal = json.loads(REC.read_text(encoding="utf-8"))
    rows, marks = cal["raw"]["rows"], {m["name"]: m for m in cal["marks"]}

    def cut(name, a, b):
        return [r[2:] for r in rows[marks[name][a]:marks[name][b]]]
    seg = {"STILL": cut("STILL", "f0", "f1"), "MOVE": cut("MOVE", "fHold", "f1")}
    seg.update({letter: cut(pose, "fHold", "f1") for letter, pose in POSE.items()})
    return seg


def main():
    chrome = next((c for c in CHROME if os.path.exists(c)), None)
    if not chrome:
        print("SKIP: no Chrome found")
        return 0
    src = (HERE / "handrig_dashboard.html").read_text(encoding="utf-8")
    src, n = re.subn(r"function noteError\((\w+),(\w+)\)\{",
                     r"function noteError(\1,\2){__errs.push(String(\1)+': '+String(\2&&\2.message||\2));", src, count=1)
    assert n == 1, "noteError(kind,err) not found, update this test"
    fake = FAKE.replace("__SEG__", json.dumps(segments(), separators=(",", ":")))
    src = src.replace("<script>", "<script>" + fake + "</script>\n<script>", 1)
    i = src.rindex("</body>")
    src = src[:i] + "<script>" + DRIVE + "</script>" + src[i:]
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        page = Path(tmp) / "session.html"
        page.write_text(src, encoding="utf-8")
        dom = subprocess.run([chrome, "--headless=new", "--disable-gpu", "--window-size=1440,900",
                              "--virtual-time-budget=900000", "--user-data-dir=" + str(Path(tmp) / "prof"),
                              "--dump-dom", page.as_uri()],
                             capture_output=True, text=True, encoding="utf-8", timeout=240).stdout
        m = re.search(r'id="RESULT">([^<]+)<', dom)
        if not m:
            print("FAIL: the session did not finish")
            return 1
        import base64
        out = json.loads(base64.b64decode(m.group(1)).decode("utf-8"))
        fails = []

        def check(ok, msg):
            print(("ok   " if ok else "FAIL ") + msg)
            if not ok:
                fails.append(msg)
        check("error" not in out, "session ran through" + (": " + out["error"] if "error" in out else f" ({out['seconds']} s of session time)"))
        check(not out["errs"], f"no JS errors {out['errs'][:3]}")
        check(out.get("noise") == "GO", f"noise check: {out.get('noise')} {'' if out.get('noise') == 'GO' else out.get('noiseText')}")
        check(out.get("reps") == 50 and out.get("active") is False, f"{out.get('reps')} reps, batch stopped by itself")
        print(f"     refused presses: {len(out['log'])} {out['log'][:4]}")
        check(out.get("letterHidden") and out.get("letter", [0, 0])[:2] == [True, "A"], f"live letter shows once a model is loaded: {out.get('letter')}")
        if out.get("csv"):
            check(out["left"] == 0, "nothing left in memory after the export")
            f = Path(tmp) / "handrig_batch_FIVE_01_1.csv"
            f.write_text(out["csv"], encoding="utf-8")
            r = subprocess.run([sys.executable, str(HERE / "check_dataset.py"), str(f)], capture_output=True, text=True)
            check(r.returncode == 0 and "looks like" not in r.stdout, "check_dataset.py: PASS, no suspect labels")
            meta = json.loads(next(ln for ln in out["csv"].splitlines() if ln.startswith("# meta "))[7:])
            check(any(meta["dropped"]) and not all(meta["dropped"]) and {s for d in meta["dropped"] for s in d} == {4},
                  f"ring dropout flagged on {sum(map(bool, meta['dropped']))} of {len(meta['dropped'])} rows")
            if r.returncode:
                print(r.stdout)
    print("FAIL" if fails else "PASS")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
