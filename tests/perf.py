#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
what's in your drawer — 프레임 측정 하네스 (v0.8.2)
iPhone 크기(390x844, DPR 3) + CPU 4배 스로틀에서
 옷장 드래그 / 문 열기 · 카드 열기 / 가만히 두기 구간의 rAF 프레임 간격을 잽니다.
실행: LD_LIBRARY_PATH=... python3.12 -u tests/perf.py
"""
import json
import os
import statistics
import sys
import time
from functools import partial
from http.server import SimpleHTTPRequestHandler
import socketserver
import threading

from playwright.sync_api import sync_playwright

ROOT = os.environ.get("PERF_ROOT") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORT = int(os.environ.get("PERF_PORT", "8795"))
URL = "http://127.0.0.1:%d/index.html" % PORT

SAMPLE_STATE = json.dumps({"on": True, "hidden": []})

FRAME_PROBE = """
() => {
  window.__f = { t: [], on: false };
  const tick = (ts) => {
    if (window.__f.on) window.__f.t.push(ts);
    requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
}
"""

START = "() => { window.__f.t = []; window.__f.on = true; }"
STOP = "() => { window.__f.on = false; return window.__f.t.slice(); }"

DRAG = """
async (dx) => {
  const el = document.getElementById('stage');
  const opts = (x) => ({bubbles:true, cancelable:true, pointerId:1, pointerType:'touch', isPrimary:true,
                        clientX:x, clientY:420, width:1, height:1, pressure:0.5});
  el.dispatchEvent(new PointerEvent('pointerdown', opts(300)));
  const steps = 30;
  for (let i = 1; i <= steps; i++) {
    el.dispatchEvent(new PointerEvent('pointermove', opts(300 + dx * i / steps)));
    await new Promise(r => requestAnimationFrame(r));
  }
  el.dispatchEvent(new PointerEvent('pointerup', opts(300 + dx)));
  await new Promise(r => setTimeout(r, 900));
}
"""

# 손을 뗀 직후(스프링 정착 + 도착 칸 렌더 + 문 열림)만 따로 재기
SETTLE_PROBE = """
async () => {
  const gaps = [];
  const el = document.getElementById('stage');
  const opts = (x) => ({bubbles:true, cancelable:true, pointerId:1, pointerType:'touch', isPrimary:true,
                        clientX:x, clientY:420, width:1, height:1, pressure:0.5});
  el.dispatchEvent(new PointerEvent('pointerdown', opts(300)));
  for (let i = 1; i <= 24; i++) {
    el.dispatchEvent(new PointerEvent('pointermove', opts(300 - 300 * i / 24)));
    await new Promise(r => requestAnimationFrame(r));
  }
  let last = performance.now();
  el.dispatchEvent(new PointerEvent('pointerup', opts(0)));
  const t0 = last;
  await new Promise((done) => {
    const tick = (ts) => {
      gaps.push(ts - last); last = ts;
      if (ts - t0 < 900) requestAnimationFrame(tick); else done();
    };
    requestAnimationFrame(tick);
  });
  gaps.shift();
  gaps.sort((a,b)=>a-b);
  const n = gaps.length || 1;
  return { frames: gaps.length, p50: Math.round(gaps[Math.floor(n*0.5)]||0),
           p95: Math.round(gaps[Math.floor(n*0.95)]||0), max: Math.round(gaps[n-1]||0),
           "jank>33ms": Math.round(100*gaps.filter(g=>g>33).length/n),
           "jank>50ms": Math.round(100*gaps.filter(g=>g>50).length/n) };
}
"""


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


def serve():
    socketserver.TCPServer.allow_reuse_address = True
    httpd = socketserver.TCPServer(("127.0.0.1", PORT), partial(Quiet, directory=ROOT))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


def stats(ts):
    if len(ts) < 3:
        return None
    gaps = [(ts[i] - ts[i - 1]) for i in range(1, len(ts))]
    gaps.sort()
    n = len(gaps)
    p = lambda q: gaps[min(n - 1, int(q * n))]
    return {
        "frames": n,
        "p50": round(statistics.median(gaps), 1),
        "p95": round(p(0.95), 1),
        "max": round(gaps[-1], 1),
        "jank>33ms": round(100.0 * sum(1 for g in gaps if g > 33) / n, 1),
        "jank>50ms": round(100.0 * sum(1 for g in gaps if g > 50) / n, 1),
        "fps": round(1000.0 / statistics.median(gaps), 1),
    }


def main():
    httpd = serve()
    out = {}
    try:
        with sync_playwright() as pw:
            b = pw.chromium.launch(args=["--no-sandbox", "--disable-dev-shm-usage"])
            ctx = b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=3,
                                is_mobile=True, has_touch=True)
            page = ctx.new_page()
            errs = []
            page.on("pageerror", lambda e: errs.append(str(e)))
            page.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
            page.route("https://cdn.jsdelivr.net/**", lambda r: r.abort())

            cdp = ctx.new_cdp_session(page)
            cdp.send("Emulation.setCPUThrottlingRate", {"rate": 4})

            page.goto(URL + "?t=%d" % int(time.time() * 1000))
            page.evaluate("(s)=>{ localStorage.setItem('wid_samples_v1', s); }", SAMPLE_STATE)
            page.reload()
            page.wait_for_timeout(1500)
            if page.is_visible("#onLater"):
                page.click("#onLater")
                page.wait_for_timeout(300)
            page.evaluate(FRAME_PROBE)

            # 실제 옷장처럼: 샘플 22벌 + 내 옷 18벌(사진 포함)
            page.evaluate("""() => {
              const seeds=['sm_t1','sm_t2','sm_t3','sm_p1','sm_p2','sm_o1','sm_o2','sm_a1','sm_g1','sm_s1','sm_s2','sm_k1'];
              const cats=['상의','하의','아우터','모자','가방','신발','양말'];
              const where={상의:'basic',하의:'basic',아우터:'outer',모자:'acc',가방:'acc',신발:'shoes',양말:'socks'};
              for(let i=0;i<18;i++){
                const cat=cats[i%7], sd=seeds[i%seeds.length];
                __wid.addRaw(where[cat],{id:'heavy'+i,name:'내 옷 '+i,chip:cat,cut:'shirt',color:'#b9a480',
                  photo:'assets/samples/'+sd+'.webp',photoHi:'assets/samples/lg/'+sd+'.webp',
                  model:'테스트 옷',material:'면 100%',wash:'찬물',wears:1,limit:8,mine:true});
              }
            }""")
            page.wait_for_timeout(600)

            # 1) 문 열린 기본 옷장에서 옷장 시야 드래그
            page.evaluate("() => { __wid.goToStation(__wid.S.basic); }")
            page.wait_for_timeout(900)
            page.evaluate("() => { const s=__wid.S.basic; __wid.openStation(s); }")
            page.wait_for_timeout(900)
            page.evaluate(START)
            page.evaluate(DRAG, -260)
            out["drag_closet"] = stats(page.evaluate(STOP))

            # 2) 카드 열기 (옷 꺼내기 → 시트 전환)
            ids = page.evaluate("() => __wid.rowsOf(__wid.S.basic)[0].map(i=>i.id)")
            if ids:
                page.evaluate(START)
                page.evaluate("(id) => __wid.selectItem(id)", ids[0])
                page.wait_for_timeout(80)
                out["open_card"] = stats(page.evaluate(STOP))
                page.evaluate("() => __wid.closeCard()")
                page.wait_for_timeout(500)

            # 3) 가만히 두기 (구름·LED 등 상시 애니메이션)
            page.evaluate(START)
            page.wait_for_timeout(2500)
            out["idle"] = stats(page.evaluate(STOP))

            # 3b) 옷장 → 옷장 연속 스와이프 (사용자가 "프레임이 끊긴다"고 한 지점)
            page.evaluate("() => { __wid.goToStation(__wid.S.basic); }")
            page.wait_for_timeout(1000)
            page.evaluate("() => { const s=__wid.S.basic; __wid.openStation(s); }")
            page.wait_for_timeout(800)
            # 스와이프 동안의 레이아웃/스타일 재계산 횟수 (강제 리플로우 측정)
            cdp.send("Performance.enable")
            m0 = {m["name"]: m["value"] for m in cdp.send("Performance.getMetrics")["metrics"]}
            page.evaluate(START)
            for _ in range(4):
                page.evaluate(DRAG, -320)
            out["station_swipes"] = stats(page.evaluate(STOP))
            m1 = {m["name"]: m["value"] for m in cdp.send("Performance.getMetrics")["metrics"]}
            out["swipe_layout"] = {
                "layouts": int(m1.get("LayoutCount", 0) - m0.get("LayoutCount", 0)),
                "style_recalcs": int(m1.get("RecalcStyleCount", 0) - m0.get("RecalcStyleCount", 0)),
                "layout_ms": round(1000 * (m1.get("LayoutDuration", 0) - m0.get("LayoutDuration", 0)), 1),
                "style_ms": round(1000 * (m1.get("RecalcStyleDuration", 0) - m0.get("RecalcStyleDuration", 0)), 1),
            }

            # 3b-2) 같은 구간을 되돌아오기 (이미 한 번 그린 칸 = 두 번째 방문)
            page.evaluate(START)
            for _ in range(4):
                page.evaluate(DRAG, 320)
            out["station_swipes_return"] = stats(page.evaluate(STOP))

            # 3c) 한 번 넘기고 손을 뗀 뒤 정착 구간만
            page.evaluate("() => { __wid.goToStation(__wid.S.basic); }")
            page.wait_for_timeout(900)
            out["swipe_settle"] = page.evaluate(SETTLE_PROBE)

            # 4) 목록 시트 열기
            page.evaluate(START)
            page.evaluate("() => __wid.list.open()")
            page.wait_for_timeout(80)
            out["open_list"] = stats(page.evaluate(STOP))
            page.evaluate("() => __wid.closeCard()")

            out["console_errors"] = errs[:5]
            out["dom_nodes"] = page.evaluate("() => document.getElementsByTagName('*').length")
            b.close()
    finally:
        httpd.shutdown()
    print(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    sys.exit(main())
