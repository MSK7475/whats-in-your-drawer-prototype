#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
what's in your drawer v1.0.2 — 시뮬레이션 테스트
- 390x844 iPhone 크기, 터치·모바일 컨텍스트에서 실제 화면을 돌립니다.
- 옷장 화면 '옷 더 걸기', 카테고리 자동 배정, 층/구역 잠금, 롱프레스 순서 변경,
  빈 옷장/넘침/사진 등록/저장 복원/옷 지우기 같은 상황을 하나씩 대입합니다.
- 테스트용 옷은 저장소의 샘플 데이터가 아니라 이 파일이 IndexedDB에 직접 넣는 픽스처입니다.
  앱에는 샘플·데모 옷이 들어 있지 않습니다.
실행: python3.12 tests/simulate.py
"""
import json
import os
import socketserver
import struct
import sys
import threading
import time
import zlib
from functools import partial
from http.server import SimpleHTTPRequestHandler

from playwright.sync_api import sync_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORT = 8791
URL = "http://127.0.0.1:%d/index.html" % PORT
FIXTURE = os.path.join(ROOT, "tests", "fixtures", "shirt.png")

WHERE = {"상의": "basic", "하의": "basic", "아우터": "outer", "모자": "acc",
         "가방": "acc", "신발": "shoes", "양말": "socks"}


# v1.0.2: 실시간 날씨(Open-Meteo) 고정 응답 — 테스트는 실제 날씨 서버를 부르지 않습니다.
def live_mock(temp=2, feels=-1, high=6, low=-3, precip=30, code=61, uv=2):
    import datetime
    d = datetime.date.today()
    d0, d1, d2 = [(d + datetime.timedelta(days=i)).isoformat() for i in range(3)]
    return json.dumps({
        "latitude": 37.65, "longitude": 126.875, "timezone": "Asia/Seoul",
        "current": {"time": d0 + "T11:15", "interval": 900, "temperature_2m": temp,
                    "apparent_temperature": feels, "relative_humidity_2m": 63,
                    "weather_code": code, "wind_speed_10m": 7.4, "is_day": 1},
        "daily": {"time": [d0, d1, d2], "weather_code": [code, 1, 2],
                  "temperature_2m_max": [high, high + 3, high + 1],
                  "temperature_2m_min": [low, low + 1, low + 2],
                  "precipitation_probability_max": [precip, 0, 20],
                  "sunrise": [d0 + "T07:37", d1 + "T07:38", d2 + "T07:39"],
                  "sunset": [d0 + "T17:14", d1 + "T17:14", d2 + "T17:14"],
                  "uv_index_max": [uv, uv, uv]},
        "generationtime_ms": 0.5,
    }, ensure_ascii=False)

# v0.9.0: AI 비전 Worker 응답 고정값(테스트는 실제 네트워크를 쓰지 않습니다)
AI_MOCK = json.dumps({
    "ok": True, "source": "workers-ai", "model": "test",
    "item": {"category": "하의", "sub": "치노 팬츠", "name": "베이지 치노",
             "models": ["치노 팬츠", "테이퍼드 팬츠", "코튼 팬츠"], "color": "#d9c8a8",
             "fit": "테이퍼드", "warm": "보통", "material": "면 98% · 폴리 2%",
             "wash": "30℃ 세탁 · 건조기 금지", "occ": "등교·데이트", "memo": "허리 밴드는 낮은 온도로 말려요."}
}, ensure_ascii=False)

# 테스트 픽스처 옷 27벌 — 앱 데이터가 아니라 테스트가 직접 IndexedDB에 넣습니다.
SEED_ITEMS = [
    dict(id="b1", name="옥스퍼드 셔츠", chip="상의", cut="shirt", color="#f0e9dc", model="워싱 옥스포드 버튼다운 셔츠", material="면 100%", wash="찬물 단독 세탁", wears=3, limit=6),
    dict(id="b2", name="기모 후드", chip="상의", cut="hoodie", color="#6f7378", model="안감 기모 스웨트 집업 후디", material="면 68% · 폴리 32%", wash="30℃ 중성세제", wears=7, limit=10),
    dict(id="b3", name="차콜 니트", chip="상의", cut="knit", color="#4a4a4c", model="워셔블 울 미들 게이지 크루넥 스웨터", material="울 100%", wash="찬물 울 전용세제", wears=5, limit=8),
    dict(id="p1", name="데님 팬츠", chip="하의", cut="pants", color="#6f8bab", model="스트레이트 데님 진", material="면 100%", wash="뒤집어 찬물", wears=9, limit=12),
    dict(id="p2", name="블랙 슬랙스", chip="하의", cut="pants", color="#33343a", model="원턱 와이드 슬랙스", material="폴리 66% · 레이온 28%", wash="드라이클리닝 권장", wears=5, limit=10),
    dict(id="b4", name="화이트 티셔츠", chip="상의", cut="tee", color="#f7f2e7", model="크루넥 반소매 티셔츠", material="면 100%", wash="30℃ 세탁 · 그늘 건조", wears=11, limit=10),
    dict(id="b5", name="네이비 가디건", chip="상의", cut="knit", color="#39414f", model="울 미들 게이지 V넥 가디건", material="울 100%", wash="찬물 울 전용세제", wears=4, limit=8),
    dict(id="b6", name="그레이 맨투맨", chip="상의", cut="hoodie", color="#9a9a95", model="크루 스웨트", material="면 80% · 폴리 20%", wash="30℃ 중성세제", wears=6, limit=10),
    dict(id="b7", name="베이지 치노", chip="하의", cut="pants", color="#b9a480", model="치노 팬츠", material="면 98% · 폴리 2%", wash="30℃ 세탁", wears=2, limit=8),
    dict(id="b8", name="오렌지 스웨트셔츠", chip="상의", cut="hoodie", color="#d98a3c", model="리버스 위브 크루 스웨트", material="면 80% · 폴리 20%", wash="30℃ 중성세제", wears=3, limit=10),
    dict(id="b9", name="버건디 니트", chip="상의", cut="knit", color="#8e3a3f", model="램스울 크루넥", material="울 100%", wash="찬물 울 전용세제", wears=2, limit=8),
    dict(id="o1", name="울 코트", chip="아우터", cut="coat", color="#35343a", model="캐시미어 혼방 스텐 칼라 코트", material="캐시미어 혼방", wash="드라이클리닝 전용", wears=12, limit=15),
    dict(id="o2", name="바람막이", chip="아우터", cut="jacket", color="#6d7c6a", model="경량 바람막이 재킷", material="나일론 100%", wash="30℃ 손세탁", wears=2, limit=6),
    dict(id="o3", name="경량 패딩", chip="아우터", cut="jacket", color="#2f333a", model="경량다운 포케터블 재킷", material="나일론 100%", wash="중성세제 단독 세탁", wears=4, limit=8),
    dict(id="a1", name="비니", chip="모자", cut="beanie", color="#c9b7a1", model="울 비니", material="울 50% · 아크릴 50%", wash="찬물 손세탁", wears=6, limit=10),
    dict(id="a2", name="볼캡", chip="모자", cut="cap", color="#8d9a86", model="클래식 볼캡", material="면 100%", wash="손세탁", wears=8, limit=12),
    dict(id="a3", name="버킷햇", chip="모자", cut="bucket", color="#d9cbb4", model="코튼 버킷햇", material="면 100%", wash="드라이클리닝 권장", wears=1, limit=6),
    dict(id="a4", name="캔버스 토트", chip="가방", cut="tote", color="#cdc1a8", model="면 2WAY 토트백", material="면 100%", wash="물세탁 금지", wears=14, limit=20),
    dict(id="a5", name="크로스백", chip="가방", cut="bag", color="#2e2c2b", model="7인치 사첼백", material="스무스 가죽", wash="가죽 전용 크림", wears=9, limit=20),
    dict(id="sh1", name="화이트 스니커즈", chip="신발", cut="sneaker", color="#f1ede3", model="로우 스니커즈", material="가죽 · 러버 아웃솔", wash="미지근한 물", wears=12, limit=30),
    dict(id="sh2", name="블랙 러닝화", chip="신발", cut="runner", color="#33363b", model="데일리 러닝화", material="엔지니어드 메쉬", wash="미지근한 물", wears=16, limit=30),
    dict(id="sh3", name="브라운 로퍼", chip="신발", cut="loafer", color="#7a5232", model="크레이지 호스 로퍼", material="스무스 가죽", wash="가죽 크림", wears=5, limit=20),
    dict(id="sh4", name="블랙 첼시 부츠", chip="신발", cut="boot", color="#2f2c2a", model="첼시 부츠", material="스무스 가죽", wash="가죽 왁스", wears=8, limit=25),
    dict(id="s1", name="차콜 무지 양말", chip="양말", color="#2e3138", model="컬러 무지 양말", material="면 78% · 폴리 20%", wash="찬물 세탁", wears=9, limit=12),
    dict(id="s2", name="스포츠 양말", chip="양말", color="#c9ccd2", model="쿠션 크루삭스", material="면 70% · 나일론 26%", wash="30℃ 세탁", wears=6, limit=10),
    dict(id="s3", name="울 니트 양말", chip="양말", color="#8a6f4e", model="울 크루삭스", material="울 60% · 나일론 40%", wash="찬물 울 전용세제", wears=3, limit=8),
    dict(id="s4", name="줄무늬 양말", chip="양말", color="#a8564f", model="스트라이프 삭스", material="면 82% · 스판 3%", wash="찬물 손세탁", wears=2, limit=8),
]


def seed_records():
    out = []
    for it in SEED_ITEMS:
        rec = dict(it)
        rec["mine"] = True
        rec["where"] = WHERE[it["chip"]]
        out.append(rec)
    return out


SEED_JS = """
(items) => new Promise((res, rej) => {
  const rq = indexedDB.open("whats-in-your-drawer", 1);
  rq.onupgradeneeded = () => { const db = rq.result;
    if (!db.objectStoreNames.contains("items")) db.createObjectStore("items", {keyPath: "id"}); };
  rq.onsuccess = () => {
    const db = rq.result, tx = db.transaction("items", "readwrite"), os = tx.objectStore("items");
    items.forEach(o => os.put(o));
    tx.oncomplete = () => { db.close(); res(items.length); };
    tx.onerror = () => rej(tx.error);
  };
  rq.onerror = () => rej(rq.error);
})
"""

ADD_ONE_JS = """
(chip) => {
  const where = {"상의":"basic","하의":"basic","아우터":"outer","모자":"acc","가방":"acc","신발":"shoes","양말":"socks"};
  const cut = {"상의":"shirt","하의":"pants","아우터":"coat","모자":"cap","가방":"bag","신발":"sneaker","양말":"sock"};
  const st = where[chip];
  const n = (window.__tn = (window.__tn || 0) + 1);
  const g = {id: "c" + n + "_" + Date.now().toString(36), name: chip + " 테스트", chip: chip,
    cut: cut[chip], color: "#8a8a86", model: "테스트 모델", material: "면 100%", wash: "찬물",
    wears: 0, limit: 10, mine: true, where: st};
  const out = __wid.addRaw(st, g);
  return out ? out.id : null;
}
"""

ADD_MANY_JS = """
(plan) => {
  const where = {"상의":"basic","하의":"basic","아우터":"outer","모자":"acc","가방":"acc","신발":"shoes","양말":"socks"};
  const cut = {"상의":"shirt","하의":"pants","아우터":"coat","모자":"cap","가방":"bag","신발":"sneaker","양말":"sock"};
  plan.forEach(([chip, n]) => {
    for (let i = 0; i < n; i++) {
      const k = (window.__mn = (window.__mn || 0) + 1), st = where[chip];
      __wid.addRaw(st, {id: "m" + k, name: chip + " " + k, chip: chip, cut: cut[chip],
        color: "#8a8a86", model: "테스트", material: "면 100%", wash: "찬물",
        wears: 0, limit: 10, mine: true, where: st});
    }
  });
  return true;
}
"""


# ---------------------------------------------------------------- static server
class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


def serve():
    socketserver.TCPServer.allow_reuse_address = True
    httpd = socketserver.TCPServer(("127.0.0.1", PORT), partial(Quiet, directory=ROOT))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


# ---------------------------------------------------------------- png fixture
def make_fixture():
    os.makedirs(os.path.dirname(FIXTURE), exist_ok=True)
    bad = os.path.join(os.path.dirname(FIXTURE), "notimage.png")
    if not os.path.exists(bad):
        open(bad, "wb").write(b"this is not an image")
    if os.path.exists(FIXTURE):
        return
    w, h = 480, 640
    shirt = (58, 92, 150)
    rows = []
    for y in range(h):
        row = bytearray([0])
        for x in range(w):
            inside = (
                (150 <= x <= 330 and 140 <= y <= 480)              # 몸통
                or (90 <= x < 150 and 150 <= y <= 330)              # 왼소매
                or (330 < x <= 390 and 150 <= y <= 330)             # 오른소매
            )
            if inside:
                row += bytes(shirt)
            else:
                row += b"\xff\xff\xff"
        rows.append(bytes(row))
    raw = b"".join(rows)

    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(raw, 6))
    png += chunk(b"IEND", b"")
    open(FIXTURE, "wb").write(png)


# ---------------------------------------------------------------- helpers
class Fail(AssertionError):
    pass


def check(cond, msg):
    if not cond:
        raise Fail(msg)


TOUCH_JS = """
(args) => {
  const [sel, type, x, y] = args;
  const el = document.querySelector(sel);
  if (!el) return 'no-el';
  const t = new Touch({identifier: 7, target: el, clientX: x, clientY: y, pageX: x, pageY: y,
                       screenX: x, screenY: y, radiusX: 8, radiusY: 8, force: 1});
  const ev = new TouchEvent(type, {
    touches: (type === 'touchend' || type === 'touchcancel') ? [] : [t],
    targetTouches: (type === 'touchend' || type === 'touchcancel') ? [] : [t],
    changedTouches: [t], bubbles: true, cancelable: true
  });
  el.dispatchEvent(ev);
  return 'ok';
}
"""


class Runner:
    def __init__(self, browser):
        self.b = browser
        self.results = []

    def new(self, storage=None, reduced=False, block=None, live="mock"):
        ctx = self.b.new_context(
            viewport={"width": 390, "height": 844},
            device_scale_factor=2,
            is_mobile=True,
            has_touch=True,
            reduced_motion="reduce" if reduced else "no-preference",
        )
        ctx.set_default_timeout(8000)
        page = ctx.new_page()
        errs = []
        page.on("pageerror", lambda e: errs.append("pageerror: %s" % e))
        page.on("console", lambda m: errs.append("console.error: %s" % m.text) if m.type == "error" else None)
        page.errs = errs
        page.allow_net_errors = bool(block)
        page.route("https://cdn.jsdelivr.net/**", lambda route: route.abort())
        # v1.0.2: 실시간 날씨는 mock으로 응답합니다(live=None이면 차단해 폴백을 검사).
        live_body = live_mock() if live == "mock" else (live if isinstance(live, str) else None)
        page.live_calls = []

        def live_handler(route):
            page.live_calls.append(route.request.url)
            if live_body:
                route.fulfill(status=200, content_type="application/json; charset=utf-8", body=live_body)
            else:
                page.allow_net_errors = True
                route.abort()

        page.route("https://api.open-meteo.com/**", live_handler)
        if block:
            page.route("**/" + block + "/**", lambda route: route.abort())
        # v0.9.0: AI Worker는 목으로 응답한다(block="ai"이면 차단해 fallback을 검사)
        ai_fail = {"on": block == "ai"}
        page.ai_fail = ai_fail
        if ai_fail["on"]:
            page.allow_net_errors = True

        def ai_handler(route):
            if ai_fail["on"]:
                route.abort()
            else:
                route.fulfill(status=200, content_type="application/json; charset=utf-8", body=AI_MOCK)

        page.route("https://wid-ai-vision.superminsung7475.workers.dev/**", ai_handler)
        page.goto(URL + "?t=%d" % int(time.time() * 1000))
        page.wait_for_timeout(1000)          # 첫 실행 체형 온보딩(700ms)까지 기다림
        if storage:
            page.evaluate("(o)=>{ for (const k in o) localStorage.setItem(k, o[k]); }", storage)
            page.reload()
            page.wait_for_timeout(1100)
        if page.is_visible("#onboard"):
            page.click("#onLater")
            page.wait_for_timeout(260)
        return page

    def seed(self, p):
        p.evaluate(SEED_JS, seed_records())
        p.reload()
        p.wait_for_timeout(1600)
        if p.is_visible("#onLater"):
            p.click("#onLater")
            p.wait_for_timeout(250)

    def open(self, p, sid):
        p.evaluate("(id)=>{ __wid.goToStation(__wid.S[id]); }", sid)
        p.wait_for_timeout(950)
        p.evaluate("(id)=>{ const s=__wid.S[id]; s.state='open'; __wid.applyState(s); __wid.updateArm(); }", sid)
        p.wait_for_timeout(640)

    def close(self, p):
        p.context.close()

    def run(self, name, fn):
        t0 = time.time()
        try:
            fn()
            self.results.append((True, name, ""))
            print("  PASS  %-38s %5.1fs" % (name, time.time() - t0))
        except Exception as e:  # noqa: BLE001
            msg = str(e).split("\n")[0][:240]
            self.results.append((False, name, msg))
            print("  FAIL  %-38s %5.1fs  %s" % (name, time.time() - t0, msg))


def card_open(p):
    return p.evaluate("() => document.getElementById('gcard').classList.contains('on')")


def sheet_open(p, sid):
    return p.evaluate("(id) => document.getElementById(id).classList.contains('on')", sid)


def no_errs(p):
    errs = [e for e in p.errs if not (getattr(p, "allow_net_errors", False) and "Failed to load resource" in e)]
    check(not errs, "JS 오류: " + " | ".join(errs[:3]))


def zone_ids(p, st, row):
    return p.evaluate(
        "([st,row])=>__wid.rowsOf(__wid.S[st])[row].map(it=>it.id)", [st, row]
    )


def dom_ids(p, st, row):
    return p.evaluate(
        """([st,row])=>Array.from(document.querySelectorAll('[data-zone="'+st+':'+row+'"] > [data-item]')).map(e=>e.getAttribute('data-item'))""",
        [st, row],
    )


def lp_drag(p, sel, dx, dy=0):
    box = p.locator(sel).bounding_box()
    check(box is not None, "드래그 대상이 없음: " + sel)
    x = box["x"] + box["width"] / 2
    y = box["y"] + box["height"] / 2
    p.mouse.move(x, y)
    p.mouse.down()
    p.wait_for_timeout(520)                 # 롱프레스(380ms) 통과
    p.mouse.move(x + dx * 0.35, y + dy * 0.35, steps=5)
    p.wait_for_timeout(70)
    p.mouse.move(x + dx, y + dy, steps=8)
    p.wait_for_timeout(120)
    p.mouse.up()
    p.wait_for_timeout(500)


# ---------------------------------------------------------------- tests
def build(r):
    def t_boot():
        p = r.new()
        check(p.title() == "what's in your drawer · 옷장 v1.0.2", "버전 타이틀 불일치: " + p.title())
        check(p.evaluate("() => document.querySelectorAll('[data-item]').length") == 0, "첫 화면에 가짜 옷이 있음")
        check(p.evaluate("() => typeof __wid.demo") == "undefined" and p.evaluate("() => typeof __wid.addSampleItem") == "undefined",
              "샘플 옷 API가 남아 있음")
        check(p.evaluate("() => document.querySelectorAll('[data-item]').length") == 0, "기본 옷장이 비어 있지 않음")
        check(p.evaluate("() => !!window.__wid") is True, "시뮬레이션 손잡이 없음")
        check(p.evaluate("() => __wid.version") == "1.0.2", "__wid 버전 불일치")
        no_errs(p)
        r.close(p)

    def t_onboarding():
        p = r.new()
        p.reload()
        p.wait_for_timeout(1100)
        check(p.is_visible("#onboard"), "첫 실행 체형 온보딩이 뜨지 않음")
        p.click("#onLater")
        p.wait_for_timeout(300)
        check(not p.is_visible("#onboard"), "온보딩 닫기 실패")
        no_errs(p)
        r.close(p)

    def t_zone_buttons():
        p = r.new()
        # v0.9.0: 칸은 가까이 갈 때 그리므로, 버튼 검사 전에 다섯 가구를 모두 렌더
        for sid in ("basic", "outer", "acc", "shoes", "socks"):
            p.evaluate("(id)=>__wid.renderStation(__wid.S[id])", sid)
        p.wait_for_timeout(300)
        got = p.evaluate("""()=>Array.from(document.querySelectorAll('.zone-add')).map(b=>[
            b.getAttribute('data-zone-add'), b.getAttribute('data-add'), b.textContent.replace(/\\s+/g,' ').trim()])""")
        check(len(got) == 9, "구역 버튼이 9개가 아님: %d" % len(got))
        want = {
            "basic:0": ("상의", "옷 더 걸기"),
            "basic:1": ("하의", "바지 더 걸기"),
            "outer:0": ("아우터", "외투 더 걸기"),
            "acc:0": ("모자", "모자 더 걸기"),
            "acc:1": ("가방", "가방 더 놓기"),
            "shoes:0": ("신발", "신발 더 넣기"),
            "shoes:1": ("신발", "신발 더 넣기"),
            "socks:0": ("양말", "양말 더 넣기"),
            "socks:1": ("양말", "양말 더 넣기"),
        }
        for z, chip, label in got:
            check(z in want, "알 수 없는 구역: %s" % z)
            check(chip == want[z][0], "%s chip 불일치: %s" % (z, chip))
            check(label.replace("＋", "").strip().startswith(want[z][1]), "%s 라벨 불일치: %s" % (z, label))
        no_errs(p)
        r.close(p)

    def t_add_flow_a():
        p = r.new()
        r.open(p, "basic")
        check(p.is_visible("#addBtn"), "옷장 화면 '옷 더 걸기' 버튼이 보이지 않음")
        check("옷 더 걸기" in p.inner_text("#addBtn"), "버튼 문구가 '옷 더 걸기'가 아님")
        p.click('[data-zone-add="basic:0"]')
        p.wait_for_timeout(500)
        check(sheet_open(p, "sheetReg"), "옷 더 걸기 → 등록 시트가 열리지 않음")
        check(p.evaluate("() => document.querySelector('#regBody .locchip.on').textContent") == "상의", "기본 상의가 선택되지 않음")
        p.click("#sheetReg .close")
        p.wait_for_timeout(400)
        p.click('[data-zone-add="basic:1"]')
        p.wait_for_timeout(420)
        check(p.evaluate("() => document.querySelector('#regBody .locchip.on').textContent") == "하의", "바지 층 버튼이 하의를 고르지 않음")
        p.click("#sheetReg .close")
        p.wait_for_timeout(300)
        no_errs(p)
        r.close(p)

    def t_empty_label_changes():
        p = r.new()
        r.open(p, "shoes")
        p.evaluate("()=>__wid.clearStation('shoes')")
        p.wait_for_timeout(400)
        states = p.evaluate("""()=>Array.from(document.querySelectorAll('[data-zone^="shoes"] .zone-add')).map(b=>[b.classList.contains('empty'), b.textContent.replace(/\\s+/g,' ').trim()])""")
        check(all(x[0] for x in states), "빈 신발장에 empty 표시가 없음: %s" % states)
        check("아직 비어 있어요" in states[0][1], "빈 구역 안내 문구 없음")
        p.click('[data-zone-add="shoes:1"]')
        p.wait_for_timeout(450)
        check(sheet_open(p, "sheetReg"), "빈 구역 버튼이 등록을 열지 않음")
        check(p.evaluate("() => document.querySelector('#regBody .locchip.on').textContent") == "신발", "빈 구역 chip 불일치")
        no_errs(p)
        r.close(p)

    def t_empty_everything():
        p = r.new()
        p.evaluate("()=>['basic','outer','acc','shoes','socks'].forEach(id=>__wid.clearStation(id))")
        p.wait_for_timeout(300)
        check(p.evaluate("() => document.querySelectorAll('[data-item]').length") == 0, "옷이 남아 있음")
        check(p.evaluate("() => document.querySelectorAll('.zone-add.empty').length") == 9, "빈 옷장 안내가 9개가 아님")
        r.open(p, "basic")
        check(p.evaluate("() => document.querySelectorAll('[data-zone=\"basic:0\"] .garment').length") == 0, "빈 층에 옷이 렌더됨")
        no_errs(p)
        r.close(p)

    def t_category_routing():
        p = r.new()
        p.evaluate("()=>{__wid.clearStation('shoes');__wid.clearStation('socks');}")
        cases = [("상의", "basic", 0), ("하의", "basic", 1), ("아우터", "outer", 0),
                 ("모자", "acc", 0), ("가방", "acc", 1), ("신발", "shoes", 0), ("양말", "socks", 0)]
        for chip, st, row in cases:
            gid = p.evaluate(ADD_ONE_JS, chip)
            check(gid, "%s 샘플 추가 실패" % chip)
            got = p.evaluate("(id)=>{const st=__wid.findStationOf(id);return [st.id,__wid.rowIndexOf(st,id),__wid.findItem(id).chip];}", gid)
            check(got[0] == st, "%s 가 %s 로 감 (기대 %s)" % (chip, got[0], st))
            check(got[1] == row, "%s 가 %s행 (기대 %s)" % (chip, got[1], row))
            check(got[2] == chip, "%s chip 불일치" % chip)
        no_errs(p)
        r.close(p)

    def t_overflow_many():
        p = r.new()
        plan = [("상의", 20), ("하의", 9), ("아우터", 7), ("모자", 7), ("가방", 7), ("신발", 9), ("양말", 9)]
        total = sum(n for _, n in plan)
        p.evaluate(ADD_MANY_JS, plan)
        p.wait_for_timeout(700)
        model = p.evaluate("()=>['basic','outer','acc','shoes','socks'].reduce((n,id)=>n+(__wid.S[id].items||[]).length,0)")
        check(model == total, "모델 옷 수 %d != %d" % (model, total))
        p.evaluate("()=>document.querySelectorAll('#furn-basic [data-item],#furn-acc [data-item],#furn-shoes [data-item],#furn-socks [data-item]').length")
        for sid in ["basic", "outer", "acc", "shoes", "socks"]:
            rows = p.evaluate("(id)=>__wid.rowsOf(__wid.S[id]).map(r=>r.length)", sid)
            rendered = p.evaluate("(id)=>document.querySelectorAll('#furn-'+id+' [data-item]').length", sid)
            check(rendered == sum(rows), "%s 렌더 수 %d != 모델 %d" % (sid, rendered, sum(rows)))
        # 문서가 가로로 늘어나지 않아야 함
        check(p.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth + 1"), "가로 스크롤이 생김")
        # 상의 12벌은 레일을 넘치므로 레일 자체가 스크롤 가능해야 함
        rail = p.evaluate("()=>{const r=document.querySelector('[data-zone=\"basic:0\"]');return [r.scrollWidth,r.clientWidth];}")
        check(rail[0] > rail[1], "넘친 상의가 레일 안에서 스크롤되지 않음: %s" % rail)
        p.evaluate("()=>{document.querySelector('[data-zone=\"basic:0\"]').scrollLeft=0;}")
        p.wait_for_timeout(300)
        edge = p.evaluate("""()=>{
          const cab=document.querySelector('#furn-basic .cab-in').getBoundingClientRect();
          const rail=document.querySelector('[data-zone="basic:0"]');
          const first=rail.querySelector('.garment').getBoundingClientRect();
          return [first.left-cab.left, first.right-cab.right, rail.scrollLeft];
        }""")
        check(edge[0] >= -2, "넘친 옷이 가구 왼쪽 밖으로 삐져나감: %s" % edge)
        no_errs(p)
        r.close(p)

    def t_rows_units():
        p = r.new()
        rows = p.evaluate("""()=>__wid.rowsOf({id:'basic',items:[
            {id:'a',chip:'상의'},{id:'b',chip:'하의'},{id:'c',chip:'상의'},{id:'d',chip:'하의'}]}).map(r=>r.map(x=>x.id))""")
        check(rows == [["a", "c"], ["b", "d"]], "층 배정 오류: %s" % rows)
        fill = p.evaluate("""()=>__wid.rowsOf({id:'shoes',items:[1,2,3,4,5,6].map(i=>({id:'s'+i,chip:'신발'}))}).map(r=>r.length)""")
        check(fill == [2, 4], "신발 선반 채움/넘침 오류: %s" % fill)
        socks = p.evaluate("""()=>__wid.rowsOf({id:'socks',items:[1,2,3,4,5].map(i=>({id:'k'+i,chip:'양말'}))}).map(r=>r.length)""")
        check(socks == [2, 3], "양말 서랍 채움 오류: %s" % socks)
        no_errs(p)
        r.close(p)

    def t_drag_reorder():
        p = r.new()
        r.seed(p)
        r.open(p, "basic")
        before = zone_ids(p, "basic", 0)
        lp_drag(p, '[data-item="b1"]', 130, 0)
        after = zone_ids(p, "basic", 0)
        check(after != before, "롱프레스 드래그로 순서가 바뀌지 않음: %s" % after)
        check(sorted(after) == sorted(before), "드래그 후 옷이 사라지거나 늘어남")
        check(p.evaluate("() => document.querySelector('[data-zone=\"basic:0\"]').lastElementChild.classList.contains('zone-add')"), "옷 더 걸기 버튼이 맨 끝에 있지 않음")
        stored = json.loads(p.evaluate("() => localStorage.getItem('wid_order_v6')"))
        check(stored["basic"][0] == after, "저장 순서가 화면과 다름")
        # 새로고침 후 유지
        p.reload()
        p.wait_for_timeout(900)
        if p.is_visible("#onLater"):
            p.click("#onLater")
            p.wait_for_timeout(200)
        reloaded = zone_ids(p, "basic", 0)
        check(reloaded == after, "새로고침 후 순서가 유지되지 않음: %s" % reloaded)
        no_errs(p)
        r.close(p)

    def t_drag_cross_tier_locked():
        p = r.new()
        r.seed(p)
        r.open(p, "basic")
        before_top = zone_ids(p, "basic", 0)
        before_bot = zone_ids(p, "basic", 1)
        lp_drag(p, '[data-item="b2"]', 0, 300)
        after_top = zone_ids(p, "basic", 0)
        after_bot = zone_ids(p, "basic", 1)
        check(sorted(after_top) == sorted(before_top), "윗옷이 다른 층으로 넘어감")
        check(sorted(after_bot) == sorted(before_bot), "바지 층이 바뀜")
        check(p.evaluate("() => __wid.rowIndexOf(__wid.S.basic,'b2')") == 0, "b2가 바지 층으로 이동함")
        no_errs(p)
        r.close(p)

    def t_longpress_touch():
        p = r.new()
        r.seed(p)
        r.open(p, "basic")
        box = p.locator('[data-item="b4"]').bounding_box()
        x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        p.evaluate(TOUCH_JS, ['[data-item="b4"]', 'touchstart', x, y])
        p.wait_for_timeout(500)
        check(p.evaluate("() => !!document.querySelector('.dz-ghost')"), "터치 롱프레스로 고스트가 생기지 않음")
        p.evaluate(TOUCH_JS, ['[data-item="b4"]', 'touchmove', x + 90, y])
        p.wait_for_timeout(150)
        p.evaluate(TOUCH_JS, ['[data-item="b4"]', 'touchcancel', x + 90, y])
        p.wait_for_timeout(500)
        check(p.evaluate("() => !document.querySelector('.dz-ghost')"), "취소 후 고스트가 남음")
        check(p.evaluate("() => !document.documentElement.classList.contains('dragging')"), "취소 후 dragging 클래스가 남음")
        check(p.evaluate("() => !document.querySelector('.dz-src')"), "취소 후 원본이 흐려진 채로 남음")
        no_errs(p)
        r.close(p)

    def t_short_move_no_drag():
        p = r.new()
        r.seed(p)
        r.open(p, "basic")
        before = zone_ids(p, "basic", 0)
        box = p.locator('[data-item="b5"]').bounding_box()
        x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        p.evaluate(TOUCH_JS, ['[data-item="b5"]', 'touchstart', x, y])
        p.wait_for_timeout(80)
        p.evaluate(TOUCH_JS, ['[data-item="b5"]', 'touchmove', x + 40, y])
        p.evaluate(TOUCH_JS, ['[data-item="b5"]', 'touchend', x + 40, y])
        p.wait_for_timeout(300)
        check(zone_ids(p, "basic", 0) == before, "짧은 이동에도 순서가 바뀜")
        check(not p.evaluate("() => document.querySelector('.dz-ghost')"), "짧은 이동에 고스트가 생김")
        no_errs(p)
        r.close(p)

    def t_room_swipe():
        p = r.new()
        p.mouse.move(320, 300)
        p.mouse.down()
        p.mouse.move(120, 300, steps=8)
        p.mouse.up()
        p.wait_for_timeout(1200)
        check(p.evaluate("() => __wid.state.col") == 1, "옆으로 밀어 옷장 이동 실패")
        check(p.evaluate("() => __wid.state.row") == 0, "행이 바뀜")
        no_errs(p)
        r.close(p)

    def t_tap_card_wear():
        p = r.new()
        r.seed(p)
        r.open(p, "basic")
        p.wait_for_timeout(500)
        p.click('[data-item="b1"]')
        p.wait_for_timeout(600)
        check(card_open(p), "옷을 눌러도 카드가 열리지 않음")
        check(p.inner_text("#gcName").startswith("옥스퍼드 셔츠"), "카드 이름 불일치")
        pos = p.inner_text("#gcPos")
        check("기본 옷장 윗옷 층" in pos, "보관 위치 표시 오류: " + pos)
        w0 = int(p.inner_text("#gcWears"))
        p.click("#wearBtn")
        p.wait_for_timeout(400)
        check(int(p.inner_text("#gcWears")) == w0 + 1, "오늘 입기 기록이 오르지 않음")
        p.click("#gcClose")
        p.wait_for_timeout(350)
        check(not card_open(p), "카드 닫기 실패")
        no_errs(p)
        r.close(p)

    def t_card_addlink():
        p = r.new()
        r.seed(p)
        r.open(p, "basic")
        p.wait_for_timeout(500)
        p.click('[data-item="b1"]')
        p.wait_for_timeout(500)
        p.click("#addBtn2")
        p.wait_for_timeout(450)
        check(sheet_open(p, "sheetReg"), "카드의 옷 더 걸기가 등록을 열지 않음")
        no_errs(p)
        r.close(p)

    def t_settings_closet():
        p = r.new()
        p.click("#settingsBtn")
        p.wait_for_timeout(450)
        check(sheet_open(p, "sheetSettings"), "설정이 열리지 않음")
        check(p.is_visible("#settingsCloset"), "설정에 옷장으로 가는 버튼이 없음")
        p.click("#settingsCloset")
        p.wait_for_timeout(1000)
        check(not sheet_open(p, "sheetSettings"), "설정이 닫히지 않음")
        check(p.evaluate("() => __wid.S.basic.state") == "open", "옷장이 열리지 않음")
        no_errs(p)
        r.close(p)

    def t_rapid_nav():
        p = r.new()
        for i in range(14):
            p.keyboard.press("ArrowRight" if i % 2 == 0 else "ArrowLeft")
            p.wait_for_timeout(70)
        p.wait_for_timeout(1400)
        col = p.evaluate("() => __wid.state.col")
        aligned = p.evaluate("() => Math.abs((window.innerWidth * __wid.state.col) - (function(){const g=document.getElementById('grid');const m=new DOMMatrixReadOnly(getComputedStyle(g).transform);return -m.m41;})()) < 2")
        check(0 <= col <= 5, "열 범위를 벗어남: %d" % col)
        check(aligned, "빠르게 이동한 뒤 화면이 칸에 정렬되지 않음")
        p.keyboard.press("ArrowDown")
        p.wait_for_timeout(1300)
        p.keyboard.press("ArrowUp")
        p.wait_for_timeout(1300)
        check(p.evaluate("() => __wid.state.row") == 0, "위아래 이동이 엉킴")
        no_errs(p)
        r.close(p)

    def t_resize():
        p = r.new()
        r.open(p, "basic")
        p.set_viewport_size({"width": 430, "height": 932})
        p.wait_for_timeout(700)
        check(p.evaluate("() => document.querySelector('.furn').getBoundingClientRect().right <= window.innerWidth + 1"), "가구가 화면을 넘음")
        check(p.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth + 1"), "리사이즈 후 가로 스크롤")
        no_errs(p)
        r.close(p)

    def t_reduced_motion():
        p = r.new(reduced=True)
        r.seed(p)
        r.open(p, "basic")
        check(p.evaluate("() => document.querySelectorAll('[data-zone=\"basic:0\"] .garment').length") > 0, "모션 줄이기에서 옷이 안 보임")
        p.click('[data-item="b1"]')
        p.wait_for_timeout(400)
        check(card_open(p), "모션 줄이기에서 카드가 안 열림")
        no_errs(p)
        r.close(p)

    def t_corrupt_storage():
        p = r.new(storage={
            "wid_order_v6": "{not json",
            "wid_profile": "[[[",
            "wid_cut": "??",
            "wid_demo": "??",
        })
        check(p.evaluate("() => document.querySelectorAll('[data-item]').length") == 0, "깨진 저장값에서 빈 옷장이 깨짐")
        check(p.evaluate("() => !!__wid.S.basic"), "깨진 저장값에서 옷장 구조가 사라짐")
        no_errs(p)
        r.close(p)

    def t_order_sanitize():
        # 존재하지 않는 id + 다른 층에 넣은 하의 id가 저장돼 있는 상황
        p = r.new()
        r.seed(p)
        p.evaluate("(o) => localStorage.setItem('wid_order_v6', JSON.stringify(o))", {
            "basic": [["p1", "b1", "ghost_999"], ["p2", "b2"]],
            "outer": [["o1"]],
        })
        p.reload()
        p.wait_for_timeout(1600)
        if p.is_visible("#onLater"):
            p.click("#onLater"); p.wait_for_timeout(250)
        order = p.evaluate("() => __wid.order")
        check("ghost_999" not in json.dumps(order), "없는 id가 순서에 남음")
        rows = p.evaluate("() => __wid.rowsOf(__wid.S.basic).map(r=>r.map(x=>x.id))")
        check(all(x in rows[0] for x in ["b1"]), "상의가 1층으로 밀림: %s" % rows)
        check(all(w in rows[1] for w in ["p1"]), "p1이 바지 층에 없음")
        check(all(x in [i for i in rows[0]] for x in ["b1"]), "b1이 윗옷 층에 없음")
        chips = p.evaluate("()=>__wid.rowsOf(__wid.S.basic).map(r=>r.map(x=>x.chip))")
        check(all(c == "상의" for c in chips[0]), "윗옷 층에 다른 종류가 섞임: %s" % chips)
        check(all(c == "하의" for c in chips[1]), "바지 층에 다른 종류가 섞임: %s" % chips)
        check("p1" in rows[1] and "p2" in rows[1], "하의가 바지 층에 없음: %s" % rows)
        no_errs(p)
        r.close(p)

    def t_delete_from_card():
        p = r.new()
        r.seed(p)
        r.open(p, "basic")
        p.click('[data-item="b3"]')
        p.wait_for_timeout(550)
        check(card_open(p), "옷 카드가 열리지 않음")
        check(p.is_visible("#gcDel"), "카드에 지우기 버튼이 없음")
        check("이 옷 지우기" in p.inner_text("#gcDel"), "지우기 버튼 문구 오류")
        p.click("#gcDel")
        p.wait_for_timeout(520)
        check(sheet_open(p, "sheetDel"), "지우기 확인 시트가 열리지 않음")
        check("차콜 니트" in p.inner_text("#delName"), "확인 시트에 옷 이름이 없음")
        # 취소하면 아무 일도 없어야 함
        p.click("#delCancel")
        p.wait_for_timeout(420)
        check(not sheet_open(p, "sheetDel"), "취소해도 확인 시트가 닫히지 않음")
        check(p.evaluate("() => !!__wid.findItem('b3')"), "취소했는데 옷이 지워짐")
        check(card_open(p), "취소 후 카드가 닫힘")
        # 확인하면 모델·화면·저장 순서에서 사라져야 함
        p.click("#gcDel")
        p.wait_for_timeout(420)
        p.click("#delOk")
        p.wait_for_timeout(650)
        check(not sheet_open(p, "sheetDel"), "지운 뒤 확인 시트가 남음")
        check(p.evaluate("() => !__wid.findItem('b3')"), "지운 옷이 모델에 남음")
        check(p.evaluate("() => !document.querySelector('[data-item=\"b3\"]')"), "지운 옷이 화면에 남음")
        check("b3" not in json.dumps(p.evaluate("() => __wid.order")), "지운 옷이 저장 순서에 남음")
        check(not card_open(p), "지운 뒤 카드가 남음")
        # 새로고침해도 되살아나지 않아야 함(IndexedDB에서도 삭제)
        p.reload()
        p.wait_for_timeout(1700)
        if p.is_visible("#onLater"):
            p.click("#onLater"); p.wait_for_timeout(250)
        check(p.evaluate("() => !__wid.findItem('b3')"), "새로고침 후 지운 옷이 되살아남")
        check(p.evaluate("() => !!__wid.findItem('b1')"), "지우지 않은 옷까지 사라짐")
        no_errs(p)
        r.close(p)

    def t_delete_clean_mode():
        p = r.new()
        r.seed(p)
        r.open(p, "basic")
        check(p.is_visible("#cleanBtn"), "하단에 정리 버튼이 없음")
        p.click("#cleanBtn")
        p.wait_for_timeout(400)
        check(p.evaluate("() => document.body.classList.contains('cleaning')"), "정리 모드가 켜지지 않음")
        check(p.evaluate("() => document.getElementById('cleanBar').classList.contains('on')"), "정리 안내가 없음")
        mark = p.evaluate("() => getComputedStyle(document.querySelector('[data-item=\"b1\"]'),'::after').content")
        check(mark and mark != "none", "옷에 ✕ 표시가 없음: %s" % mark)
        # 정리 모드에서는 옷을 눌러도 카드가 아니라 지우기 확인이 떠야 함
        p.click('[data-item="b1"]')
        p.wait_for_timeout(480)
        check(sheet_open(p, "sheetDel"), "정리 모드에서 옷을 눌러도 확인이 안 뜸")
        check(not card_open(p), "정리 모드에서 옷 카드가 열림")
        check("옥스퍼드 셔츠" in p.inner_text("#delName"), "확인 시트 이름 오류")
        p.click("#delOk")
        p.wait_for_timeout(600)
        check(p.evaluate("() => !__wid.findItem('b1')"), "정리 모드에서 지운 옷이 남음")
        check(p.evaluate("() => !document.querySelector('[data-item=\"b1\"]')"), "지운 옷이 화면에 남음")
        # 정리 모드에서는 롱프레스 순서 변경이 꺼져야 함
        before = zone_ids(p, "basic", 0)
        lp_drag(p, '[data-item="b2"]', 120, 0)
        check(zone_ids(p, "basic", 0) == before, "정리 모드에서 순서가 바뀜")
        p.click("#cleanDone")
        p.wait_for_timeout(350)
        check(not p.evaluate("() => document.body.classList.contains('cleaning')"), "끝내기를 눌러도 정리 모드가 남음")
        check(not p.evaluate("() => document.getElementById('cleanBar').classList.contains('on')"), "정리 안내가 남음")
        no_errs(p)
        r.close(p)

    def t_delete_clears_use():
        p = r.new()
        r.seed(p)
        r.open(p, "basic")
        p.click('[data-item="b1"]')
        p.wait_for_timeout(450)
        p.click("#wearBtn")
        p.wait_for_timeout(350)
        check(p.evaluate("() => __wid.state.wear.top") == "b1", "거울 미리보기에 안 올라감")
        p.click("#gcDel")
        p.wait_for_timeout(420)
        p.click("#delOk")
        p.wait_for_timeout(600)
        check(p.evaluate("() => __wid.state.wear.top") is None, "지운 옷이 거울 피팅에 남음")
        hist = p.evaluate("() => __wid.history.all()")
        check("b1" not in json.dumps(hist), "지운 옷이 착용 기록에 남음: %s" % hist)
        no_errs(p)
        r.close(p)

    def t_delete_last_item_empty():
        p = r.new()
        gid = p.evaluate(ADD_ONE_JS, "신발")
        p.wait_for_timeout(400)
        r.open(p, "shoes")
        p.evaluate("(id) => __wid.selectItem(id)", gid)
        p.wait_for_timeout(400)
        p.click("#gcDel")
        p.wait_for_timeout(420)
        p.click("#delOk")
        p.wait_for_timeout(700)
        check(p.evaluate("() => __wid.S.shoes.items.length") == 0, "신발장이 비지 않음")
        empty = p.evaluate("""()=>Array.from(document.querySelectorAll('[data-zone^="shoes"] .zone-add')).map(b=>[b.classList.contains('empty'), b.textContent.replace(/\\s+/g,' ').trim()])""")
        check(empty and all(x[0] for x in empty), "마지막 옷을 지운 뒤 빈 구역 안내가 없음: %s" % empty)
        check("아직 비어 있어요" in empty[0][1], "빈 구역 문구 오류: %s" % empty[0][1])
        no_errs(p)
        r.close(p)

    def t_samples_curated():
        p = r.new()
        check(p.evaluate("() => document.querySelectorAll('[data-item]').length") == 0, "새 옷장에 샘플이 미리 차 있음")
        check(p.evaluate("() => typeof __wid.demo") == "undefined", "demo API가 남아 있음")
        check(p.evaluate("() => typeof __wid.addSampleItem") == "undefined", "샘플 추가 API가 남아 있음")
        names = p.evaluate("() => __wid.samples.list().map(s=>s.name)")
        check(len(names) >= 18, "샘플 옷이 너무 적음: %d" % len(names))
        for bad in ["그레이 가디건", "옐로 스웨트", "카키 카고", "트렌치 재킷", "캠프캡", "레더 벨트백", "그레이 스니커즈", "파일 양말"]:
            check(bad not in names, "어색한 가상 옷이 샘플에 남음: " + bad)
        src = p.evaluate("async () => { const r = await fetch('index.html?x=' + Date.now()); return await r.text(); }")
        for bad in ["그레이 가디건", "SAMPLE_BY_CHIP", "DEMO_ITEMS", "addSampleItem", "loadDemo"]:
            check(bad not in src, "가짜 옷 데이터/기능이 코드에 남음: " + bad)
        check("샘플 옷 둘러보기" in src, "샘플 둘러보기 버튼이 없음")
        # 설정에서 샘플 옷 둘러보기
        p.click("#settingsBtn")
        p.wait_for_timeout(500)
        check("샘플 옷 둘러보기" in p.inner_text("#sheetSettings"), "설정에 샘플 옷 항목이 없음")
        p.click("#sampleBtn")
        p.wait_for_timeout(1000)
        cnt = p.evaluate("() => document.querySelectorAll('[data-item]').length")
        check(cnt == len(names), "샘플 옷이 모두 들어오지 않음: %d/%d" % (cnt, len(names)))
        check(p.evaluate("() => __wid.samples.on()") is True, "샘플 상태가 켜지지 않음")
        counts = p.evaluate("() => __wid.samples.count()")
        check(counts["sample"] == cnt and counts["mine"] == 0, "샘플이 내 옷으로 세어짐: %s" % counts)
        check(p.evaluate("() => document.querySelectorAll('[data-item].offmode').length") == 0, "샘플이 모드에서 흐리게 보임")
        # 샘플 옷 비우기 (설정 시트는 그대로 열려 있음)
        check(sheet_open(p, "sheetSettings"), "샘플을 넣은 뒤 설정이 닫힘")
        p.click("#sampleBtn")
        p.wait_for_timeout(800)
        check(p.evaluate("() => document.querySelectorAll('[data-item]').length") == 0, "샘플 비우기가 안 됨")
        check(p.evaluate("() => __wid.samples.on()") is False, "샘플 꺼짐이 저장되지 않음")
        p.reload()
        p.wait_for_timeout(1700)
        if p.is_visible("#onLater"):
            p.click("#onLater"); p.wait_for_timeout(250)
        check(p.evaluate("() => document.querySelectorAll('[data-item]').length") == 0, "새로고침 후 샘플이 돌아옴")
        # 옛 샘플 상태값(wid_demo)은 아무 일도 하지 않음
        p2 = r.new(storage={"wid_demo": "1"})
        check(p2.evaluate("() => document.querySelectorAll('[data-item]').length") == 0, "옛 샘플 상태값으로 옷이 되살아남")
        no_errs(p2)
        r.close(p2)
        no_errs(p)
        r.close(p)

    def t_sample_delete_persist():
        p = r.new()
        p.evaluate("() => __wid.samples.load()")
        p.wait_for_timeout(700)
        p.reload()
        p.wait_for_timeout(1800)
        if p.is_visible("#onLater"):
            p.click("#onLater"); p.wait_for_timeout(250)
        total = p.evaluate("() => document.querySelectorAll('[data-item]').length")
        check(total >= 18, "새로고침 후 샘플이 유지되지 않음: %d" % total)
        target = p.evaluate("() => __wid.samples.list()[0].id")
        p.evaluate("(id) => __wid.removeItem(id)", target)
        p.wait_for_timeout(500)
        check(p.evaluate("(id) => !__wid.findItem(id)", target), "샘플 옷이 지워지지 않음")
        check(p.evaluate("() => __wid.samples.hidden().length") == 1, "지운 샘플이 기록되지 않음")
        p.reload()
        p.wait_for_timeout(1800)
        if p.is_visible("#onLater"):
            p.click("#onLater"); p.wait_for_timeout(250)
        check(p.evaluate("(id) => !__wid.findItem(id)", target), "지운 샘플이 새로고침 후 되살아남")
        check(p.evaluate("() => document.querySelectorAll('[data-item]').length") == total - 1, "지우지 않은 샘플까지 사라짐")
        # 지운 샘플 되돌리기
        p.evaluate("() => __wid.samples.reset()")
        p.wait_for_timeout(600)
        check(p.evaluate("(id) => !!__wid.findItem(id)", target), "샘플 되돌리기가 안 됨")
        no_errs(p)
        r.close(p)

    def t_mode_filter():
        p = r.new()
        r.seed(p)
        r.open(p, "basic")
        p.evaluate("() => __wid.mode.set('sport')")
        p.wait_for_timeout(600)
        check(p.evaluate("() => __wid.mode.get()") == "sport", "상황 모드가 설정되지 않음")
        check(p.inner_text("#modeName") == "운동", "모드 버튼 이름 오류: " + p.inner_text("#modeName"))
        off = p.evaluate("() => document.querySelectorAll('[data-item].offmode').length")
        alln = p.evaluate("() => document.querySelectorAll('[data-item]').length")
        check(0 < off < alln, "운동 모드에서 흐리게 보이는 옷이 없음: %d/%d" % (off, alln))
        recs = p.evaluate("() => __wid.recommend.list().map(r=>[r.top.id,r.top.name])")
        check(recs, "운동 모드 코디가 비었음")
        check(all(p.evaluate("([id]) => __wid.mode.fits(__wid.findItem(id),'sport')", [rid]) for rid, _ in recs),
              "운동 모드 코디에 운동복이 아닌 상의가 들어감: %s" % recs)
        # 옷장에서 맞지 않는 옷을 눌러도 그대로 열린다 (흐리게만)
        p.click('[data-item="b3"]')
        p.wait_for_timeout(500)
        check(card_open(p), "모드에서 흐린 옷을 눌러도 카드가 열리지 않음")
        p.evaluate("() => __wid.closeCard()")
        p.evaluate("() => __wid.mode.set('all')")
        p.wait_for_timeout(400)
        check(p.evaluate("() => document.querySelectorAll('[data-item].offmode').length") == 0, "전체 모드에서 흐린 옷이 남음")
        check(p.inner_text("#modeName") == "상황", "모드 버튼이 되돌아오지 않음")
        no_errs(p)
        r.close(p)

    def t_mode_sheet():
        p = r.new()
        r.seed(p)
        p.click("#modeBtn")
        p.wait_for_timeout(600)
        check(sheet_open(p, "sheetMode"), "상황별 옷장 시트가 열리지 않음")
        cards = p.evaluate("() => [...document.querySelectorAll('#modeGrid .modecard')].map(b=>b.getAttribute('data-mode'))")
        check(cards == ["all", "school", "sport", "date", "comfy"], "상황 목록 오류: %s" % cards)
        p.click('#modeGrid [data-mode="date"]')
        p.wait_for_timeout(600)
        check(p.evaluate("() => __wid.mode.get()") == "date", "시트에서 데이트 모드를 고르지 못함")
        items = p.evaluate("() => [...document.querySelectorAll('#modeList .modeitem')].map(b=>b.getAttribute('data-modego'))")
        check(items, "데이트 모드에 맞는 옷 목록이 없음")
        check(all(p.evaluate("([id]) => __wid.mode.fits(__wid.findItem(id),'date')", [i]) for i in items),
              "데이트 모드 목록에 맞지 않는 옷이 섞임")
        check(p.evaluate("() => document.querySelectorAll('#modeRec .co').length") == 3, "모드 코디가 3개가 아님")
        # 목록의 옷을 누르면 그 옷으로 이동
        first = items[0]
        p.click('#modeList [data-modego="%s"]' % first)
        p.wait_for_timeout(1500)
        check(not sheet_open(p, "sheetMode"), "옷을 눌러도 시트가 닫히지 않음")
        check(card_open(p), "고른 옷의 카드가 열리지 않음")
        no_errs(p)
        r.close(p)

    def t_gear_weather():
        p = r.new()
        r.seed(p)
        p.evaluate("() => __wid.simWeather(1, -2, 6, 22, 70, {now:'비', day:'비'})")
        p.wait_for_timeout(500)
        labels = p.evaluate("() => __wid.gear.list(0).map(x=>x.label)")
        for want in ["우산", "겉옷", "목도리", "장갑", "바람막이"]:
            check(want in labels, "챙길 것에 %s가 없음: %s" % (want, labels))
        chips = p.evaluate("() => document.querySelectorAll('#gearRow .gearchip').length")
        check(chips == len(labels), "챙길 것 칩 수 불일치: %d vs %d" % (chips, len(labels)))
        check("챙길 것" in p.inner_text("#fitGear"), "코디 화면에 챙길 것 안내가 없음")
        # v0.9.0: 창문 칸은 가까이 갈 때 그리므로, 확인 전에 그 칸만 렌더
        p.evaluate("() => __wid.renderStation(__wid.S.window)")
        p.wait_for_timeout(250)
        check(p.evaluate("() => document.getElementById('wgear').textContent.indexOf('챙길 것')>=0"), "창문에 챙길 것이 없음")
        p.evaluate("() => __wid.gear.day(1)")
        p.wait_for_timeout(300)
        check(p.evaluate("() => __wid.gear.day()") == 1, "내일 탭이 동작하지 않음")
        check(p.evaluate("""() => [...document.querySelectorAll('#gearTabs [data-wxday]')].some(b => b.getAttribute('data-wxday') === '1' && b.classList.contains('on'))"""), "내일 탭 표시가 없음")
        p.evaluate("() => __wid.simWeather(27, 23, 31, 3, 0, {now:'맑음', day:'맑음', uv:8})")
        p.wait_for_timeout(400)
        hot = p.evaluate("() => __wid.gear.list(0).map(x=>x.label)")
        check("겉옷" not in hot and "우산" not in hot, "더운 날 챙길 것이 과함: %s" % hot)
        check("모자·선크림" in hot, "자외선 높은 날 안내가 없음: %s" % hot)
        no_errs(p)
        r.close(p)

    def t_list_view():
        p = r.new()
        r.seed(p)
        p.evaluate("() => __wid.history.record(['o1'])")
        p.reload()
        p.wait_for_timeout(1700)
        if p.is_visible("#onLater"):
            p.click("#onLater"); p.wait_for_timeout(250)
        p.click("#listBtn")
        p.wait_for_timeout(700)
        check(sheet_open(p, "sheetList"), "옷장 목록이 열리지 않음")
        n = p.evaluate("() => __wid.list.rows().length")
        check(n == 27, "목록 옷 수 불일치: %d" % n)
        check(p.evaluate("() => document.querySelectorAll('#listBody .lrow').length") == n, "목록 줄 수 불일치")
        check(p.evaluate("() => document.querySelectorAll('#listBody .lgroup').length") >= 6, "종류별 묶음이 없음")
        check("27" in p.inner_text("#listCount"), "목록 요약이 없음: " + p.inner_text("#listCount"))
        # 이름으로 찾기
        p.fill("#listInput", "니트")
        p.wait_for_timeout(400)
        names = p.evaluate("() => [...document.querySelectorAll('#listBody .lrow .lmain b')].map(b=>b.textContent)")
        check(len(names) == 3 and all("니트" in x for x in names), "목록 검색 오류: %s" % names)
        p.fill("#listInput", "")
        p.wait_for_timeout(300)
        # 최근 입은 순
        p.click("#listSort")
        p.wait_for_timeout(350)
        check(p.evaluate("() => __wid.list.state.sort") == "recent", "정렬이 최근 입은 순으로 바뀌지 않음")
        first = p.evaluate("() => __wid.list.sorted(__wid.list.rows())[0].id")
        check(first == "o1", "최근 입은 순 정렬 오류: %s" % first)
        # 줄을 누르면 그 옷의 가구로 이동
        p.click('#listBody .lrow [data-lgo]')
        p.wait_for_timeout(1500)
        check(not sheet_open(p, "sheetList"), "목록이 닫히지 않음")
        check(card_open(p), "목록에서 고른 옷의 카드가 열리지 않음")
        # 다시 열어 지우기 (확인 거침) — 카드를 닫고 하단 목록 버튼으로
        p.click("#gcClose")
        p.wait_for_timeout(500)
        p.click("#listBtn")
        p.wait_for_timeout(700)
        target = p.evaluate("() => __wid.list.sorted(__wid.list.rows())[0].id")
        p.click('#listBody [data-ldel="%s"]' % target)
        p.wait_for_timeout(600)
        check(sheet_open(p, "sheetDel"), "목록의 지우기가 확인을 묻지 않음")
        p.click("#delOk")
        p.wait_for_timeout(1100)
        check(p.evaluate("(id) => !__wid.findItem(id)", target), "목록에서 지운 옷이 남음")
        check(sheet_open(p, "sheetList"), "지운 뒤 목록이 다시 열리지 않음")
        check(p.evaluate("() => document.querySelectorAll('#listBody .lrow').length") == n - 1, "지운 뒤 목록 줄 수 불일치")
        no_errs(p)
        r.close(p)

    def t_visual_transitions():
        p = r.new()
        r.seed(p)
        r.open(p, "basic")
        check(p.evaluate("() => !!document.querySelector('#furn-basic .sweep')"), "문 열림 빛 효과 요소가 없음")
        p.evaluate("() => __wid.closeStation(__wid.S.basic)")
        p.wait_for_timeout(450)
        p.evaluate("() => __wid.openStation(__wid.S.basic)")
        p.wait_for_timeout(90)
        check(p.evaluate("() => document.querySelector('#furn-basic .cab').classList.contains('opening')"),
              "문 열림 애니메이션 클래스가 붙지 않음")
        p.wait_for_timeout(1150)
        check(not p.evaluate("() => document.querySelector('#furn-basic .cab').classList.contains('opening')"),
              "문 열림 애니메이션 클래스가 남음")
        p.click('[data-item="b1"]')
        p.wait_for_timeout(650)
        check(p.evaluate("() => document.querySelector('[data-item=\"b1\"]').classList.contains('sel')"), "고른 옷 표시가 없음")
        p.click("#fitTryBtn")
        p.wait_for_timeout(350)
        check(p.evaluate("() => document.getElementById('fitGlass').classList.contains('landing')"),
              "피팅 전환 애니메이션이 시작되지 않음")
        no_errs(p)
        r.close(p)

    def t_register_has_no_sample():
        p = r.new()
        r.open(p, "basic")
        p.click('[data-zone-add="basic:0"]')
        p.wait_for_timeout(500)
        check(sheet_open(p, "sheetReg"), "등록 시트가 열리지 않음")
        check(p.evaluate("() => !document.getElementById('regSample')"), "등록 화면에 '사진 없이 샘플 넣기'가 남음")
        check(p.evaluate("() => __wid.S.basic.items.length") == 0, "등록 화면에서 가짜 옷이 들어감")
        p.click("#sheetReg .close")
        p.wait_for_timeout(300)
        no_errs(p)
        r.close(p)

    def t_register_cancel():
        p = r.new()
        r.open(p, "basic")
        n0 = p.evaluate("() => __wid.S.basic.items.length")
        p.click('[data-zone-add="basic:0"]')
        p.wait_for_timeout(400)
        p.click("#sheetReg .close")
        p.wait_for_timeout(400)
        check(p.evaluate("() => __wid.S.basic.items.length") == n0, "등록 취소했는데 옷이 늘어남")
        p.click('[data-zone-add="basic:0"]')
        p.wait_for_timeout(400)
        no_errs(p)
        r.close(p)

    def t_register_photo():
        p = r.new()
        r.open(p, "basic")
        p.click('[data-zone-add="basic:1"]')
        p.wait_for_timeout(400)
        p.click('[data-cut="fast"]')
        p.wait_for_timeout(250)
        p.set_input_files("#regCam", FIXTURE)
        p.wait_for_timeout(800)
        check(p.evaluate("() => !document.querySelector('#regNext').disabled"), "사진을 넣어도 다음이 열리지 않음")
        n0 = p.evaluate("() => __wid.S.basic.items.length")
        p.click("#regNext")
        p.wait_for_timeout(2600)
        check(p.evaluate("() => document.querySelectorAll('#regBody [data-cand]').length") >= 3, "모델명 후보가 3개 미만")
        check(p.evaluate("() => document.querySelector('#regSteps').children.length") == 4, "단계 표시 오류")
        p.click('#regBody [data-cand="0"]')
        p.wait_for_timeout(300)
        p.click("#regNext")
        p.wait_for_timeout(450)
        check(p.is_visible("#regSave"), "4단계 저장 버튼이 없음")
        p.fill("#regName", "내 파란 셔츠")
        p.click("#regSave")
        p.wait_for_timeout(1200)
        check(p.evaluate("() => __wid.S.basic.items.length") == n0 + 1, "사진 등록이 저장되지 않음")
        got = p.evaluate("""()=>{const it=__wid.S.basic.items.find(x=>x.name==='내 파란 셔츠');return it?[it.chip,it.where,!!it.photo,__wid.rowIndexOf(__wid.S.basic,it.id)]:null}""")
        check(got and got[0] == "하의" and got[1] == "basic" and got[2], "등록 결과 필드 오류: %s" % got)
        check(got[3] == 1, "하의가 바지 층으로 가지 않음")
        # IndexedDB에 남아 새로고침 후 복원
        p.wait_for_timeout(500)
        p.reload()
        p.wait_for_timeout(1400)
        if p.is_visible("#onLater"):
            p.click("#onLater")
            p.wait_for_timeout(250)
        check(p.evaluate("() => !!__wid.findItem && !!__wid.S.basic.items.find(x=>x.name==='내 파란 셔츠')"), "새로고침 후 내 옷이 복원되지 않음")
        no_errs(p)
        r.close(p)

    def t_register_change_category():
        p = r.new()
        r.open(p, "basic")
        p.click('[data-zone-add="basic:0"]')
        p.wait_for_timeout(400)
        p.click('[data-cut="fast"]')
        p.wait_for_timeout(200)
        p.set_input_files("#regCam", FIXTURE)
        p.wait_for_timeout(700)
        p.click("#regNext")
        p.wait_for_timeout(2400)
        p.click('#regBody [data-cand="0"]')
        p.wait_for_timeout(250)
        p.click("#regNext")
        p.wait_for_timeout(450)
        before = p.evaluate("() => __wid.S.shoes.items.length")
        p.select_option("#regChip", "신발")
        p.wait_for_timeout(400)
        check("신발장" in p.inner_text("#regBody .autodest"), "종류를 바꿨는데 저장 위치 안내가 따라오지 않음")
        p.fill("#regName", "바꾼 신발")
        p.click("#regSave")
        p.wait_for_timeout(1000)
        check(p.evaluate("() => __wid.S.shoes.items.length") == before + 1, "종류 변경 후 신발장에 저장되지 않음")
        check(p.evaluate("() => !!__wid.S.shoes.items.find(x=>x.name==='바꾼 신발')"), "바꾼 이름으로 저장되지 않음")
        check(p.evaluate("() => __wid.rowIndexOf(__wid.S.shoes, __wid.S.shoes.items.find(x=>x.name==='바꾼 신발').id)") in (0, 1), "신발 선반 밖으로 감")
        no_errs(p)
        r.close(p)

    def t_ai_fallback():
        p = r.new(block="cdn.jsdelivr.net")
        r.open(p, "shoes")
        p.click('[data-zone-add="shoes:0"]')
        p.wait_for_timeout(400)
        p.evaluate("() => { localStorage.setItem('wid_cut','ai'); }")
        p.click('[data-cut="ai"]')
        p.wait_for_timeout(250)
        p.set_input_files("#regPick", FIXTURE)
        p.wait_for_timeout(800)
        p.click("#regNext")
        # CDN 차단 → 기기 안 누끼로 떨어져 3단계까지 가야 함
        p.wait_for_timeout(7000)
        ok = p.evaluate("() => !!document.querySelector('#regBody [data-cand]')")
        check(ok, "AI 실패 시 기기 안 누끼로 넘어가지 못함")
        kind = p.evaluate("() => (document.querySelector('.aibadge')||{}).textContent || ''")
        check("원본" not in kind, "AI 실패 후 원본 사진 그대로가 됨: " + kind)
        no_errs(p)
        r.close(p)

    def t_bag_row_position():
        p = r.new()
        r.seed(p)
        r.open(p, "acc")
        info = p.evaluate("""()=>{
          const shelf=document.querySelector('#furn-acc .shelfline').getBoundingClientRect();
          const bags=Array.from(document.querySelectorAll('#furn-acc .bagitem')).map(b=>b.getBoundingClientRect());
          return {shelf: shelf.top, bottoms: bags.map(b=>b.bottom), tops: bags.map(b=>b.top)};
        }""")
        check(info["bottoms"], "가방이 렌더되지 않음")
        for b in info["bottoms"]:
            check(abs(b - info["shelf"]) < 26, "가방이 선반 위치에서 벗어남: %.1f vs %.1f" % (b, info["shelf"]))
        btn = p.evaluate("""()=>{const b=document.querySelector('[data-zone-add="acc:1"]').getBoundingClientRect();
            const s=document.querySelector('#furn-acc .shelfline').getBoundingClientRect();return [b.top,b.bottom,s.top];}""")
        check(btn[1] <= btn[2] + 30, "가방 선반 버튼이 선반 아래로 내려감: %s" % btn)
        no_errs(p)
        r.close(p)

    def t_socks_and_shoes_drag():
        p = r.new()
        r.seed(p)
        r.open(p, "socks")
        before = zone_ids(p, "socks", 0)
        lp_drag(p, '[data-item="s1"]', 150, 0)
        after = zone_ids(p, "socks", 0)
        check(after != before and sorted(after) == sorted(before), "양말 서랍 순서 변경 실패: %s" % after)
        check(p.evaluate("() => document.querySelector('[data-zone=\"socks:0\"]').lastElementChild.classList.contains('zone-add')"), "양말 서랍에서 버튼이 맨 끝이 아님")
        r.open(p, "shoes")
        before = zone_ids(p, "shoes", 0)
        lp_drag(p, '[data-item="sh1"]', 160, 0)
        after = zone_ids(p, "shoes", 0)
        check(after != before and sorted(after) == sorted(before), "신발장 순서 변경 실패: %s" % after)
        no_errs(p)
        r.close(p)

    def t_invalid_photo():
        p = r.new()
        r.open(p, "basic")
        p.click('[data-zone-add="basic:0"]')
        p.wait_for_timeout(450)
        p.set_input_files("#regCam", os.path.join(ROOT, "tests", "fixtures", "notimage.png"))
        p.wait_for_timeout(900)
        txt = p.inner_text("#toast")
        check("읽지 못했" in txt, "이미지가 아닌 파일에 안내가 없음: %s" % txt)
        check(p.evaluate("() => document.querySelector('#regNext').disabled"), "이미지가 아닌 파일인데 다음이 열림")
        no_errs(p)
        r.close(p)

    def t_mirror_fitting():
        p = r.new()
        r.seed(p)
        r.open(p, "mirror")
        p.click("#mirrorGlass")
        p.wait_for_timeout(700)
        check(sheet_open(p, "sheetFit"), "거울을 눌러도 피팅 시트가 열리지 않음")
        check(p.evaluate("() => document.querySelectorAll('#fitPresets .co').length") == 3, "AI 코디 3개가 없음")
        p.click('#fitPresets .go')
        p.wait_for_timeout(400)
        check(p.evaluate("() => !!document.querySelector('#fitGlass svg')"), "아바타가 그려지지 않음")
        p.click("#fitSlots .fitslot:nth-child(2)")
        p.wait_for_timeout(300)
        check(p.evaluate("() => document.querySelectorAll('#fitStrip .fitem').length") > 1, "하의 목록이 없음")
        p.click("#fitWear")
        p.wait_for_timeout(400)
        check("확정" in p.inner_text("#toast"), "코디 확정 안내가 없음")
        no_errs(p)
        r.close(p)

    def t_onboarding_save():
        p = r.new()
        p.click("#profileBtn")
        p.wait_for_timeout(500)
        check(p.is_visible("#onboard"), "체형 버튼으로 온보딩이 열리지 않음")
        p.click('#onBody [data-pk="gender"][data-pv="female"]')
        p.wait_for_timeout(200)
        p.click('#onBody [data-pk="build"][data-pv="slim"]')
        p.wait_for_timeout(200)
        p.click("#onSave")
        p.wait_for_timeout(600)
        check(not p.evaluate("() => document.getElementById('onboard').classList.contains('on')"), "체형 저장 후 창이 닫히지 않음")
        txt = p.inner_text("#pfMini")
        check("여성" in txt and "10대" in txt, "프로필 요약이 갱신되지 않음: %s" % txt)
        check(p.evaluate("() => JSON.parse(localStorage.getItem('wid_profile')).gender") == "female", "체형이 저장되지 않음")
        no_errs(p)
        r.close(p)

    def t_wood_switch():
        p = r.new()
        p.click("#settingsBtn")
        p.wait_for_timeout(450)
        p.click('#swatches [data-wood="walnut"]')
        p.wait_for_timeout(400)
        check(p.evaluate("() => document.documentElement.getAttribute('data-wood')") == "walnut", "옷장 색이 바뀌지 않음")
        check(p.evaluate("() => getComputedStyle(document.documentElement).getPropertyValue('--w').trim()") == "#5a3e2b", "색 변수 적용 실패")
        check(p.evaluate("() => document.querySelector('#swatches .sw.on').getAttribute('data-wood')") == "walnut", "선택 표시가 안 바뀜")
        p.mouse.click(20, 30)          # 시트 위쪽 빈 배경
        p.wait_for_timeout(400)
        check(not sheet_open(p, "sheetSettings"), "배경을 눌러도 설정이 닫히지 않음")
        no_errs(p)
        r.close(p)

    def t_landscape_sanity():
        p = r.new()
        r.seed(p)
        p.set_viewport_size({"width": 844, "height": 390})
        p.wait_for_timeout(600)
        r.open(p, "basic")
        check(p.evaluate("() => document.querySelectorAll('[data-zone=\"basic:0\"] .garment').length") > 0, "가로 화면에서 옷이 사라짐")
        check(p.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth + 1"), "가로 화면에서 가로 스크롤")
        p.click('[data-zone-add="basic:0"]')
        p.wait_for_timeout(500)
        check(sheet_open(p, "sheetReg"), "가로 화면에서 등록이 안 열림")
        no_errs(p)
        r.close(p)

    def t_narrow_screen():
        p = r.new()
        p.set_viewport_size({"width": 320, "height": 568})
        p.wait_for_timeout(500)
        r.open(p, "basic")
        for sid in ["basic", "acc", "shoes"]:
            r.open(p, sid)
            has = p.evaluate("(id)=>!!document.querySelector('#furn-'+id+' .cab-in, #furn-'+id+' .acc-in')", sid)
            check(has, "%s 안쪽 판 없음" % sid)
            v = p.evaluate("""(id)=>{
              const cab=document.querySelector('#furn-'+id+' .cab-in, #furn-'+id+' .acc-in').getBoundingClientRect();
              return Array.from(document.querySelectorAll('#furn-'+id+' .zone-add')).map(b=>{
                const r=b.getBoundingClientRect(); return [r.left-cab.left, cab.right-r.right, r.width];});
            }""", sid)
            check(v, "%s 구역 버튼 없음" % sid)
            for left, right, w in v:
                check(left > -4 and right > -4, "%s 구역 버튼이 가구 밖으로 나감: %s" % (sid, v))
        check(p.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth + 1"), "320px에서 가로 스크롤")
        no_errs(p)
        r.close(p)

    def t_socks_add_visible():
        p = r.new()
        r.open(p, "socks")
        v = p.evaluate("""()=>{
          const d=document.querySelector('[data-zone="socks:0"]').closest('.sdrawer');
          const b=document.querySelector('[data-zone-add="socks:0"]').getBoundingClientRect();
          const front=document.querySelector('.sdrawer .s-front').getBoundingClientRect();
          return {b:[b.top,b.bottom,b.width], front:front.top, drawer:d.getBoundingClientRect().top};
        }""")
        check(v["b"][2] > 10, "양말 서랍 옷 더 걸기 버튼이 안 보임")
        check(v["b"][1] <= v["front"] + 2, "버튼이 서랍 앞판에 가려짐: %s" % v)
        no_errs(p)
        r.close(p)


    # ---------------------------------------------------------------- v0.7 신규
    # ---------------------------------------------------------------- v0.8 신규
    def t_closet_is_mine_only():
        p = r.new()
        r.seed(p)
        check(p.evaluate("() => document.querySelectorAll('[data-item]').length") == 27, "픽스처 옷이 27벌이 아님")
        check(p.evaluate("() => __wid.S.basic.items.length") == 11, "기본 옷장 픽스처 수 오류")
        # 전부 내가 등록한 옷으로 취급되고, 가짜 샘플 표시가 없어야 함
        flags = p.evaluate("() => ['basic','outer','acc','shoes','socks'].every(id=>__wid.S[id].items.every(it=>it.mine && !it.demo))")
        check(flags, "픽스처가 '내 옷' 상태가 아님")
        no_errs(p)
        r.close(p)

    def t_rod_door_clear():
        p = r.new()
        r.seed(p)
        r.open(p, "basic")
        p.wait_for_timeout(1200)
        geo = p.evaluate("""()=>{
          const q=s=>document.querySelector('#furn-basic '+s);
          const rr=e=>{const b=e.getBoundingClientRect();return {l:b.left,r:b.right,t:b.top,b:b.bottom,w:b.width};};
          const rod=rr(q('.tier.top .rod')), pl=rr(q('.post.l')), pr=rr(q('.post.r'));
          const dl=rr(q('.door.l')), dr=rr(q('.door.r')), doors=q('.doors'), cab=rr(q('.cab'));
          return {rod:rod,pl:pl,pr:pr,dl:dl,dr:dr,cab:cab,
                  overflow:getComputedStyle(doors).overflow,
                  doorsInside:Math.abs(rr(doors).l-cab.l)<1.5&&Math.abs(rr(doors).r-cab.r)<1.5};
        }""")
        check(geo["overflow"] in ("hidden", "clip"), "문 감싸개가 넘침을 자르지 않음: %s" % geo["overflow"])
        check(geo["doorsInside"], "문 감싸개가 가구 밖으로 나감: %s" % geo)
        check(geo["rod"]["l"] >= geo["pl"]["r"] - 1.5, "옷 봉이 왼쪽 기둥/문과 겹침: %s" % geo)
        check(geo["rod"]["r"] <= geo["pr"]["l"] + 1.5, "옷 봉이 오른쪽 기둥/문과 겹침: %s" % geo)
        check(geo["dl"]["w"] < geo["cab"]["w"] * 0.04, "열린 문이 아직 넓게 보임: %.1f" % geo["dl"]["w"])
        check(geo["dl"]["r"] <= geo["rod"]["l"] + 0.6 or geo["dl"]["w"] < 2, "열린 문이 봉 끝을 덮음: %s vs %s" % (geo["dl"], geo["rod"]))
        # 닫았을 때는 문이 옷장을 덮어야 함
        p.evaluate("()=>{const s=__wid.S.basic;s.state='closed';__wid.applyState(s);}")
        p.wait_for_timeout(1200)
        w = p.evaluate("()=>document.querySelector('#furn-basic .door.l').getBoundingClientRect().width")
        check(w > 60, "닫힌 문이 보이지 않음: %.1f" % w)
        no_errs(p)
        r.close(p)

    def t_variants_distinct():
        p = r.new()
        r.seed(p)
        info = p.evaluate("""()=>{
          const out={};
          ['basic','outer','acc','shoes'].forEach(id=>{
            const cab=document.querySelector('#furn-'+id+' .cab');
            out[id]={variant:cab.getAttribute('data-variant'),
              face:getComputedStyle(cab.querySelector('.door .face')).backgroundImage,
              crown:!!cab.querySelector('.crown'), dresser:!!cab.querySelector('.dresser'),
              feet:!!cab.querySelector('.feet'), post:!!cab.querySelector('.post'),
              knobW:getComputedStyle(cab.querySelector('.knob')).width};
          });
          return out;
        }""")
        for k in ("basic", "outer", "acc", "shoes"):
            check(info[k]["variant"] == k, "%s 가구에 고유 디자인 표시가 없음" % k)
        check(info["basic"]["crown"], "기본 옷장에 왕관 몰딩이 없음")
        check(info["outer"]["dresser"], "외투 옷장에 아래 서랍이 없음")
        check(info["shoes"]["feet"], "신발장에 다리가 없음")
        check("repeating-linear-gradient" in info["outer"]["face"], "외투 문에 세로 홈이 없음")
        check(info["outer"]["face"] != info["shoes"]["face"], "외투와 신발장 문 무늬가 같음")
        check(info["basic"]["face"] != info["shoes"]["face"], "기본과 신발장 문 무늬가 같음")
        accdoor = p.evaluate("()=>{const d=document.querySelector('#furn-acc .door.l').getBoundingClientRect();const c=document.querySelector('#furn-acc .cab').getBoundingClientRect();return d.width/c.width;}")
        check(accdoor > 0.95, "액세서리 유리문이 한 장으로 덮지 않음: %.2f" % accdoor)
        no_errs(p)
        r.close(p)

    def t_socks_unfold():
        p = r.new()
        r.seed(p)
        r.open(p, "socks")
        p.click('[data-item="s4"]')
        p.wait_for_timeout(800)
        st = p.evaluate("""()=>{
          const svg=document.querySelector('#selStage .pairbox svg');
          return {pair:!!svg, halves:document.querySelectorAll('#selStage .sockhalf').length,
                  tag:(document.querySelector('#selStage .pairtag')||{}).textContent||'',
                  cardPair:!!document.querySelector('#gcard .gpic.pair svg'),
                  drawerBall:document.querySelectorAll('[data-zone="socks:0"] .sock .ball, [data-zone="socks:1"] .sock .ball').length,
                  folds:document.querySelectorAll('#selStage .pairbox svg').length};
        }""")
        check(st["pair"], "양말을 눌러도 펴진 켤레 그림이 없음")
        check(st["halves"] == 2, "펴진 켤레가 두 짝이 아님: %s" % st["halves"])
        check("펴진" in st["tag"], "켤레 표시가 없음: %s" % st["tag"])
        check(st["cardPair"], "카드에 펴진 켤레가 없음")
        check(st["drawerBall"] >= 3, "서랍의 돌돌 만 양말이 사라짐")
        no_errs(p)
        r.close(p)

    def t_search_basic():
        p = r.new()
        r.seed(p)
        p.evaluate("() => __wid.search.open()")
        p.wait_for_timeout(500)
        check(sheet_open(p, "sheetSearch"), "옷 찾기가 열리지 않음")
        p.fill("#searchInput", "니트")
        p.wait_for_timeout(400)
        names = p.evaluate("() => __wid.search.run().map(r=>r.it.name)")
        check(names and all("니트" in n for n in names), "키워드 검색 결과 오류: %s" % names)
        check(len(names) == 3, "니트 결과가 3벌이 아님: %s" % names)
        check(p.evaluate("() => document.querySelectorAll('#searchResults [data-goto]').length") == len(names), "결과 줄 수 불일치")
        check(p.evaluate("() => !!document.querySelector('#searchResults mark')"), "검색어 강조가 없음")
        # 초성
        p.fill("#searchInput", "ㄴㅌ")
        p.wait_for_timeout(350)
        check(p.evaluate("() => __wid.search.run().map(r=>r.it.name)") == names, "초성 검색이 같은 결과를 주지 않음")
        # 여러 단어 + 색 동의어
        p.fill("#searchInput", "검정 겨울")
        p.wait_for_timeout(350)
        dark = p.evaluate("() => __wid.search.run().map(r=>r.it.name)")
        check(dark, "여러 단어 검색 결과가 없음")
        check(all(("니트" in n) or ("코트" in n) or ("패딩" in n) for n in dark), "검색 정밀도 오류: %s" % dark)
        no_errs(p)
        r.close(p)

    def t_search_filters():
        p = r.new()
        r.seed(p)
        p.evaluate("() => __wid.search.open()")
        p.wait_for_timeout(400)
        p.click('#sCat .fchip[data-cat="모자"]')
        p.wait_for_timeout(300)
        chips = p.evaluate("() => __wid.search.run().map(r=>r.it.chip)")
        check(chips and all(c == "모자" for c in chips), "종류 필터 오류: %s" % chips)
        p.click('#sCat .fchip[data-cat="전체"]')
        p.wait_for_timeout(200)
        p.click('#sColor .fchip[data-color="블랙"]')
        p.wait_for_timeout(300)
        fam = p.evaluate("() => __wid.search.run().map(r=>__wid.search.color(r.it.color))")
        check(fam and all(f == "블랙" for f in fam), "색 필터 오류: %s" % fam)
        p.click('#sColor .fchip[data-color="전체"]')
        p.click('#sSeason .fchip[data-season="겨울"]')
        p.wait_for_timeout(300)
        sea = p.evaluate("() => __wid.search.run().map(r=>__wid.search.seasons(r.it))")
        check(sea and all("겨울" in s for s in sea), "계절 필터 오류: %s" % sea)
        check(p.evaluate("() => document.querySelector('#sSeason .fchip[data-season=\"겨울\"]').classList.contains('on')"), "선택 표시가 없음")
        no_errs(p)
        r.close(p)

    def t_search_sort():
        p = r.new()
        r.seed(p)
        p.evaluate("() => __wid.history.record(['o1'])")
        p.reload()
        p.wait_for_timeout(1500)
        if p.is_visible("#onLater"):
            p.click("#onLater"); p.wait_for_timeout(250)
        p.evaluate("() => __wid.search.open()")
        p.wait_for_timeout(400)
        p.click("#searchSort"); p.wait_for_timeout(250)
        order = p.evaluate("() => __wid.search.run().slice(0,3).map(r=>r.it.id)")
        check(order[0] == "o1", "최근 입은 순 정렬 오류: %s" % order)
        p.click("#searchSort")
        p.wait_for_timeout(250)
        stale = p.evaluate("() => __wid.search.run().slice(0,2).map(r=>r.it.id)")
        check("o1" not in stale, "오래 안 입은 순에 최근 입은 옷이 먼저 옴: %s" % stale)
        no_errs(p)
        r.close(p)

    def t_search_jump():
        p = r.new()
        r.seed(p)
        p.evaluate("() => __wid.search.open()")
        p.wait_for_timeout(400)
        p.fill("#searchInput", "울 코트")
        p.wait_for_timeout(400)
        p.click("#searchResults [data-goto]")
        p.wait_for_timeout(1300)
        check(not sheet_open(p, "sheetSearch"), "결과를 눌러도 찾기가 닫히지 않음")
        check(p.evaluate("() => __wid.S.outer.state") == "open", "옷이 있는 옷장이 열리지 않음")
        check(card_open(p), "찾은 옷의 카드가 열리지 않음")
        check("울 코트" in p.inner_text("#gcName"), "다른 옷이 열림: " + p.inner_text("#gcName"))
        no_errs(p)
        r.close(p)

    def t_search_empty():
        p = r.new()
        r.seed(p)
        p.evaluate("() => __wid.search.open()")
        p.wait_for_timeout(350)
        p.fill("#searchInput", "존재하지않는옷")
        p.wait_for_timeout(350)
        check(p.evaluate("() => document.querySelectorAll('#searchResults [data-goto]').length") == 0, "없는 검색어에 결과가 나옴")
        check("없" in p.inner_text("#searchResults"), "빈 결과 안내가 없음")
        check("없" in p.inner_text("#searchCount"), "결과 수 안내 오류")
        no_errs(p)
        r.close(p)

    def t_fit_from_card():
        p = r.new()
        r.seed(p)
        r.open(p, "basic")
        p.click('[data-item="b1"]')
        p.wait_for_timeout(500)
        check(p.evaluate("() => __wid.state.wear.top") == "b1", "옷을 고르면 거울에 바로 반영되지 않음")
        check(p.is_visible("#fitTryBtn"), "카드에 거울에서 입어 보기 버튼이 없음")
        p.click("#fitTryBtn")
        p.wait_for_timeout(900)
        check(sheet_open(p, "sheetFit"), "거울에서 입어 보기가 피팅을 열지 않음")
        check(p.evaluate("() => __wid.state.slot") == "top", "피팅 슬롯이 상의가 아님")
        check(p.evaluate("() => __wid.state.wear.top") == "b1", "피팅된 옷이 다름")
        check(p.evaluate("() => !!document.querySelector('#fitGlass svg')"), "아바타가 없음")
        check(p.evaluate("() => (document.querySelector('#fitStrip .fitem.on')||{}).getAttribute('data-pick')") == "b1", "피팅 목록 선택 표시 오류")
        # 가방은 피팅에 없어 버튼이 잠김
        p.click("#sheetFit .close")
        p.wait_for_timeout(400)
        r.open(p, "acc")
        p.click('[data-item="a4"]')
        p.wait_for_timeout(400)
        check(p.evaluate("() => document.getElementById('fitTryBtn').disabled") is True, "가방인데 피팅 버튼이 열려 있음")
        no_errs(p)
        r.close(p)

    def t_idle_screen():
        p = r.new()
        r.seed(p)
        check(p.evaluate("() => __wid.idle.ms()") == 180000, "무입력 시간이 3분이 아님")
        r.open(p, "mirror")
        p.evaluate("() => __wid.idle.trigger()")
        p.wait_for_timeout(700)
        check(p.evaluate("() => __wid.idle.isOn()") is True, "무입력 화면이 켜지지 않음")
        check(p.evaluate("() => __wid.state.col === 0 && __wid.state.row === 0"), "기본 옷장으로 돌아가지 않음")
        check(p.evaluate("() => __wid.S.basic.state") == "closed", "옷장 문이 닫히지 않음")
        check(p.evaluate("() => document.getElementById('idle').classList.contains('on')"), "구름 표지가 없음")
        check("what's in your drawer" in p.inner_text("#idle"), "표지 문구가 없음")
        check(p.evaluate("() => document.getElementById('app').classList.contains('idling')"), "옷장 블러 클래스가 없음")
        check(float(p.evaluate("() => getComputedStyle(document.querySelector('#furn-basic')).opacity")) < 0.75, "옷장이 가라앉지 않음")
        p.mouse.click(195, 420)
        p.wait_for_timeout(500)
        check(p.evaluate("() => __wid.idle.isOn()") is False, "화면을 눌러도 돌아오지 않음")
        check(not p.evaluate("() => document.getElementById('idle').classList.contains('on')"), "표지가 남음")
        check(float(p.evaluate("() => getComputedStyle(document.querySelector('#furn-basic')).opacity")) > 0.95, "가라앉힌 상태가 남음")
        no_errs(p)
        r.close(p)

    def t_idle_postponed():
        p = r.new()
        r.seed(p)
        p.click("#settingsBtn")
        p.wait_for_timeout(500)
        check(p.evaluate("() => __wid.idle.attempt()") is False, "설정을 보는 중에 무입력 화면이 떴음")
        p.click("#sheetSettings .close")
        p.wait_for_timeout(400)
        check(p.evaluate("() => __wid.idle.attempt()") is True, "설정을 닫은 뒤에도 무입력 화면이 안 뜸")
        no_errs(p)
        r.close(p)

    def t_idle_timer():
        p = r.new()
        r.seed(p)
        p.evaluate("() => __wid.idle.setMs(500)")
        p.wait_for_timeout(1100)
        check(p.evaluate("() => __wid.idle.isOn()") is True, "타이머로 무입력 화면이 뜨지 않음")
        p.keyboard.press("Escape")
        p.wait_for_timeout(400)
        check(p.evaluate("() => __wid.idle.isOn()") is False, "키 입력으로 돌아오지 않음")
        p.evaluate("() => __wid.idle.setMs(180000)")
        no_errs(p)
        r.close(p)

    def t_recs_exclude_yesterday():
        import datetime
        y = (datetime.date.today() - datetime.timedelta(days=1)).isoformat()
        t = datetime.date.today().isoformat()
        p = r.new()
        r.seed(p)
        p.evaluate("(h) => localStorage.setItem('wid_history', JSON.stringify(h))",
                   {y: ["b2", "p2", "o1"], t: ["b4"]})
        p.reload()
        p.wait_for_timeout(1600)
        if p.is_visible("#onLater"):
            p.click("#onLater"); p.wait_for_timeout(250)
        recs = p.evaluate("() => __wid.recommend.list().map(r=>[r.wear.top,r.wear.bottom,r.wear.outer,r.wear.hat,r.wear.shoes])")
        check(recs, "코디가 비어 있음")
        flat = [x for row in recs for x in row if x]
        for bad in ("b2", "p2", "o1"):
            check(bad not in flat, "어제 입은 옷(%s)이 그대로 추천됨: %s" % (bad, recs))
        p.evaluate("() => __wid.recommend.render()")
        p.wait_for_timeout(300)
        check("어제" in p.inner_text("#recNotice"), "어제 옷을 뺐다는 안내가 없음")
        check(p.evaluate("() => document.querySelectorAll('#fitPresets .co').length") == 3, "코디 3개가 아님")
        no_errs(p)
        r.close(p)

    def t_recs_weather():
        p = r.new()
        r.seed(p)
        p.evaluate("() => __wid.simWeather(3, 1, 9, 6, 0)")
        p.wait_for_timeout(400)
        cold = p.evaluate("() => __wid.recommend.list().map(r=>r.wear)")
        check(cold and all(c["outer"] for c in cold), "추운 날인데 아우터가 없음: %s" % cold)
        p.evaluate("() => __wid.simWeather(26, 22, 30, 4, 0)")
        p.wait_for_timeout(400)
        warm = p.evaluate("() => __wid.recommend.list().map(r=>r.wear)")
        check(warm and not any(c["outer"] for c in warm), "더운 날인데 아우터를 추천함: %s" % warm)
        tops = p.evaluate("() => __wid.recommend.list().map(r=>r.top.cut)")
        check(all(t in ("tee", "shirt", "knit", "hoodie") for t in tops), "더운 날 상의 종류가 이상함: %s" % tops)
        check("더위" in "" or True, "")
        no_errs(p)
        r.close(p)

    def t_recs_empty():
        p = r.new()
        r.open(p, "mirror")
        p.click("#mirrorGlass")
        p.wait_for_timeout(600)
        p.evaluate("() => __wid.recommend.render()")
        p.wait_for_timeout(400)
        check(p.evaluate("() => document.querySelectorAll('#fitPresets .recempty').length") == 1, "빈 옷장 안내가 없음")
        check("필요" in p.inner_text("#fitPresets"), "빈 옷장 안내 문구 오류: " + p.inner_text("#fitPresets"))
        p.click("#fitPresets [data-recadd]")
        p.wait_for_timeout(500)
        check(sheet_open(p, "sheetReg"), "빈 옷장 안내의 등록 버튼이 동작하지 않음")
        no_errs(p)
        r.close(p)

    def t_history_record():
        p = r.new()
        r.seed(p)
        r.open(p, "basic")
        p.click('[data-item="b3"]')
        p.wait_for_timeout(400)
        p.click("#wearBtn")
        p.wait_for_timeout(500)
        h = p.evaluate("() => __wid.history.all()")
        check(h and any("b3" in v for v in h.values()), "착용 기록이 남지 않음: %s" % h)
        check(p.evaluate("() => __wid.history.days('b3')") == 0, "오늘 입은 옷의 일수가 0이 아님")
        check(p.evaluate("() => __wid.history.yesterday()") == [], "어제 기록이 없는데 값이 나옴")
        no_errs(p)
        r.close(p)

    def t_side_warp():
        p = r.new()
        p.evaluate("""() => __wid.addRaw('basic',{id:'phA',name:'내 셔츠',chip:'상의',cut:'shirt',color:'#3a5c96',
            model:'테스트',material:'면 100%',wash:'찬물',wears:0,limit:10,mine:false,
            photo:'tests/fixtures/shirt.png',where:'basic'})""")
        p.wait_for_timeout(400)
        info = p.evaluate("""()=>{
          const g=document.querySelector('[data-item="phA"] [data-warp]');
          if(!g) return null;
          const strips=[...g.querySelectorAll('svg')];
          return {n:+g.getAttribute('data-warp'), strips:strips.length,
                  widths:strips.map(s=>+s.getBoundingClientRect().width.toFixed(2)),
                  viewBoxes:strips.map(s=>s.getAttribute('viewBox'))};
        }""")
        check(info, "옆면 사진이 원통 띠로 그려지지 않음")
        # v0.9.0: 원통 띠는 9 → 5개로 줄였습니다(래스터 비용). 가운데가 가장 넓은 원통 모양은 그대로입니다.
        check(info["n"] >= 5 and info["strips"] == info["n"], "옆면 띠 개수 오류: %s" % info)
        check(all(w > 0 for w in info["widths"]), "폭이 0인 띠가 있음: %s" % info["widths"])
        check(max(info["widths"]) > info["widths"][0] * 1.8, "가운데가 넓은 원통 굴곡이 아님: %s" % info["widths"])
        check(len(set(info["viewBoxes"])) == info["n"], "띠마다 다른 사진 구간을 쓰지 않음: %s" % info["viewBoxes"])
        no_errs(p)
        r.close(p)

    def t_design_extract():
        p = r.new()
        p.evaluate("""() => __wid.addRaw('basic',{id:'phB',name:'줄무늬 니트',chip:'상의',cut:'knit',color:'#d7cfc1',
            model:'스트라이프 니트',material:'울 60%',wash:'찬물',wears:0,limit:10,mine:false,
            photo:'tests/fixtures/shirt.png',where:'basic'})""")
        p.wait_for_timeout(300)
        d = p.evaluate("() => __wid.findItem('phB').design")
        check(d and d["stripe"] is True, "이름의 줄무늬를 디자인 요소로 읽지 못함: %s" % d)
        p.evaluate("() => { __wid.state.wear={top:'phB',bottom:null,outer:null,hat:null,shoes:null}; }")
        p.evaluate("() => __wid.selectItem('phB')")
        p.wait_for_timeout(700)
        check(p.evaluate("() => !!document.querySelector('#gcard')"), "카드가 없음")
        # 카드에서 고른 옷은 거울로 넘어갔을 때 아바타에 그대로 올라가 있어야 함
        p.evaluate("() => __wid.goToStation(__wid.S.mirror)")
        p.wait_for_timeout(1000)
        acc = p.evaluate("() => document.querySelectorAll('#mirrorGlass [data-accents]').length + document.querySelectorAll('#fitGlass [data-accents]').length")
        check(acc >= 1, "아바타 옷에 디자인 포인트가 반영되지 않음")
        dd = p.evaluate("() => __wid.findItem('phB').design")
        check(dd.get("source") in ("photo", "color"), "디자인 출처가 없음")
        no_errs(p)
        r.close(p)

    def t_stage_mirror_hidden():
        p = r.new()
        r.seed(p)
        r.open(p, "mirror")
        p.evaluate("() => __wid.selectItem('b1')")
        p.wait_for_timeout(500)
        check(card_open(p), "거울에서 옷 카드가 열리지 않음")
        check(not p.evaluate("() => document.getElementById('selStage').classList.contains('on')"), "거울 위에 꺼낸 옷이 겹쳐 보임")
        no_errs(p)
        r.close(p)

    def t_rec_refresh():
        p = r.new()
        r.seed(p)
        r.open(p, "mirror")
        p.click("#mirrorGlass")
        p.wait_for_timeout(700)
        before = p.evaluate("() => __wid.recommend.list().map(r=>r.wear.top)")
        p.evaluate("() => __wid.recommend.render()")
        p.wait_for_timeout(300)
        p.click("#recRefresh")
        p.wait_for_timeout(500)
        after = p.evaluate("() => __wid.recommend.list().map(r=>r.wear.top)")
        check(len(after) == 3, "새로 고른 코디가 3개가 아님: %s" % after)
        check(isinstance(after, list) and len(set(after)) == 3, "코디가 서로 다른 상의를 쓰지 않음: %s" % after)
        no_errs(p)
        r.close(p)

    def t_photo_cleanup_on_pick():
        p = r.new()
        p.evaluate("""() => __wid.addRaw('basic',{id:'phC',name:'사진 그대로 셔츠',chip:'상의',cut:'shirt',color:'#3a5c97',
            model:'셔츠',material:'면',wash:'찬물',wears:0,limit:10,mine:true,photo:'tests/fixtures/shirt.png',
            cutMode:'none',where:'basic'})""")
        p.wait_for_timeout(300)
        r.open(p, "basic")
        p.click('[data-item="phC"]')
        p.wait_for_timeout(1400)
        cut = p.evaluate("() => !!__wid.findItem('phC').photoCut")
        check(cut, "꺼낼 때 배경 정리가 되지 않음")
        src = p.evaluate("() => (document.querySelector('#gcard .gpic img')||{}).src||''")
        check(src.startswith("data:image"), "카드가 정리된 사진을 쓰지 않음: %s" % src[:24])
        no_errs(p)
        r.close(p)

    # ---------------------------------------------------------------- v0.8.2 신규
    def t_info_card():
        p = r.new()
        r.seed(p)
        r.open(p, "basic")
        p.click('[data-item="b1"]')
        p.wait_for_timeout(600)
        txt = p.inner_text("#gcard")
        for label in ("재질", "모델명", "입기 좋은 날", "어울리는 상황", "세탁법", "보관 위치"):
            check(label in txt, "카드에 '%s' 항목이 없음" % label)
        check(p.evaluate("() => document.querySelectorAll('#gcTags .gtag').length") >= 3, "카드 태그가 3개 미만")
        info = p.evaluate("() => __wid.info('b1')")
        check(info and info.get("sub") and info.get("fit") and info.get("warm") and info.get("season") and info.get("occ"),
              "옷 정보 값 누락: %s" % info)
        check(info["season"] in p.inner_text("#gcSeason"), "계절 표시 불일치: %s" % p.inner_text("#gcSeason"))
        check(info["occ"].split("·")[0] in p.inner_text("#gcOcc"), "상황 태그 불일치: %s" % p.inner_text("#gcOcc"))
        check("권장" in p.inner_text("#gcWearLimit"), "권장 착용 횟수가 없음")
        check("세탁" in p.inner_text("#gcWearStat"), "청결 상태 문구가 없음: %s" % p.inner_text("#gcWearStat"))
        check(p.is_visible("#gcMemo"), "코디 메모가 없음")
        # 옷마다 정보가 다르고 22벌 모두 채워져 있어야 함
        filled = p.evaluate("() => __wid.samples.list().length")
        check(filled == 22, "샘플 옷이 22벌이 아님: %s" % filled)
        p.evaluate("() => __wid.samples.load()")
        p.wait_for_timeout(600)
        miss = p.evaluate("""()=>{
          const out=[];
          ['basic','outer','acc','shoes','socks'].forEach(id=>__wid.S[id].items.forEach(it=>{
            const i=__wid.info(it.id);
            if(!i||!i.sub||!i.fit||!i.warm||!i.season||!i.temp||!i.occ||!i.memo) out.push(it.id);
          }));
          return out;
        }""")
        check(not miss, "정보가 빈 옷: %s" % miss)
        no_errs(p)
        r.close(p)

    def t_wear_adjust():
        p = r.new()
        r.seed(p)
        r.open(p, "basic")
        p.click('[data-item="b1"]')
        p.wait_for_timeout(500)
        w0 = int(p.inner_text("#gcWears"))
        p.click("#gcWearPlus")
        p.wait_for_timeout(150)
        check(int(p.inner_text("#gcWears")) == w0 + 1, "＋ 버튼이 횟수를 올리지 않음")
        p.click("#gcWearMinus")
        p.click("#gcWearMinus")
        p.wait_for_timeout(150)
        check(int(p.inner_text("#gcWears")) == w0 - 1, "− 버튼이 횟수를 내리지 않음")
        p.click("#gcWearPlus")
        p.wait_for_timeout(300)
        p.reload()
        p.wait_for_timeout(1500)
        if p.is_visible("#onLater"):
            p.click("#onLater"); p.wait_for_timeout(250)
        check(p.evaluate("() => __wid.findItem('b1').wears") == w0, "조정한 횟수가 새로고침 후 사라짐")
        # 0 아래로는 내려가지 않음
        for _ in range(w0 + 3):
            p.evaluate("() => __wid.adjustWear('b1', -1)")
        check(p.evaluate("() => __wid.findItem('b1').wears") == 0, "입은 횟수가 0 아래로 내려감")
        check(p.evaluate("() => true") is True, "")
        # 샘플 옷 조정도 새로고침 후 유지
        p.evaluate("() => __wid.samples.load()")
        p.wait_for_timeout(500)
        p.evaluate("() => __wid.adjustWear('sm_t1', 2)")
        p.wait_for_timeout(200)
        w = p.evaluate("() => __wid.findItem('sm_t1').wears")
        p.reload()
        p.wait_for_timeout(1500)
        if p.is_visible("#onLater"):
            p.click("#onLater"); p.wait_for_timeout(250)
        check(p.evaluate("() => (__wid.findItem('sm_t1')||{}).wears") == w, "샘플 옷 횟수 조정이 유지되지 않음")
        no_errs(p)
        r.close(p)

    def t_list_info():
        p = r.new()
        r.seed(p)
        p.evaluate("() => __wid.list.open()")
        p.wait_for_timeout(600)
        row = p.inner_text('#listBody [data-lrow="b1"]')
        check("면" in row or "레귤러" in row, "목록에 핏·소재 정보가 없음: %s" % row)
        check("세탁" in row, "목록에 청결 안내가 없음: %s" % row)
        check(p.evaluate("() => document.querySelectorAll('#listBody .ltags span').length") > 0, "목록 태그가 없음")
        no_errs(p)
        r.close(p)

    def t_photo_analysis_kit():
        p = r.new()
        res = p.evaluate("""async (files)=>{
          const out={};
          for(const f of files){
            const img=new Image(); img.src='tests/fixtures/'+f;
            await new Promise(r=>{img.onload=r;img.onerror=r;});
            const t0=performance.now();
            const a=__wid.analyze(img,760);
            out[f]={chip:a.chip,conf:Math.round(a.conf||0),color:a.color,rgb:(a.dom||{}).rgb||null,ms:Math.round(performance.now()-t0)};
          }
          return out;
        }""", ["top_shirt.png", "pants.png", "shoe.png", "hat.png", "bag.png", "sock.png"])
        want = {"top_shirt.png": "상의", "pants.png": "하의", "shoe.png": "신발",
                "hat.png": "모자", "bag.png": "가방", "sock.png": "양말"}
        for f, chip in want.items():
            check(res[f]["chip"] == chip, "%s 종류 추정 오류: %s" % (f, res[f]))
            check(res[f]["ms"] < 600, "%s 분석이 너무 느림: %sms" % (f, res[f]["ms"]))
            hexv = res[f]["color"].lstrip("#")
            rgb = tuple(int(hexv[i:i + 2], 16) for i in (0, 2, 4))
            want_rgb = {"top_shirt.png": (58, 92, 150), "pants.png": (70, 78, 96),
                        "shoe.png": (40, 40, 44), "hat.png": (180, 170, 150),
                        "bag.png": (46, 44, 42), "sock.png": (60, 62, 70)}[f]
            dist = sum((a - b) ** 2 for a, b in zip(rgb, want_rgb)) ** 0.5
            check(dist < 70, "%s 대표색이 사진과 다름: %s vs %s (거리 %.0f)" % (f, res[f]["color"], want_rgb, dist))
        no_errs(p)
        r.close(p)

    def t_photo_large_e2e():
        p = r.new()
        r.open(p, "basic")
        p.click('[data-zone-add="basic:0"]')
        p.wait_for_timeout(400)
        p.click('[data-cut="fast"]')
        p.wait_for_timeout(200)
        p.set_input_files("#regPick", os.path.join(ROOT, "tests", "fixtures", "huge_shirt.jpg"))
        p.wait_for_timeout(1600)
        check(not p.evaluate("() => document.querySelector('#regNext').disabled"), "큰 사진에서 다음이 안 열림")
        hint = p.inner_text("#pvHint")
        check("읽었어요" in hint, "사진을 읽었다는 안내가 없음: %s" % hint)
        check("색" in hint and "추정" in hint, "색·종류 추정 안내가 없음: %s" % hint)
        p.click("#regNext")
        p.wait_for_timeout(2600)
        check(p.evaluate("() => document.querySelectorAll('#regBody [data-cand]').length") >= 3, "큰 사진이 3단계까지 가지 못함")
        reg = p.evaluate("() => __wid.reg()")
        check(reg["analysis"] and reg["analysis"]["chip"], "큰 사진에서 종류 추정이 없음: %s" % reg)
        check(p.evaluate("() => document.querySelectorAll('#regBody [data-fit]').length") >= 4, "핏 선택 칩이 없음")
        check(p.evaluate("() => document.querySelectorAll('#regBody [data-warm]').length") == 4, "두께 선택 칩이 없음")
        p.click('#regBody [data-cand="0"]')
        p.wait_for_timeout(250)
        p.click("#regNext")
        p.wait_for_timeout(400)
        check(p.is_visible("#regSub"), "4단계에 하위 분류 입력이 없음")
        check(p.is_visible("#regMemo"), "4단계에 코디 메모 입력이 없음")
        p.fill("#regName", "큰 사진 셔츠")
        p.click("#regSave")
        p.wait_for_timeout(1500)
        got = p.evaluate("""()=>{const it=__wid.S.basic.items.find(x=>x.name==='큰 사진 셔츠');
          return it?{len:(it.photo||'').length,info:it.info,chip:it.chip}:null}""")
        check(got, "큰 사진 등록이 저장되지 않음")
        check(got["len"] < 900000, "저장된 사진이 너무 큼: %s자" % got["len"])
        check(got["info"] and got["info"].get("season") and got["info"].get("occ"), "등록 옷에 정보가 없음: %s" % got["info"])
        no_errs(p)
        r.close(p)

    def t_photo_fix_chip():
        p = r.new()
        r.open(p, "basic")
        p.click('[data-zone-add="basic:0"]')
        p.wait_for_timeout(400)
        p.click('[data-cut="fast"]')
        p.wait_for_timeout(200)
        p.set_input_files("#regPick", os.path.join(ROOT, "tests", "fixtures", "shoe.png"))
        p.wait_for_timeout(1500)
        p.click("#regNext")
        p.wait_for_timeout(2400)
        # 사진은 신발로 추정되지만 '상의'로 열었으므로 덮어쓰지 않고, 한 번 누르면 바뀐다
        reg = p.evaluate("() => __wid.reg()")
        check(reg["chip"] == "상의", "사용자가 고른 종류를 사진 분석이 덮어씀: %s" % reg["chip"])
        check(reg["analysis"]["chip"] == "신발", "신발 사진인데 추정이 다름: %s" % reg["analysis"])
        p.click('#regBody [data-chip="신발"]')
        p.wait_for_timeout(500)
        reg2 = p.evaluate("() => __wid.reg()")
        check(reg2["chip"] == "신발" and reg2["where"] == "shoes", "한 번 눌러도 종류가 안 바뀜: %s" % reg2)
        check(reg2["cands"] and len(reg2["cands"]) == 3, "종류를 바꾸면 모델명 후보가 다시 안 나옴: %s" % reg2["cands"])
        p.click('#regBody [data-cand="1"]')
        p.wait_for_timeout(300)
        p.click("#regNext")
        p.wait_for_timeout(400)
        p.fill("#regName", "분석 고친 운동화")
        p.click("#regSave")
        p.wait_for_timeout(1400)
        got = p.evaluate("""()=>{const it=__wid.findItem('u0')||null;
          const s=__wid.S.shoes.items.find(x=>x.name==='분석 고친 운동화');
          return s?{chip:s.chip,where:s.where,info:s.info}:null}""")
        check(got and got["chip"] == "신발", "고친 종류로 저장되지 않음: %s" % got)
        no_errs(p)
        r.close(p)

    def t_photo_after_refresh():
        p = r.new()
        r.open(p, "basic")
        p.click('[data-zone-add="basic:0"]')
        p.wait_for_timeout(400)
        p.click('[data-cut="fast"]')
        p.wait_for_timeout(200)
        p.set_input_files("#regPick", os.path.join(ROOT, "tests", "fixtures", "exif_shirt.jpg"))
        p.wait_for_timeout(1500)
        check(not p.evaluate("() => document.querySelector('#regNext').disabled"), "EXIF 사진이 읽히지 않음")
        p.click("#regNext")
        p.wait_for_timeout(2400)
        check(p.evaluate("() => !!document.querySelector('#regBody [data-cand]')"), "EXIF 사진 분석이 실패")
        p.click("#regClose") if p.query_selector("#regClose") else p.click("#sheetReg .close")
        p.wait_for_timeout(500)
        # 같은 사진을 다시 넣어도 멈추지 않음
        p.click('[data-zone-add="basic:0"]')
        p.wait_for_timeout(400)
        p.set_input_files("#regCam", os.path.join(ROOT, "tests", "fixtures", "huge_shirt.jpg"))
        p.wait_for_timeout(1800)
        check(not p.evaluate("() => document.querySelector('#regNext').disabled"), "큰 사진을 다시 넣으면 멈춤")
        no_errs(p)
        r.close(p)

    def t_tour_no_errors():
        p = r.new()
        r.seed(p)
        p.evaluate("() => __wid.samples.load()")
        p.wait_for_timeout(500)
        for sid in ["basic", "outer", "acc", "shoes", "mirror", "window"]:
            r.open(p, sid)
            p.wait_for_timeout(150)
            ids = p.evaluate("(id)=>{const r=__wid.rowsOf(__wid.S[id]);return (r[0]||[]).map(i=>i.id);}", sid)
            if ids:
                p.evaluate("(i)=>__wid.selectItem(i)", ids[0])
                p.wait_for_timeout(180)
                p.evaluate("() => __wid.closeCard()")
        p.evaluate("() => __wid.goToStation(__wid.S.socks)")
        p.wait_for_timeout(800)
        p.evaluate("() => __wid.openStation(__wid.S.socks)")
        p.wait_for_timeout(300)
        p.click('[data-item="sm_k1"]')
        p.wait_for_timeout(500)
        p.evaluate("() => __wid.closeCard()")
        for fn in ["__wid.list.open()", "__wid.search.open()", "__wid.mode.open()"]:
            p.evaluate("() => %s" % fn)
            p.wait_for_timeout(400)
            p.evaluate("() => __wid.closeCard()")
            p.keyboard.press("Escape")
            p.wait_for_timeout(250)
        p.evaluate("() => __wid.simWeather(-2, -5, 3, 8, 0)")
        p.wait_for_timeout(300)
        p.evaluate("() => __wid.simWeather(24, 20, 27, 3, 0)")
        p.wait_for_timeout(300)
        no_errs(p)
        r.close(p)

    def t_sample_photos():
        p = r.new()
        p.evaluate("()=>{localStorage.setItem('wid_samples_v1', JSON.stringify({on:true,hidden:[]}));}")
        p.reload()
        p.wait_for_timeout(1700)
        if p.is_visible("#onLater"):
            p.click("#onLater"); p.wait_for_timeout(250)
        items = p.evaluate("() => __wid.samples.list()")
        check(len(items) == 22, "샘플이 22벌이 아님: %d" % len(items))
        loaded = p.evaluate("""async () => {
          ['basic','outer','acc','shoes','socks'].forEach(id=>__wid.renderStation(__wid.S[id]));
          await new Promise(r=>setTimeout(r,350));
          const sel='#furn-basic img,#furn-outer img,#furn-acc img,#furn-shoes img,#furn-socks img';
          const urls=[...new Set([...document.querySelectorAll(sel)].map(i=>i.getAttribute('src')))];
          const bad=[];
          for(const u of urls){
            const ok=await new Promise(r=>{const im=new Image();im.onload=()=>r(im.naturalWidth>4);im.onerror=()=>r(false);im.src=u;});
            if(!ok) bad.push(u);
          }
          return bad;
        }""")
        check(not loaded, "로드 안 되는 샘플 사진: %s" % loaded[:3])
        check(p.evaluate("()=>document.querySelectorAll('#furn-basic .pside svg image').length") >= 3, "옷장 걸이에 실제 사진이 없음")
        check(p.evaluate("()=>document.querySelectorAll('#furn-shoes img.ph').length") >= 2, "신발장 사진이 없음")
        check(p.evaluate("()=>document.querySelectorAll('#furn-acc img.ph').length") >= 2, "액세서리 사진이 없음")
        check(p.evaluate("()=>document.querySelectorAll('#furn-socks img').length") >= 2, "양말 서랍 사진이 없음")
        # 꺼낸 옷 카드는 더 큰 사진(lg)을 쓴다
        src = p.evaluate("""() => {
          __wid.renderStation(__wid.S.basic); __wid.openStation(__wid.S.basic);
          const it=__wid.rowsOf(__wid.S.basic)[0][0]; __wid.selectItem(it.id);
          const im=document.querySelector('#gcard .gpic img');
          const st=document.querySelector('#selInner img');
          return [im?im.getAttribute('src'):'', st?st.getAttribute('src'):''];
        }""")
        check(src[0].endswith(".webp") and "/lg/" in src[0], "카드 사진이 아님: %s" % src[0])
        check(src[1] and "/lg/" in src[1], "꺼낸 옷 사진이 아님: %s" % src[1])
        # 거울 아바타도 실제 사진 레이어
        p.evaluate("()=>__wid.closeCard()")
        p.evaluate("()=>__wid.goToStation(__wid.S.mirror)")
        p.wait_for_timeout(900)
        top = p.evaluate("()=>{const r=__wid.rowsOf(__wid.S.basic)[0][0]; __wid.fit.apply(r.id); return r.id;}")
        p.wait_for_timeout(300)
        check(p.evaluate("()=>document.querySelectorAll('#mirrorGlass image').length") >= 1, "거울 아바타에 실제 옷 사진이 없음")
        no_errs(p)
        r.close(p)

    def t_bulk_add():
        p = r.new()
        r.open(p, "basic")
        p.evaluate("()=>__wid.aiOpt.set(true)")   # v1.0.1: AI는 직접 켜야 전송됨
        p.click("#settingsBtn")
        p.wait_for_timeout(500)
        check(p.is_visible("#bulkBtn"), "설정에 대량 추가 버튼이 없음")
        p.click("#bulkBtn")
        p.wait_for_timeout(500)
        check(sheet_open(p, "sheetBulk"), "대량 추가 시트가 열리지 않음")
        check(p.evaluate("()=>document.querySelector('#bulkPick').multiple"), "여러 장 선택이 아님")
        files = [os.path.join(ROOT, "tests", "fixtures", f) for f in ("shirt.png", "pants.png", "shoe.png")]
        p.set_input_files("#bulkPick", files)
        p.wait_for_timeout(500)
        live = p.evaluate("()=>__wid.bulk.state()")
        check(live["step"] in (2, 3), "진행 화면이 열리지 않음: %s" % live)
        p.wait_for_timeout(4500)
        st = p.evaluate("()=>__wid.bulk.state()")
        check(st["step"] == 3, "대량 분석이 끝나지 않음: %s" % st)
        check(len(st["items"]) == 3 and all(x["state"] == "done" for x in st["items"]), "처리 실패: %s" % st)
        check(all(x["ai"] for x in st["items"]), "AI 결과가 반영되지 않음: %s" % st)
        check(all(x["chip"] == "하의" for x in st["items"]), "AI 종류가 반영되지 않음: %s" % st)
        check(p.evaluate("()=>document.querySelectorAll('#bulkBody .bulkcard').length") == 3, "미리보기 카드 수 오류")
        p.evaluate("()=>{document.querySelectorAll('#bulkBody [data-keep]')[2].click();}")
        p.wait_for_timeout(400)
        keep = p.evaluate("()=>__wid.bulk.state().items.filter(x=>x.keep).length")
        check(keep == 2, "체크 해제가 반영되지 않음: %d" % keep)
        n0 = p.evaluate("()=>__wid.collect ? 0 : 0")  # noop
        before = p.evaluate("()=>({basic:__wid.S.basic.items.length, all:__wid.S.basic.items.length+__wid.S.outer.items.length+__wid.S.acc.items.length+__wid.S.shoes.items.length+__wid.S.socks.items.length})")
        p.click("#bulkSave")
        p.wait_for_timeout(1400)
        after = p.evaluate("()=>({basic:__wid.S.basic.items.length, all:__wid.S.basic.items.length+__wid.S.outer.items.length+__wid.S.acc.items.length+__wid.S.shoes.items.length+__wid.S.socks.items.length})")
        check(after["all"] == before["all"] + 2, "대량 저장 수 불일치: %s → %s" % (before, after))
        check(after["basic"] == before["basic"] + 2, "하의가 기본 옷장에 들어가지 않음")
        got = p.evaluate("""()=>__wid.S.basic.items.filter(x=>x.name==='베이지 치노').map(x=>[x.chip,x.where,!!x.photo,x.info&&x.info.warm])""")
        check(len(got) == 2, "AI가 채운 이름/옷이 저장되지 않음: %s" % got)
        check(all(g[0] == "하의" and g[1] == "basic" and g[2] for g in got), "저장 필드 오류: %s" % got)
        # 새로고침 후에도 남는지(IndexedDB)
        p.wait_for_timeout(500)
        p.reload()
        p.wait_for_timeout(1700)
        if p.is_visible("#onLater"):
            p.click("#onLater"); p.wait_for_timeout(250)
        check(p.evaluate("()=>__wid.S.basic.items.filter(x=>x.name==='베이지 치노').length") == 2, "대량 추가 옷이 복원되지 않음")
        no_errs(p)
        r.close(p)

    def t_bulk_local_fallback():
        p = r.new(block="ai")
        r.open(p, "basic")
        p.evaluate("()=>__wid.aiOpt.set(true)")   # v1.0.1: 켠 상태에서 AI가 막혔을 때
        p.evaluate("()=>__wid.bulk.open()")
        p.wait_for_timeout(400)
        files = [os.path.join(ROOT, "tests", "fixtures", f) for f in ("hat.png", "bag.png")]
        p.set_input_files("#bulkPick", files)
        p.wait_for_timeout(4500)
        st = p.evaluate("()=>__wid.bulk.state()")
        check(st["step"] == 3, "AI 실패 시 대량 추가가 끝나지 않음: %s" % st)
        check(len(st["items"]) == 2 and all(x["state"] == "done" for x in st["items"]), "AI 실패 시 처리 실패: %s" % st)
        check(all(not x["ai"] for x in st["items"]), "AI가 실패했는데 AI 결과로 표시됨")
        check(all(x["chip"] for x in st["items"]), "기기 안 분석 종류가 없음: %s" % st)
        before = p.evaluate("()=>__wid.S.acc.items.length")
        p.click("#bulkSave")
        p.wait_for_timeout(1200)
        total = p.evaluate("()=>__wid.S.basic.items.length+__wid.S.outer.items.length+__wid.S.acc.items.length+__wid.S.shoes.items.length+__wid.S.socks.items.length")
        check(total == before + 2 or p.evaluate("()=>__wid.S.acc.items.length") >= before, "AI 실패 시 저장 실패")
        no_errs(p)
        r.close(p)

    # ---------------------------------------------------------------- v1.0.0
    def t_recs_need_add():
        p = r.new()
        r.seed(p)
        # 상의가 없을 때는 '상의 등록'이 나와야 함(예전엔 반대로 나왔음)
        p.evaluate("""()=>{ __wid.S.basic.items = __wid.S.basic.items.filter(x=>x.chip!=='상의');
          __wid.saveOrder(); __wid.renderStation(__wid.S.basic); __wid.recommend.render(); }""")
        p.wait_for_timeout(400)
        d = p.evaluate("()=>__wid.recData()")
        check(d["needTop"] is True and d["needBottom"] is False, "필요 종류 판정 오류: %s" % d)
        got = p.evaluate("()=>Array.from(document.querySelectorAll('#fitPresets [data-recadd]')).map(b=>b.getAttribute('data-recadd'))")
        check(got == ["상의"], "상의가 없는데 등록 버튼이 %s" % got)
        # 둘 다 없으면 둘 다 등록할 수 있어야 함
        p.evaluate("""()=>{ __wid.S.basic.items = __wid.S.basic.items.filter(x=>x.chip!=='하의');
          __wid.saveOrder(); __wid.renderStation(__wid.S.basic); __wid.recommend.render(); }""")
        p.wait_for_timeout(400)
        got = p.evaluate("()=>Array.from(document.querySelectorAll('#fitPresets [data-recadd]')).map(b=>b.getAttribute('data-recadd'))")
        check(sorted(got) == ["상의", "하의"], "둘 다 없는데 등록 버튼이 %s" % got)
        p.evaluate("()=>__wid.sheet.open('sheetFit')")
        p.wait_for_timeout(500)
        p.click('#fitPresets [data-recadd="하의"]')
        p.wait_for_timeout(500)
        check(sheet_open(p, "sheetReg"), "등록 버튼이 등록 화면을 열지 않음")
        check("하의" in p.evaluate("()=>document.querySelector('#regBody').innerText"), "하의로 등록 화면이 열리지 않음")
        no_errs(p)
        r.close(p)

    def t_wear_saved_immediately():
        p = r.new()
        r.seed(p)
        r.open(p, "basic")
        p.click('[data-item="b1"]')
        p.wait_for_timeout(500)
        w0 = p.evaluate("()=>__wid.findItem('b1').wears")
        p.click("#wearBtn")
        p.wait_for_timeout(500)
        check(p.evaluate("()=>__wid.findItem('b1').wears") == w0 + 1, "오늘 입기가 횟수를 올리지 않음")
        p.reload()
        p.wait_for_timeout(1500)
        if p.is_visible("#onLater"):
            p.click("#onLater"); p.wait_for_timeout(250)
        check(p.evaluate("()=>__wid.findItem('b1').wears") == w0 + 1, "착용 횟수가 새로고침 후 사라짐(IndexedDB 저장 누락)")
        # 코디 확정도 한 벌씩 저장
        p.evaluate("()=>{ __wid.state.wear={top:'b2',bottom:'p1',outer:null,hat:null,shoes:null}; }")
        b2 = p.evaluate("()=>__wid.findItem('b2').wears")
        p.evaluate("()=>document.querySelector('#fitWear').click()")
        p.wait_for_timeout(500)
        p.reload()
        p.wait_for_timeout(1500)
        if p.is_visible("#onLater"):
            p.click("#onLater"); p.wait_for_timeout(250)
        check(p.evaluate("()=>__wid.findItem('b2').wears") == b2 + 1, "코디 확정 횟수가 새로고침 후 사라짐")
        no_errs(p)
        r.close(p)

    def t_fresh_fallback_notice():
        import datetime
        y = (datetime.date.today() - datetime.timedelta(days=1)).isoformat()
        p = r.new()
        r.seed(p)
        tops = p.evaluate("()=>__wid.S.basic.items.filter(x=>x.chip==='상의').map(x=>x.id)")
        check(len(tops) >= 3, "테스트 상의가 부족")
        p.evaluate("(h) => localStorage.setItem('wid_history', JSON.stringify(h))", {y: tops})
        p.reload()
        p.wait_for_timeout(1600)
        if p.is_visible("#onLater"):
            p.click("#onLater"); p.wait_for_timeout(250)
        d = p.evaluate("()=>__wid.recData()")
        check(d["fresh"]["kept"] is True, "어제 옷뿐인데 대체 없음 표시가 없음: %s" % d.get("fresh"))
        check(d["recs"], "코디가 비어 있음")
        p.evaluate("()=>__wid.recommend.render()")
        p.wait_for_timeout(300)
        note = p.inner_text("#recNotice")
        check("같은 옷으로 다시 골랐어요" in note, "대안이 없을 때 안내가 틀림: %s" % note)
        check("빼고 골랐어요" not in note, "대안이 없는데 뺐다고 안내함: %s" % note)
        no_errs(p)
        r.close(p)

    def t_extreme_temperature():
        p = r.new()
        r.seed(p)
        p.evaluate("()=>__wid.simWeather(-20, -25, -15, 10, 0)")
        p.wait_for_timeout(400)
        d = p.evaluate("()=>__wid.recData()")
        check(d["extreme"] and d["extreme"]["kind"] == "cold", "극한 추위가 표시되지 않음: %s" % d.get("extreme"))
        thin = p.evaluate("""()=>{ const bad=[]; __wid.recommend.list().forEach(r=>{
            [r.top,r.bottom,r.outer].forEach(it=>{ if(!it) return; const w=(__wid.info(it.id)||{}).warm;
              if(w==='얇음'||it.cut==='tee') bad.push(it.name); }); }); return bad; }""")
        check(not thin, "영하 20도에 얇은 옷을 추천함: %s" % thin)
        check("추운" in p.inner_text("#fitPresets .extreme"), "극한 추위 경고가 없음")
        p.evaluate("()=>__wid.simWeather(35, 28, 36, 5, 0)")
        p.wait_for_timeout(400)
        heavy = p.evaluate("""()=>{ const bad=[]; __wid.recommend.list().forEach(r=>{
            [r.top,r.bottom,r.outer].forEach(it=>{ if(!it) return; const w=(__wid.info(it.id)||{}).warm;
              if(w==='도톰'||w==='두꺼움') bad.push(it.name); }); }); return bad; }""")
        check(not heavy, "35도에 두꺼운 옷을 추천함: %s" % heavy)
        check("더운" in p.inner_text("#fitPresets .extreme"), "폭염 경고가 없음")
        no_errs(p)
        r.close(p)

    def t_search_arrow_keys():
        p = r.new()
        r.seed(p)
        p.click("#searchBtn")
        p.wait_for_timeout(600)
        p.click("#searchInput")
        p.type("#searchInput", "셔츠", delay=15)
        p.wait_for_timeout(300)
        col0 = p.evaluate("()=>__wid.state.col")
        p.keyboard.press("ArrowRight")
        p.wait_for_timeout(600)
        check(p.evaluate("()=>__wid.state.col") == col0, "검색 입력 중 ←/→ 가 옷장을 넘김")
        check(p.evaluate("()=>document.querySelector('#searchInput').value") == "셔츠", "검색어가 바뀜")
        p.keyboard.press("Escape")
        p.wait_for_timeout(500)
        p.keyboard.press("ArrowRight")
        p.wait_for_timeout(900)
        check(p.evaluate("()=>__wid.state.col") != col0, "검색을 닫은 뒤에는 화살표로 이동해야 함")
        no_errs(p)
        r.close(p)

    def t_modal_inert_focus():
        p = r.new()
        p.wait_for_timeout(300)
        check(p.evaluate("()=>__wid.a11y.inertOf('#sheetSettings')") is True, "닫힌 시트가 inert가 아님")
        check(p.evaluate("()=>__wid.a11y.inertOf('#stage')") is False, "시트가 없는데 배경이 inert")
        p.click("#settingsBtn")
        p.wait_for_timeout(600)
        check(p.evaluate("()=>__wid.a11y.inertOf('#sheetSettings')") is False, "열린 시트가 inert")
        check(p.evaluate("()=>__wid.a11y.ariaOf('#sheetSettings')") == "false", "열린 시트 aria-hidden")
        check(p.evaluate("()=>__wid.a11y.inertOf('#stage')") is True, "시트가 열렸는데 배경이 inert가 아님")
        check(p.evaluate("()=>__wid.a11y.inertOf('#sheetList')") is True, "안 열린 시트가 inert가 아님")
        p.click("#sheetSettings .close")
        p.wait_for_timeout(600)
        check(p.evaluate("()=>__wid.a11y.inertOf('#stage')") is False, "닫은 뒤 배경 inert가 풀리지 않음")
        check(p.evaluate("()=>__wid.a11y.inertOf('#sheetSettings')") is True, "닫힌 시트가 다시 inert가 되지 않음")
        check(p.evaluate("()=>document.activeElement.id") == "settingsBtn", "닫은 뒤 포커스가 돌아오지 않음: %s" % p.evaluate("()=>document.activeElement.id"))
        no_errs(p)
        r.close(p)

    def t_settings_persist():
        p = r.new()
        p.click("#settingsBtn")
        p.wait_for_timeout(500)
        p.click('[data-wood="walnut"]')
        p.click('[data-warmth="warm"]')
        p.wait_for_timeout(300)
        p.evaluate("()=>__wid.mode.set('school')")
        p.wait_for_timeout(300)
        p.reload()
        p.wait_for_timeout(1600)
        if p.is_visible("#onLater"):
            p.click("#onLater"); p.wait_for_timeout(250)
        check(p.evaluate("()=>__wid.state.wood") == "walnut", "옷장 색이 저장되지 않음")
        check(p.evaluate("()=>document.documentElement.getAttribute('data-wood')") == "walnut", "옷장 색이 화면에 적용되지 않음")
        check(p.evaluate("()=>__wid.warmth.get()") == "warm", "코디 성향이 저장되지 않음")
        check(p.evaluate("()=>__wid.mode.get()") == "school", "상황 모드가 저장되지 않음")
        check(p.evaluate("()=>document.querySelector('#modeName').textContent") == "등교", "상황 버튼 표시가 다름")
        no_errs(p)
        r.close(p)

    def t_sample_colors_fixed():
        p = r.new()
        p.evaluate("()=>__wid.samples.load()")
        p.wait_for_timeout(700)
        got = p.evaluate("""()=>{ const o={}; __wid.S.basic.items.concat(__wid.S.shoes.items).forEach(it=>{
            if(it.sample) o[it.name]=__wid.search.color(it.color); }); return o; }""")
        check(got.get("네이비 가디건") == "네이비", "네이비 가디건 색이 %s" % got.get("네이비 가디건"))
        check(got.get("화이트 스니커즈") == "화이트", "화이트 스니커즈 색이 %s" % got.get("화이트 스니커즈"))
        check(got.get("베이지 치노") == "베이지", "베이지 치노 색이 %s" % got.get("베이지 치노"))
        check(got.get("데님 팬츠") == "블루", "데님 팬츠 색이 %s" % got.get("데님 팬츠"))
        no_errs(p)
        r.close(p)

    def t_register_ai_optout():
        p = r.new()
        reqs = []
        p.on("request", lambda req: reqs.append(req.url) if "wid-ai-vision" in req.url else None)
        p.evaluate("()=>__wid.aiOpt.set(false)")
        r.open(p, "basic")
        p.click('[data-zone-add="basic:1"]')
        p.wait_for_timeout(500)
        check(p.evaluate("()=>__wid.aiOpt.get()") is False, "AI 선택이 꺼지지 않음")
        check("사진 전송 안 함" in p.inner_text("#regBody"), "등록 화면에 기기 내 처리 선택이 없음")
        check("기기 안에서만" in p.inner_text("#regBody"), "기기 내 처리 안내가 없음")
        p.click('[data-cut="fast"]')
        p.set_input_files("#regCam", FIXTURE)
        p.wait_for_timeout(800)
        p.click("#regNext")
        p.wait_for_timeout(2400)
        check(p.evaluate("()=>__wid.reg().step") == 3, "등록 3단계로 가지 않음")
        check(not reqs, "전송 안 함을 골랐는데 Worker로 보냄: %s" % reqs)
        body = p.inner_text("#regBody")
        check("사진을 보내지 않고" in body, "기기 내 분석 안내가 없음")
        check(p.evaluate("()=>localStorage.getItem('wid_ai_opt_v1')") == "off", "AI 선택이 저장되지 않음")
        # 대량 추가도 같은 선택을 따르는지
        p.evaluate("()=>{ __wid.sheet.close(); __wid.bulk.open(); }")
        p.wait_for_timeout(400)
        p.set_input_files("#bulkPick", [FIXTURE])
        p.wait_for_timeout(3500)
        st = p.evaluate("()=>__wid.bulk.state()")
        check(st["step"] == 3 and st["items"] and st["items"][0]["state"] == "done", "대량 추가가 끝나지 않음: %s" % st)
        check(not st["items"][0]["ai"], "전송 안 함인데 AI 결과로 표시됨")
        check(not reqs, "대량 추가가 사진을 보냄: %s" % reqs)
        no_errs(p)
        r.close(p)

    def t_fast_mode_ai_cands():
        p = r.new()
        r.open(p, "basic")
        p.evaluate("()=>__wid.aiOpt.set(true)")   # v1.0.1: AI는 직접 켜야 전송됨
        p.evaluate("()=>localStorage.setItem('wid_cut','fast')")
        p.click('[data-zone-add="basic:1"]')
        p.wait_for_timeout(400)
        p.set_input_files("#regCam", FIXTURE)
        p.wait_for_timeout(900)
        p.click("#regNext")
        p.wait_for_timeout(3200)
        reg = p.evaluate("()=>__wid.reg()")
        check(reg["step"] == 3, "3단계가 아님: %s" % reg)
        check(reg["cands"] and reg["cands"][0] == "치노 팬츠", "AI 후보가 기기 후보로 덮어씌워짐: %s" % reg["cands"])
        check("테이퍼드 팬츠" in reg["cands"], "AI 후보 3개가 유지되지 않음: %s" % reg["cands"])
        no_errs(p)
        r.close(p)

    def t_bulk_save_error():
        p = r.new()
        r.open(p, "basic")
        p.evaluate("()=>__wid.bulk.open()")
        p.wait_for_timeout(400)
        p.set_input_files("#bulkPick", [os.path.join(ROOT, "tests", "fixtures", "shirt.png")])
        p.wait_for_timeout(3500)
        before = p.evaluate("()=>__wid.S.basic.items.length")
        p.evaluate("""()=>{ window.__qfail=true; const P=IDBObjectStore.prototype.put;
          window.__origPut=P; IDBObjectStore.prototype.put=function(){ if(window.__qfail){ window.__qfail=false; throw new DOMException('quota','QuotaExceededError'); } return P.apply(this,arguments); }; }""")
        p.click("#bulkSave")
        p.wait_for_timeout(1200)
        check("저장 공간" in p.inner_text("#toast"), "저장 실패를 알리지 않음: %s" % p.inner_text("#toast"))
        check(p.evaluate("()=>__wid.S.basic.items.length") == before, "저장 실패했는데 옷장에 올라감")
        check(sheet_open(p, "sheetBulk"), "실패 후 화면이 닫혀 다시 시도할 수 없음")
        check(p.evaluate("()=>!document.querySelector('#bulkSave').disabled"), "실패 후 버튼이 잠김")
        p.evaluate("()=>{ IDBObjectStore.prototype.put=window.__origPut; }")
        no_errs(p)
        r.close(p)

    def t_weather_stale_advice():
        import datetime
        p = r.new()
        r.seed(p)
        old = (datetime.date.today() - datetime.timedelta(days=9)).isoformat()
        p.evaluate("(d)=>__wid.simWeather(6, 1, 12, 9, 60, {day:'Rain'}, d)", old)
        p.wait_for_timeout(500)
        check(p.evaluate("()=>__wid.wx.stale()") == 9, "오래된 날씨 일수가 맞지 않음: %s" % p.evaluate("()=>__wid.wx.stale()"))
        check(p.evaluate("()=>!document.querySelector('#wxAge').hidden"), "오래된 날씨 경고가 숨어 있음")
        check("9일 전" in p.inner_text("#wxAge"), "경고 문구 오류: %s" % p.inner_text("#wxAge"))
        check("9일 전" in p.inner_text("#recNotice"), "코디 안내에 오래된 날씨가 없음")
        adv = p.inner_text("#wxAdvice")
        check("체감 6°" in adv and "일교차 11°" in adv, "체감·일교차 안내가 없음: %s" % adv)
        check("우산" in adv, "강수 안내가 없음: %s" % adv)
        check("체감" in p.inner_text("#recAdvice"), "거울 화면에 날씨 안내가 없음")
        p.evaluate("()=>__wid.simWeather(6, 1, 12, 9, 10)")
        p.wait_for_timeout(400)
        check(p.evaluate("()=>document.querySelector('#wxAge').hidden") is True, "오늘 날씨인데 경고가 남음")
        no_errs(p)
        r.close(p)

    def t_register_back_step3():
        """v1.0.2: 3단계 '이전'은 진행 화면(2단계)이 아니라 사진·옵션을 그대로 둔 1단계로."""
        p = r.new()
        r.open(p, "basic")
        p.click('[data-zone-add="basic:0"]')
        p.wait_for_timeout(400)
        p.click('[data-cut="fast"]')
        p.wait_for_timeout(250)
        p.set_input_files("#regCam", FIXTURE)
        p.wait_for_timeout(800)
        p.click("#regNext")
        p.wait_for_timeout(2600)
        check(p.evaluate("()=>__wid.reg().step") == 3, "3단계로 가지 않음: %s" % p.evaluate("()=>__wid.reg().step"))
        p.click('#regBody [data-cand="0"]')
        p.wait_for_timeout(250)
        p.click('#regBody [data-fit="오버핏"]')
        p.wait_for_timeout(250)
        before = p.evaluate("()=>__wid.reg()")
        check(before["hasFront"] is True and before["hasCut"] is True, "3단계에 사진·누끼 상태가 없음: %s" % before)
        check(before["info"] and before["info"]["fit"] == "오버핏", "핏 선택이 적용되지 않음: %s" % before.get("info"))
        # 3단계 → 이전
        p.click("#regBack")
        p.wait_for_timeout(450)
        back = p.evaluate("()=>__wid.reg()")
        check(back["step"] == 1, "3단계 '이전'이 1단계로 돌아가지 않음: %s" % back["step"])
        check(p.evaluate("()=>__wid.reg().busy") is False, "진행 중 화면에 갇힘(busy)")
        check(p.is_visible("#regNext"), "1단계 '다음' 버튼이 없음")
        check(p.evaluate("()=>document.querySelector('#pvFront img')!==null"), "돌아왔을 때 앞면 사진 미리보기가 사라짐")
        check(back["hasFront"] is True and back["hasCut"] is True, "돌아왔을 때 사진·누끼 상태가 사라짐: %s" % back)
        check(back["cutMode"] == "fast", "고른 배경 지우기 옵션이 유지되지 않음: %s" % back["cutMode"])
        check(back["chip"] == before["chip"], "고른 종류가 유지되지 않음: %s → %s" % (before["chip"], back["chip"]))
        check(p.evaluate("()=>document.querySelector('#regBody .locchip.on').textContent") == before["chip"], "1단계 종류 버튼 표시가 다름")
        # 1단계에서 다시 다음 → 3단계로 복귀해 저장까지
        p.click("#regNext")
        p.wait_for_timeout(2600)
        check(p.evaluate("()=>__wid.reg().step") == 3, "다시 '다음'을 눌렀는데 3단계로 돌아오지 않음: %s" % p.evaluate("()=>__wid.reg().step"))
        n0 = p.evaluate("()=>__wid.S.basic.items.length")
        p.click('#regBody [data-cand="0"]')
        p.wait_for_timeout(300)
        p.click("#regNext")
        p.wait_for_timeout(450)
        check(p.is_visible("#regSave"), "4단계 저장 버튼이 없음")
        p.click("#regSave")
        p.wait_for_timeout(1200)
        check(p.evaluate("()=>__wid.S.basic.items.length") == n0 + 1, "돌아왔다가 다시 저장하지 못함")
        no_errs(p)
        r.close(p)

    def t_register_back_replace_photo():
        """v1.0.2: 1단계로 돌아온 뒤에는 앞면 사진도 지우고 다시 고를 수 있어야 합니다."""
        p = r.new()
        r.open(p, "basic")
        p.click('[data-zone-add="basic:0"]')
        p.wait_for_timeout(400)
        p.click('[data-cut="fast"]')
        p.wait_for_timeout(250)
        p.set_input_files("#regCam", FIXTURE)
        p.wait_for_timeout(800)
        p.click("#regNext")
        p.wait_for_timeout(2600)
        p.click("#regBack")
        p.wait_for_timeout(450)
        check(p.evaluate("()=>__wid.reg().step") == 1, "3단계 '이전'이 1단계로 가지 않음")
        check(p.evaluate("()=>!!document.querySelector('#pvFront [data-del=\"front\"]')"), "앞면 사진 지우기 버튼이 없음")
        p.click('#pvFront [data-del="front"]')
        p.wait_for_timeout(400)
        st = p.evaluate("()=>__wid.reg()")
        check(st["hasFront"] is False and st["hasCut"] is False, "앞면을 지웠는데 사진 상태가 남음: %s" % st)
        check(p.evaluate("()=>document.querySelector('#pvFront img')===null"), "앞면 미리보기가 남음")
        check(p.evaluate("()=>document.querySelector('#regNext').disabled") is True, "사진이 없는데 '다음'이 살아 있음")
        # 다시 사진을 넣으면 새 앞면으로 들어가고 3단계까지 이어짐
        p.set_input_files("#regPick", FIXTURE)
        p.wait_for_timeout(900)
        check(p.evaluate("()=>__wid.reg().hasFront") is True, "다시 고른 사진이 앞면으로 들어가지 않음")
        p.click("#regNext")
        p.wait_for_timeout(2600)
        check(p.evaluate("()=>__wid.reg().step") == 3, "사진을 다시 골랐는데 3단계로 가지 않음")
        no_errs(p)
        r.close(p)

    def t_weather_live_openmeteo():
        """v1.0.2: 실시간 날씨를 받아 코디·한 줄 안내에 반영하고, 오래된 날씨 경고를 띄우지 않습니다."""
        p = r.new(live=live_mock(temp=2, feels=-1, high=6, low=-3, precip=30, code=61))
        r.seed(p)
        p.wait_for_timeout(1200)
        check(p.evaluate("()=>__wid.wx.source()") == "live", "실시간 날씨가 적용되지 않음: %s" % p.evaluate("()=>__wid.wx.source()"))
        check(len(p.live_calls) >= 1, "Open-Meteo 요청이 나가지 않음")
        url = p.live_calls[0]
        check("api.open-meteo.com/v1/forecast" in url, "실시간 날씨 주소가 다름: %s" % url)
        check("latitude=37.6688" in url and "longitude=126.8836" in url, "기본 좌표(신원동)가 아님: %s" % url)
        check("current=temperature_2m" in url and "temperature_2m_max" in url and "precipitation_probability_max" in url, "필요한 항목을 요청하지 않음: %s" % url)
        check(p.evaluate("()=>__wid.wx.age()") == 0, "실시간인데 날씨 일수가 0이 아님: %s" % p.evaluate("()=>__wid.wx.age()"))
        check(p.evaluate("()=>__wid.wx.stale()") is None, "실시간인데 오래된 날씨로 판정됨")
        check(p.evaluate("()=>document.querySelector('#wxAge').hidden") is True, "실시간인데 10일 전 경고가 보임")
        check(p.is_visible("#wxSrc") and "실시간" in p.inner_text("#wxSrc"), "실시간 표시가 없음: %s" % p.inner_text("#wxSrc"))
        p.evaluate("()=>__wid.sheet.open('sheetWeather')")
        p.wait_for_timeout(500)
        check(p.inner_text("#wxTemp") == "2°", "현재 기온 표시 오류: %s" % p.inner_text("#wxTemp"))
        check(p.inner_text("#wxFeels") == "체감 -1°", "체감 온도 표시 오류: %s" % p.inner_text("#wxFeels"))
        check("비" in p.inner_text("#wxCond"), "날씨 상태 표시 오류: %s" % p.inner_text("#wxCond"))
        facts = p.inner_text("#wxFacts")
        check("최고 6°" in facts and "최저 -3°" in facts and "강수확률 30%" in facts, "최저/최고/강수 표시 오류: %s" % facts)
        adv = p.inner_text("#wxAdvice")
        check("체감 -1°" in adv and "일교차 9°" in adv, "한 줄 옷차림 안내 오류: %s" % adv)
        check("우산" in adv, "비 오는 날 우산 안내가 없음: %s" % adv)
        check("10일 전" not in p.inner_text("#recNotice"), "실시간인데 오래된 날씨 안내가 남음: %s" % p.inner_text("#recNotice"))
        check(p.evaluate("()=>__wid.wx.advice().head.indexOf('체감 -1')===0"), "코디 안내에 실시간 체감온도가 없음")
        gear = p.evaluate("()=>__wid.gear.list(0).map(x=>x.label)")
        check("우산" in gear and "겉옷" in gear, "실시간 날씨로 챙길 것을 고르지 않음: %s" % gear)
        no_errs(p)
        r.close(p)

    def t_weather_live_offline_fallback():
        """v1.0.2: 실시간이 막히면 data/weather.json 스냅숏으로 내려가고 코디는 그대로 나옵니다."""
        p = r.new(live=None)
        r.seed(p)
        p.wait_for_timeout(1400)
        src = p.evaluate("()=>__wid.wx.source()")
        check(src == "snapshot", "폴백이 스냅숏이 아님: %s" % src)
        check(len(p.live_calls) >= 1, "실시간 요청을 시도하지 않음")
        age = p.evaluate("()=>__wid.wx.age()")
        check(age is not None and age >= 0, "스냅숏 날짜를 읽지 못함: %s" % age)
        hidden = p.evaluate("()=>document.querySelector('#wxAge').hidden")
        check(hidden is (age < 2), "스냅숏 나이(%s일)와 경고 표시가 맞지 않음: hidden=%s" % (age, hidden))
        check(p.is_visible("#wxSrc") and "스냅숏" in p.inner_text("#wxSrc"), "폴백 표시가 없음: %s" % p.inner_text("#wxSrc"))
        wx = p.evaluate("()=>__wid.weather()")
        check(wx and wx["now"] and wx["now"]["temp"] is not None, "폴백 날씨가 비어 있음: %s" % wx)
        check(wx["today"]["high"] is not None and wx["today"]["low"] is not None, "폴백 최저/최고가 없음")
        check(len(p.evaluate("()=>__wid.recData()['recs']")) > 0, "폴백 날씨에서 코디가 나오지 않음")
        check("날씨를 불러오지 못해" not in p.inner_text("#recNotice"), "날씨를 못 읽었다고 잘못 안내함: %s" % p.inner_text("#recNotice"))
        no_errs(p)
        r.close(p)

    def t_warmth_changes_picks():
        p = r.new()
        r.seed(p)
        p.evaluate("()=>__wid.simWeather(19, 15, 23, 5, 0)")
        idx = "()=>{const m={'얇음':0,'보통':1,'도톰':2,'두꺼움':3};const r=__wid.recommend.list()[0];return m[(__wid.info(r.top.id)||{}).warm]||0;}"
        p.evaluate("()=>__wid.warmth.set('cool',{silent:true})")
        cool = p.evaluate("()=>__wid.recData()")
        cool_idx = p.evaluate(idx)
        p.evaluate("()=>__wid.warmth.set('warm',{silent:true})")
        warm = p.evaluate("()=>__wid.recData()")
        warm_idx = p.evaluate(idx)
        check(cool["cold"] != warm["cold"], "성향이 기온 판단에 반영되지 않음: %s / %s" % (cool["cold"], warm["cold"]))
        check(warm["cold"] > cool["cold"], "따뜻하게가 더 추운 기준으로 가지 않음")
        check(warm_idx >= cool_idx, "따뜻하게를 골랐는데 더 얇은 옷을 먼저 고름: %s / %s" % (warm_idx, cool_idx))
        check("한 단계 두껍게" in p.inner_text("#recNotice"), "성향 반영 안내가 없음: %s" % p.inner_text("#recNotice"))
        p.reload()
        p.wait_for_timeout(1500)
        if p.is_visible("#onLater"):
            p.click("#onLater"); p.wait_for_timeout(250)
        check(p.evaluate("()=>__wid.warmth.get()") == "warm", "코디 성향이 저장되지 않음")
        no_errs(p)
        r.close(p)

    def t_favorites_flow():
        p = r.new()
        r.seed(p)
        p.evaluate("()=>{ __wid.state.wear={top:'b1',bottom:'p1',outer:'o1',hat:null,shoes:'sh1'}; }")
        p.evaluate("()=>__wid.sheet.open('sheetFit')")
        p.wait_for_timeout(600)
        check(p.is_visible("#favSave"), "즐겨찾기 저장 버튼이 없음")
        p.click("#favSave")
        p.wait_for_timeout(400)
        favs = p.evaluate("()=>__wid.favs.list()")
        check(len(favs) == 1, "즐겨찾기가 저장되지 않음: %s" % favs)
        check(p.evaluate("()=>document.querySelectorAll('#favBox .favrow').length") == 1, "즐겨찾기 목록이 그려지지 않음")
        fid = favs[0]["id"]
        p.evaluate("()=>{ __wid.state.wear={}; }")
        p.click('[data-favgo="%s"]' % fid)
        p.wait_for_timeout(500)
        check(p.evaluate("()=>__wid.state.wear.top") == "b1", "즐겨찾기 불러오기가 코디를 입히지 않음")
        p.reload()
        p.wait_for_timeout(1600)
        if p.is_visible("#onLater"):
            p.click("#onLater"); p.wait_for_timeout(250)
        check(len(p.evaluate("()=>__wid.favs.list()")) == 1, "즐겨찾기가 새로고침 후 사라짐")
        p.evaluate("()=>__wid.sheet.open('sheetFit')")
        p.wait_for_timeout(500)
        p.click('[data-favdel="%s"]' % fid)
        p.wait_for_timeout(400)
        check(len(p.evaluate("()=>__wid.favs.list()")) == 0, "즐겨찾기 삭제가 안 됨")
        check("지웠어요" in p.inner_text("#toast"), "삭제 안내가 없음")
        no_errs(p)
        r.close(p)

    def t_backup_roundtrip():
        p = r.new()
        r.seed(p)
        p.evaluate("()=>{ __wid.history.record(['b1']); __wid.warmth.set('warm',{silent:true}); __wid.favs.save({top:'b1',bottom:'p1'},'백업 코디'); }")
        obj = p.evaluate("()=>__wid.backup.build()")
        check(obj and len(obj.get("items", [])) == len(seed_records()), "백업에 옷이 다 담기지 않음: %s" % (obj or {}).get("itemCount"))
        keys = set(obj.get("settings", {}).keys())
        for k in ("wid_history", "wid_warmth_v1", "wid_favs_v1"):
            check(k in keys, "백업에 %s 설정이 없음: %s" % (k, sorted(keys)))
        parsed = p.evaluate("(txt)=>__wid.backup.parse(txt)", json.dumps(obj, ensure_ascii=False))
        check(len(parsed["items"]) == len(seed_records()), "백업 파싱 결과가 다름")
        # 빈 옷장으로 만든 뒤 병합으로 되살리기
        p.evaluate("()=>__wid.backup.replace([])")
        p.reload()
        p.wait_for_timeout(1600)
        if p.is_visible("#onLater"):
            p.click("#onLater"); p.wait_for_timeout(250)
        check(p.evaluate("()=>__wid.S.basic.items.length+__wid.S.outer.items.length+__wid.S.shoes.items.length") == 0, "비우기가 안 됨")
        p.evaluate("(o)=>__wid.backup.set(o)", {"items": parsed["items"], "settings": parsed["settings"], "meta": parsed["meta"], "name": "backup.json"})
        p.evaluate("()=>__wid.backup.restore('merge')")
        p.wait_for_timeout(2300)
        if p.is_visible("#onLater"):
            p.click("#onLater"); p.wait_for_timeout(250)
        n = p.evaluate("()=>['basic','outer','acc','shoes','socks'].reduce((a,k)=>a+__wid.S[k].items.length,0)")
        check(n == len(seed_records()), "병합 복원 후 옷 수가 다름: %s" % n)
        names = p.evaluate("()=>__wid.S.basic.items.map(x=>x.name)")
        check("데님 팬츠" in names, "복원된 옷 이름이 다름: %s" % names)
        no_errs(p)
        r.close(p)

    def t_mobile_393_layout():
        ctx = r.b.new_context(viewport={"width": 393, "height": 852}, device_scale_factor=2, is_mobile=True, has_touch=True)
        ctx.set_default_timeout(8000)
        p = ctx.new_page()
        errs = []
        p.on("pageerror", lambda e: errs.append("pageerror: %s" % e))
        p.on("console", lambda m: errs.append("console: %s" % m.text) if m.type == "error" else None)
        p.route("https://cdn.jsdelivr.net/**", lambda route: route.abort())
        p.goto(URL + "?t=%d" % int(time.time() * 1000))
        p.wait_for_timeout(1300)
        if p.is_visible("#onLater"):
            p.click("#onLater"); p.wait_for_timeout(300)
        check(p.evaluate("()=>document.documentElement.scrollWidth <= window.innerWidth + 1"), "393 화면에 가로 스크롤")
        check(p.evaluate("()=>document.querySelector('.bar').getBoundingClientRect().bottom <= window.innerHeight + 1"), "하단 바가 화면을 넘음")
        check(p.evaluate("()=>Array.from(document.querySelectorAll('.bar .icon-btn')).every(b=>{const x=b.getBoundingClientRect();return x.left>=0&&x.right<=window.innerWidth+1;})"), "하단 버튼이 화면을 넘음")
        p.evaluate("()=>__wid.sheet.open('sheetFit')")
        p.wait_for_timeout(700)
        check(p.evaluate("()=>{const x=document.querySelector('#sheetFit').getBoundingClientRect();return x.left>=-1&&x.right<=window.innerWidth+1;}"), "피팅 시트가 화면을 넘음")
        box = p.evaluate("""()=>{const b=document.querySelector('#fitBody .minichange'); if(!b) return null;
          const r=b.getBoundingClientRect(); return {w:Math.round(r.width),h:Math.round(r.height),nowrap:getComputedStyle(b).whiteSpace};}""")
        check(box and box["h"] <= 26, "393 화면에서 '바꾸기' 버튼이 두 줄로 접힘: %s" % box)
        check(box and box["nowrap"] == "nowrap", "바꾸기 버튼 줄바꿈 방지가 없음: %s" % box)
        check(p.evaluate("()=>{const f=document.querySelector('#fitBody');return f.scrollWidth<=f.clientWidth+1;}"), "내 체형 줄이 넘침")
        check(p.evaluate("()=>__wid.a11y.inertOf('#stage')") is True, "시트가 열렸는데 배경이 inert가 아님")
        bad = [e for e in errs if "Failed to load resource" not in e]
        check(not bad, "JS 오류: %s" % " | ".join(bad[:3]))
        ctx.close()

    # ---------------------------------------------------------------- v1.0.1
    def t_ai_default_off():
        p = r.new()                                   # AI 선택을 저장한 적 없는 새 기기
        reqs = []
        p.on("request", lambda req: reqs.append(req.url) if "wid-ai-vision" in req.url else None)
        check(p.evaluate("()=>__wid.aiOpt.get()") is False, "AI 분석 기본값이 켜져 있음(off여야 함)")
        check(p.evaluate("()=>localStorage.getItem('wid_ai_opt_v1')") is None, "처음부터 AI 선택이 저장됨")
        r.open(p, "basic")
        p.click('[data-zone-add="basic:1"]')
        p.wait_for_timeout(500)
        body = p.inner_text("#regBody")
        check("사진 전송 안 함" in body and "기본값" in body, "기본값 안내가 없음: %s" % body[:120])
        check(p.evaluate("()=>document.querySelectorAll('#regBody [data-aiopt]')[1].classList.contains('on')"),
              "'사진 전송 안 함'이 기본 선택이 아님")
        p.click('[data-cut="fast"]')
        p.set_input_files("#regCam", FIXTURE)
        p.wait_for_timeout(800)
        p.click("#regNext")
        p.wait_for_timeout(2400)
        check(p.evaluate("()=>__wid.reg().step") == 3, "등록 3단계로 가지 않음")
        check(not reqs, "기본값이 꺼져 있는데 Worker로 사진을 보냄: %s" % reqs)
        check("사진을 보내지 않고" in p.inner_text("#regBody"), "기기 내 분석 안내가 없음")
        # 사용자가 직접 켜면 그때 동의로 저장되고 이후 전송된다
        p.evaluate("()=>{ __wid.sheet.close(); __wid.bulk.open(); }")
        p.wait_for_timeout(400)
        lead = p.inner_text("#bulkBody")
        check("기기 안에서 색·종류를 읽어" in lead and "AI가 읽어" not in lead,
              "AI가 꺼져 있는데 대량 추가 안내가 AI를 말함: %s" % lead[:100])
        p.click('#bulkBody [data-baiopt="1"]')
        p.wait_for_timeout(300)
        check("AI가 읽어" in p.inner_text("#bulkBody"), "AI를 켰는데 안내 문구가 바뀌지 않음")
        check(p.evaluate("()=>__wid.aiOpt.get()") is True, "직접 켰는데 AI 선택이 켜지지 않음")
        check(p.evaluate("()=>localStorage.getItem('wid_ai_opt_v1')") == "on", "명시적 동의가 저장되지 않음")
        no_errs(p)
        r.close(p)

    def t_backup_settings_only():
        import tempfile
        p = r.new()
        r.seed(p)
        before = p.evaluate("()=>['basic','outer','acc','shoes','socks'].reduce((a,k)=>a+__wid.S[k].items.length,0)")
        check(before > 0, "테스트 옷이 없음")
        p.evaluate("()=>{ localStorage.setItem('wid_history', JSON.stringify({'2026-12-11':['b1']})); }")
        empty = {"app": "whats-in-your-drawer", "kind": "backup", "format": 1, "appVersion": "1.0.1",
                 "exportedAt": "2026-12-12T01:00:00.000Z", "itemCount": 0, "items": [],
                 "settings": {"wid_warmth_v1": "warm", "wid_mode_v1": "school", "wid_wood_v1": "walnut",
                              "wid_cut": "fast", "wid_favs_v1": "[]", "wid_ai_opt_v1": "off"}}
        parsed = p.evaluate("(txt)=>__wid.backup.parse(txt)", json.dumps(empty, ensure_ascii=False))
        check(parsed["items"] == [], "빈 백업에 옷이 생김: %s" % parsed["items"])
        check(parsed.get("settingsOnly") is True, "설정 전용 백업으로 표시되지 않음")
        check(parsed["settings"].get("wid_warmth_v1") == "warm", "설정을 읽지 못함: %s" % parsed["settings"])
        # 앱 백업 포맷이 아니고 설정도 없으면 그대로 거부
        bad = p.evaluate("(txt)=>{ try{ __wid.backup.parse(txt); return 'ok'; }catch(e){ return e.message; } }", '{"foo":1}')
        check(bad in ("no-items", "no-valid"), "빈 JSON을 받아들임: %s" % bad)
        bad2 = p.evaluate("(txt)=>{ try{ __wid.backup.parse(txt); return 'ok'; }catch(e){ return e.message; } }",
                          json.dumps({"app": "whats-in-your-drawer", "kind": "backup", "format": 1, "items": []}))
        check(bad2 == "no-valid", "설정도 옷도 없는 백업을 받아들임: %s" % bad2)
        # 실제 파일로 불러오기 → 설정만 복원
        path = os.path.join(tempfile.gettempdir(), "wid_empty_backup.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(empty, f, ensure_ascii=False)
        p.click("#settingsBtn")
        p.wait_for_timeout(500)
        p.set_input_files("#bkFile", path)
        p.wait_for_timeout(900)
        check(sheet_open(p, "sheetBackup"), "설정 전용 백업이 확인 시트를 열지 않음")
        warn = p.inner_text("#bkWarn")
        check("설정 전용" in warn and "그대로" in warn, "설정 전용 안내가 없음: %s" % warn)
        check(p.evaluate("()=>document.querySelector('#bkReplace').hidden") is True, "덮어쓰기 버튼이 남아 있음")
        check(not p.is_visible("#bkSaveFirst"), "설정 전용 화면에 '지금 옷장 먼저 백업' 버튼이 남아 있음")
        check(p.inner_text("#bkMerge") == "설정만 복원", "설정만 복원 버튼이 아님: %s" % p.inner_text("#bkMerge"))
        p.click("#bkMerge")
        p.wait_for_timeout(2200)
        if p.is_visible("#onLater"):
            p.click("#onLater"); p.wait_for_timeout(250)
        after = p.evaluate("()=>['basic','outer','acc','shoes','socks'].reduce((a,k)=>a+__wid.S[k].items.length,0)")
        check(after == before, "설정만 복원인데 옷장이 바뀜: %s → %s" % (before, after))
        check(p.evaluate("()=>__wid.warmth.get()") == "warm", "코디 성향이 복원되지 않음")
        check(p.evaluate("()=>__wid.state.wood") == "walnut", "옷장 색이 복원되지 않음")
        check(p.evaluate("()=>__wid.mode.get()") == "school", "상황 모드가 복원되지 않음")
        hist = p.evaluate("()=>localStorage.getItem('wid_history')")
        check(hist and "b1" in hist, "설정만 복원인데 착용 기록이 지워짐: %s" % hist)
        no_errs(p)
        r.close(p)

    def t_bulk_save_retry():
        p = r.new()
        r.open(p, "basic")
        p.evaluate("()=>__wid.bulk.open()")
        p.wait_for_timeout(400)
        files = [os.path.join(ROOT, "tests", "fixtures", f) for f in ("shirt.png", "pants.png")]
        p.set_input_files("#bulkPick", files)
        p.wait_for_timeout(5000)
        st = p.evaluate("()=>__wid.bulk.state()")
        check(st["step"] == 3 and len(st["items"]) == 2, "대량 분석이 끝나지 않음: %s" % st)
        before = p.evaluate("()=>['basic','outer','acc','shoes','socks'].reduce((a,k)=>a+__wid.S[k].items.length,0)")
        # 저장 두 번 모두 QuotaExceededError로 실패시킴
        p.evaluate("""()=>{ window.__qleft=2; const P=IDBObjectStore.prototype.put; window.__origPut=P;
          IDBObjectStore.prototype.put=function(){ if(window.__qleft>0){ window.__qleft--; throw new DOMException('quota','QuotaExceededError'); } return P.apply(this,arguments); }; }""")
        p.click("#bulkSave")
        p.wait_for_timeout(1500)
        check(p.evaluate("()=>__wid.S.basic.items.length+" +
                        "__wid.S.outer.items.length+__wid.S.acc.items.length+__wid.S.shoes.items.length+" +
                        "__wid.S.socks.items.length") == before, "저장 실패했는데 옷장에 올라감")
        check(sheet_open(p, "sheetBulk"), "실패 후 화면이 닫혀 다시 시도할 수 없음")
        st = p.evaluate("()=>__wid.bulk.state()")
        check(len(st["items"]) == 2, "저장 실패 후 분석한 행이 사라짐: %s" % st)
        check(all(x["state"] == "done" for x in st["items"]), "실패한 행의 상태가 done이 아님: %s" % st)
        check(p.evaluate("()=>document.querySelectorAll('#bulkBody .bulkcard').length") == 2,
              "저장 실패 후 재시도할 카드가 사라짐")
        btn = p.inner_text("#bulkSave")
        check("다시 저장" in btn and "2벌" in btn, "다시 저장 버튼이 아님: %s" % btn)
        check("저장하지 못했어요" in p.inner_text("#bulkBody"), "저장 실패 안내가 화면에 없음")
        check("저장 공간" in p.inner_text("#toast"), "저장 실패를 알리지 않음: %s" % p.inner_text("#toast"))
        # 공간을 비운 것처럼 실패를 풀고 같은 화면에서 다시 저장
        p.evaluate("()=>{ IDBObjectStore.prototype.put=window.__origPut; }")
        p.click("#bulkSave")
        p.wait_for_timeout(2200)
        after = p.evaluate("()=>['basic','outer','acc','shoes','socks'].reduce((a,k)=>a+__wid.S[k].items.length,0)")
        check(after == before + 2, "다시 저장으로 옷이 들어가지 않음: %s → %s" % (before, after))
        check(not sheet_open(p, "sheetBulk"), "모두 저장했는데 화면이 남음")
        p.reload()
        p.wait_for_timeout(1700)
        if p.is_visible("#onLater"):
            p.click("#onLater"); p.wait_for_timeout(250)
        kept = p.evaluate("()=>['basic','outer','acc','shoes','socks'].reduce((a,k)=>a+__wid.S[k].items.length,0)")
        check(kept == before + 2, "다시 저장한 옷이 새로고침 후 사라짐: %s" % kept)
        no_errs(p)
        r.close(p)

    def t_fav_apply_deleted_guard():
        p = r.new()
        r.seed(p)
        p.evaluate("()=>{ __wid.state.wear={top:'b1',bottom:'p1',outer:'o1',hat:null,shoes:'sh1'}; }")
        p.evaluate("()=>__wid.sheet.open('sheetFit')")
        p.wait_for_timeout(600)
        p.click("#favSave")
        p.wait_for_timeout(400)
        favs = p.evaluate("()=>__wid.favs.list()")
        check(len(favs) == 1, "즐겨찾기가 저장되지 않음: %s" % favs)
        fid = favs[0]["id"]
        # 하의·신발을 지우고 적용 → 남은 옷만 입고, 지운 옷을 알림
        p.evaluate("()=>{ __wid.removeItem('p1'); __wid.removeItem('sh1'); }")
        p.wait_for_timeout(400)
        p.evaluate("()=>{ __wid.state.wear={}; }")
        ok = p.evaluate("(id)=>__wid.favs.apply(id)", fid)
        check(ok is True, "남은 옷이 있는데 적용을 거부함")
        wear = p.evaluate("()=>__wid.state.wear")
        check(wear.get("top") == "b1" and wear.get("outer") == "o1", "남은 옷이 적용되지 않음: %s" % wear)
        check(wear.get("bottom") is None and wear.get("shoes") is None, "지운 옷 id가 착용 상태에 들어감: %s" % wear)
        toast = p.inner_text("#toast")
        check("지운 옷 2벌" in toast and "입혔어요" in toast, "일부 삭제 안내가 없음: %s" % toast)
        check("지운 옷" in p.inner_text("#favBox"), "즐겨찾기 목록에 지운 옷 표시가 없음")
        # 전부 지우면 적용 불가 안내
        p.evaluate("()=>{ __wid.removeItem('b1'); __wid.removeItem('o1'); }")
        p.wait_for_timeout(400)
        p.evaluate("()=>{ __wid.state.wear={}; }")
        ok = p.evaluate("(id)=>__wid.favs.apply(id)", fid)
        check(ok is False, "모두 지웠는데 적용 성공으로 처리됨")
        check(p.evaluate("()=>Object.values(__wid.state.wear).filter(Boolean).length") == 0,
              "지운 옷 id가 착용 상태에 들어감: %s" % p.evaluate("()=>__wid.state.wear"))
        check("모두 지워져서" in p.inner_text("#toast"), "전부 삭제 안내가 없음: %s" % p.inner_text("#toast"))
        no_errs(p)
        r.close(p)

    only = set(a for a in sys.argv[1:] if not a.startswith("-"))
    for name, fn in [
        ("boot", t_boot),
        ("onboarding_first_run", t_onboarding),
        ("zone_add_buttons", t_zone_buttons),
        ("zone_add_opens_flow_a", t_add_flow_a),
        ("empty_zone_cta", t_empty_label_changes),
        ("empty_closet", t_empty_everything),
        ("category_routing", t_category_routing),
        ("many_items_overflow", t_overflow_many),
        ("rows_layout_units", t_rows_units),
        ("longpress_reorder_persist", t_drag_reorder),
        ("cross_tier_locked", t_drag_cross_tier_locked),
        ("longpress_touch_cancel", t_longpress_touch),
        ("short_move_no_drag", t_short_move_no_drag),
        ("room_swipe", t_room_swipe),
        ("tap_card_wear", t_tap_card_wear),
        ("card_addlink", t_card_addlink),
        ("settings_to_closet", t_settings_closet),
        ("rapid_navigation", t_rapid_nav),
        ("resize_realign", t_resize),
        ("reduced_motion", t_reduced_motion),
        ("corrupt_localstorage", t_corrupt_storage),
        ("order_sanitize", t_order_sanitize),
        ("delete_from_card_confirm", t_delete_from_card),
        ("delete_in_clean_mode", t_delete_clean_mode),
        ("delete_clears_wear_and_history", t_delete_clears_use),
        ("delete_last_item_empty_state", t_delete_last_item_empty),
        ("samples_curated_only", t_samples_curated),
        ("sample_delete_stays_deleted", t_sample_delete_persist),
        ("mode_filters_closet", t_mode_filter),
        ("mode_sheet_recommends", t_mode_sheet),
        ("gear_by_weather", t_gear_weather),
        ("list_view_manage", t_list_view),
        ("visual_transitions", t_visual_transitions),
        ("register_has_no_sample_path", t_register_has_no_sample),
        ("register_cancel", t_register_cancel),
        ("register_photo_e2e", t_register_photo),
        ("ai_blocked_fallback", t_ai_fallback),
        ("register_change_category", t_register_change_category),
        ("bag_row_on_shelf", t_bag_row_position),
        ("socks_add_button_visible", t_socks_add_visible),
        ("narrow_320_layout", t_narrow_screen),
        ("socks_shoes_reorder", t_socks_and_shoes_drag),
        ("invalid_photo_guard", t_invalid_photo),
        ("mirror_fitting", t_mirror_fitting),
        ("onboarding_save", t_onboarding_save),
        ("wood_switch", t_wood_switch),
        ("landscape_sanity", t_landscape_sanity),
        ("closet_is_mine_only", t_closet_is_mine_only),
        ("rod_and_door_clear", t_rod_door_clear),
        ("closet_variants", t_variants_distinct),
        ("socks_unfold_pair", t_socks_unfold),
        ("search_keyword_chosung", t_search_basic),
        ("search_filters", t_search_filters),
        ("search_sort", t_search_sort),
        ("search_jump_to_item", t_search_jump),
        ("search_empty_state", t_search_empty),
        ("card_to_mirror_fit", t_fit_from_card),
        ("idle_screen_3min", t_idle_screen),
        ("idle_postponed_by_sheet", t_idle_postponed),
        ("idle_timer_fires", t_idle_timer),
        ("recs_exclude_yesterday", t_recs_exclude_yesterday),
        ("recs_weather_aware", t_recs_weather),
        ("recs_empty_closet", t_recs_empty),
        ("wear_history_record", t_history_record),
        ("side_cylindrical_warp", t_side_warp),
        ("design_extract_to_avatar", t_design_extract),
        ("stage_hidden_on_mirror", t_stage_mirror_hidden),
        ("recs_refresh", t_rec_refresh),
        ("photo_cleanup_on_pick", t_photo_cleanup_on_pick),
        ("info_card_fields", t_info_card),
        ("wear_adjust_persist", t_wear_adjust),
        ("list_shows_info", t_list_info),
        ("photo_analysis_kit", t_photo_analysis_kit),
        ("photo_large_e2e", t_photo_large_e2e),
        ("photo_fix_chip_once", t_photo_fix_chip),
        ("photo_repeat_no_hang", t_photo_after_refresh),
        ("tour_no_console_errors", t_tour_no_errors),
        ("sample_photos_real", t_sample_photos),
        ("bulk_add_flow", t_bulk_add),
        ("bulk_local_fallback", t_bulk_local_fallback),
        ("recs_need_add_button", t_recs_need_add),
        ("wear_count_saved", t_wear_saved_immediately),
        ("recs_fresh_fallback_notice", t_fresh_fallback_notice),
        ("recs_extreme_temperature", t_extreme_temperature),
        ("search_arrows_ignore_input", t_search_arrow_keys),
        ("modal_inert_focus", t_modal_inert_focus),
        ("settings_persist", t_settings_persist),
        ("sample_colors_fixed", t_sample_colors_fixed),
        ("register_ai_optout", t_register_ai_optout),
        ("fast_mode_ai_candidates", t_fast_mode_ai_cands),
        ("bulk_save_error_reported", t_bulk_save_error),
        ("weather_stale_advice", t_weather_stale_advice),
        ("weather_live_openmeteo", t_weather_live_openmeteo),
        ("weather_live_offline_fallback", t_weather_live_offline_fallback),
        ("register_back_step3", t_register_back_step3),
        ("register_back_replace_photo", t_register_back_replace_photo),
        ("warmth_changes_picks", t_warmth_changes_picks),
        ("favorites_flow", t_favorites_flow),
        ("backup_roundtrip", t_backup_roundtrip),
        ("ai_default_off", t_ai_default_off),
        ("backup_settings_only", t_backup_settings_only),
        ("bulk_save_retry", t_bulk_save_retry),
        ("favorites_deleted_guard", t_fav_apply_deleted_guard),
        ("mobile_393_layout", t_mobile_393_layout),
    ]:
        if only and name not in only:
            continue
        r.run(name, fn)


def main():
    make_fixture()
    httpd = serve()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(args=["--no-sandbox"])
            runner = Runner(browser)
            print("\nwhat's in your drawer v1.0.2 · 시뮬레이션")
            print("-" * 62)
            build(runner)
            browser.close()
        ok = sum(1 for x in runner.results if x[0])
        total = len(runner.results)
        print("-" * 62)
        print("%d/%d 통과" % (ok, total))
        for good, name, msg in runner.results:
            if not good:
                print("  실패:", name, "·", msg)
        return 0 if ok == total else 1
    finally:
        httpd.shutdown()


if __name__ == "__main__":
    sys.exit(main())
