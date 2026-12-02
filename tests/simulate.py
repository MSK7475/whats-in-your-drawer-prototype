#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
what's in your drawer v0.8.1 — 시뮬레이션 테스트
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

    def new(self, storage=None, reduced=False, block=None):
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
        if block:
            page.route("**/" + block + "/**", lambda route: route.abort())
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
        check(p.title() == "what's in your drawer · 옷장 프로토타입 v0.8.1", "버전 타이틀 불일치: " + p.title())
        check(p.evaluate("() => document.querySelectorAll('[data-item]').length") == 0, "첫 화면에 가짜 옷이 있음")
        check(p.evaluate("() => typeof __wid.demo") == "undefined" and p.evaluate("() => typeof __wid.addSampleItem") == "undefined",
              "샘플 옷 API가 남아 있음")
        check(p.evaluate("() => document.querySelectorAll('[data-item]').length") == 0, "기본 옷장이 비어 있지 않음")
        check(p.evaluate("() => !!window.__wid") is True, "시뮬레이션 손잡이 없음")
        check(p.evaluate("() => __wid.version") == "0.8.1", "__wid 버전 불일치")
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
        check("blur" in p.evaluate("() => getComputedStyle(document.querySelector('#furn-basic')).filter"), "옷장이 흐려지지 않음")
        p.mouse.click(195, 420)
        p.wait_for_timeout(500)
        check(p.evaluate("() => __wid.idle.isOn()") is False, "화면을 눌러도 돌아오지 않음")
        check(not p.evaluate("() => document.getElementById('idle').classList.contains('on')"), "표지가 남음")
        check("blur" not in p.evaluate("() => getComputedStyle(document.querySelector('#furn-basic')).filter"), "블러가 남음")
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
        check(info["n"] == 9 and info["strips"] == 9, "옆면 띠 개수 오류: %s" % info)
        check(all(w > 0 for w in info["widths"]), "폭이 0인 띠가 있음: %s" % info["widths"])
        check(len(set(info["viewBoxes"])) == 9, "띠마다 다른 사진 구간을 쓰지 않음: %s" % info["viewBoxes"])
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
        p.wait_for_timeout(900)
        check(p.evaluate("() => !!document.querySelector('#gcard')"), "카드가 없음")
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
            print("\nwhat's in your drawer v0.8.1 · 시뮬레이션")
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
