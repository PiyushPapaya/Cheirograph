"""verify_page_errors.py - load the dashboard in headless Chrome and fail on any JS error.

The render loop and the card refresh catch their own errors (noteError) so one bad frame
can't stop drawing for good. The cost: a bug that throws every frame shows nothing in the
console. On 2026-12-16 a leftover variable made applyContact throw every frame and the 3D
hand never drew, while every other test passed. This test injects a hook that records
noteError calls and uncaught errors, lets the page run for a few seconds without a glove,
and reads the result back from the page title.

    python tools/verify_page_errors.py
"""
import json, os, re, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PAGE = os.path.join(HERE, "handrig_dashboard.html")
CHROME = [r"C:\Program Files\Google\Chrome\Application\chrome.exe",
          r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
          "/usr/bin/google-chrome", "/usr/bin/chromium"]

HOOK = ("<script>window.__errs=[];addEventListener('error',e=>__errs.push('uncaught:'+e.message));"
        "setTimeout(()=>{document.title='ERRS:'+JSON.stringify(__errs)},2500);</script>")


def main():
    chrome = next((c for c in CHROME if os.path.exists(c)), None)
    if not chrome:
        print("SKIP: no Chrome found")
        return 0
    src = open(PAGE, encoding="utf-8").read()
    # record every caught error too: noteError(kind, err) is the page's single sink
    src, n = re.subn(r"function noteError\((\w+),(\w+)\)\{",
                     r"function noteError(\1,\2){__errs.push(String(\1)+':'+String(\2&&\2.message||\2));",
                     src, count=1)
    if n != 1:
        print("FAIL: noteError(kind,err) not found, update this test")
        return 1
    src = src.replace("<script>", HOOK + "<script>", 1)
    # same folder as the page, so relative paths behave the same
    fd, tmp = tempfile.mkstemp(suffix=".html", dir=HERE, prefix="__smoke_")
    os.close(fd)
    prof = tempfile.mkdtemp(prefix="chr_smoke_")
    try:
        open(tmp, "w", encoding="utf-8").write(src)
        out = subprocess.run([chrome, "--headless=new", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--window-size=1440,900",
                              "--virtual-time-budget=4000", "--user-data-dir=" + prof,
                              "--dump-dom", "file:///" + tmp.replace("\\", "/")],
                             capture_output=True, text=True, encoding="utf-8", timeout=90).stdout
    finally:
        os.remove(tmp)
    m = re.search(r"<title>ERRS:(.*?)</title>", out, re.S)
    if not m:
        print("FAIL: the page did not finish loading (no ERRS title)")
        return 1
    errs = json.loads(m.group(1).replace("&amp;", "&").replace("&quot;", '"'))
    uniq = sorted(set(errs))
    if uniq:
        print("FAIL: %d JS errors while idle, e.g. %s" % (len(errs), uniq[:3]))
        return 1
    print("PASS: dashboard loads and runs 2.5 s without a JS error")
    return 0


if __name__ == "__main__":
    sys.exit(main())
