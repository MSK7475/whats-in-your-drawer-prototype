#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
what's in your drawer v0.6.1 — 시뮬레이션 테스트
- 390x844 iPhone 크기, 터치·모바일 컨텍스트에서 실제 화면을 돌립니다.
- 옷장 화면 '옷 더 걸기', 카테고리 자동 배정, 층/구역 잠금, 롱프레스 순서 변경,
  빈 옷장/넘침/사진 등록/저장 복원 같은 상황을 하나씩 대입합니다.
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
        check(p.title() == "what's in your drawer · 옷장 프로토타입 v0.6.1", "버전 타이틀 불일치: " + p.title())
        check(p.evaluate("() => document.querySelectorAll('[data-item]').length") == 27, "기본 옷 27벌이 아님")
        check(p.evaluate("() => !!window.__wid") is True, "시뮬레이션 손잡이 없음")
        check(p.evaluate("() => __wid.version") == "0.6.1", "__wid 버전 불일치")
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
            gid = p.evaluate("(c)=>{const g=__wid.addSampleItem(c);return g?g.id:null;}", chip)
            check(gid, "%s 샘플 추가 실패" % chip)
            got = p.evaluate("(id)=>{const st=__wid.findStationOf(id);return [st.id,__wid.rowIndexOf(st,id),__wid.findItem(id).chip];}", gid)
            check(got[0] == st, "%s 가 %s 로 감 (기대 %s)" % (chip, got[0], st))
            check(got[1] == row, "%s 가 %s행 (기대 %s)" % (chip, got[1], row))
            check(got[2] == chip, "%s chip 불일치" % chip)
        no_errs(p)
        r.close(p)

    def t_overflow_many():
        p = r.new()
        plan = [("상의", 12), ("하의", 7), ("아우터", 6), ("모자", 6), ("가방", 6), ("신발", 8), ("양말", 8)]
        total = 27
        for chip, n in plan:
            p.evaluate("([c,n])=>{for(let i=0;i<n;i++) __wid.addSampleItem(c);}", [chip, n])
            total += n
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
        })
        check(p.evaluate("() => document.querySelectorAll('[data-item]').length") == 27, "깨진 저장값에서 옷이 사라짐")
        no_errs(p)
        r.close(p)

    def t_order_sanitize():
        # 존재하지 않는 id + 다른 층에 넣은 하의 id가 저장돼 있는 상황
        p = r.new(storage={"wid_order_v6": json.dumps({
            "basic": [["p1", "b1", "ghost_999"], ["p2", "b2"]],
            "outer": [["o1"]],
        })})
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

    def t_delete_item():
        p = r.new()
        gid = p.evaluate("""() => __wid.addRaw('basic',{id:'uTest1',name:'테스트 셔츠',chip:'상의',cut:'shirt',
            color:'#88aacc',model:'테스트',material:'면 100%',wash:'찬물',wears:0,limit:10,mine:true,
            photo:'assets/clothes/muji_shirt.webp',where:'basic'}).id""")
        p.wait_for_timeout(500)
        p.evaluate("(id) => __wid.selectItem(id)", gid)
        p.wait_for_timeout(400)
        check(p.is_visible("#gcDel"), "내가 등록한 옷에 지우기 버튼이 없음")
        p.click("#gcDel")
        p.wait_for_timeout(500)
        check(p.evaluate("(id) => !__wid.findItem(id)", gid), "지운 옷이 모델에 남음")
        check(p.evaluate("(id) => !document.querySelector('[data-item=\"'+id+'\"]')", gid), "지운 옷이 화면에 남음")
        check(gid not in json.dumps(p.evaluate("() => __wid.order")), "지운 옷이 저장 순서에 남음")
        no_errs(p)
        r.close(p)

    def t_sample_from_sheet():
        p = r.new()
        r.open(p, "shoes")
        p.click('[data-zone-add="shoes:0"]')
        p.wait_for_timeout(450)
        before = p.evaluate("() => __wid.S.shoes.items.length")
        p.click("#regSample")
        p.wait_for_timeout(900)
        check(not sheet_open(p, "sheetReg"), "샘플 넣은 뒤 시트가 닫히지 않음")
        check(p.evaluate("() => __wid.S.shoes.items.length") == before + 1, "샘플이 신발장에 들어가지 않음")
        check(p.evaluate("() => __wid.S.shoes.items[__wid.S.shoes.items.length-1].chip") == "신발", "샘플 chip 불일치")
        tt = p.evaluate("""()=>{const t=document.getElementById('toast').getBoundingClientRect();
            const c=document.getElementById('gcard').getBoundingClientRect();
            return {on:document.getElementById('toast').classList.contains('on'), bottom:t.bottom, cardTop:c.top};}""")
        check(tt["on"], "샘플을 넣었는데 토스트가 없음")
        check(tt["bottom"] <= tt["cardTop"] + 2, "토스트가 옷 카드를 가림: %s" % tt)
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
        ("delete_my_item", t_delete_item),
        ("sample_from_register_sheet", t_sample_from_sheet),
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
    ]:
        r.run(name, fn)


def main():
    make_fixture()
    httpd = serve()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(args=["--no-sandbox"])
            runner = Runner(browser)
            print("\nwhat's in your drawer v0.6.1 · 시뮬레이션")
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
