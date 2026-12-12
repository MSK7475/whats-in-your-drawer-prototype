#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""빠른 스모크: 콘솔 오류 0, 샘플 사진 렌더, 대량 추가/카드/거울 기본 동작 확인"""
import os, sys, threading, socketserver, json
from functools import partial
from http.server import SimpleHTTPRequestHandler
from playwright.sync_api import sync_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORT = int(os.environ.get("SMOKE_PORT", "8799"))
URL = "http://127.0.0.1:%d/index.html" % PORT

class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *a): pass

def serve():
    socketserver.TCPServer.allow_reuse_address = True
    httpd = socketserver.TCPServer(("127.0.0.1", PORT), partial(Quiet, directory=ROOT))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd

def main():
    httpd = serve()
    errs = []
    out = {}
    try:
        with sync_playwright() as pw:
            b = pw.chromium.launch(args=["--no-sandbox"])
            ctx = b.new_context(viewport={"width":390,"height":844}, device_scale_factor=2, is_mobile=True, has_touch=True)
            page = ctx.new_page()
            page.on("pageerror", lambda e: errs.append("pageerror: "+str(e)))
            page.on("console", lambda m: errs.append("console: "+m.text) if m.type=="error" else None)
            page.route("https://wid-ai-vision.**", lambda r: r.fulfill(status=200, content_type="application/json", body='{"ok":true,"item":{"category":"상의","sub":"옥스퍼드 셔츠","name":"화이트 셔츠","models":["옥스퍼드 셔츠","버튼다운","무지 셔츠"],"color":"#eeeae2","fit":"레귤러","warm":"보통","material":"면 100%","wash":"찬물 세탁","occ":"등교·데이트","memo":"단추는 위 2개만"}}'))
            page.goto(URL+"?t=1")
            page.wait_for_timeout(1200)
            if page.is_visible("#onLater"): page.click("#onLater"); page.wait_for_timeout(300)
            page.evaluate("()=>{localStorage.setItem('wid_samples_v1', JSON.stringify({on:true,hidden:[]}));}")
            page.reload(); page.wait_for_timeout(1600)
            if page.is_visible("#onLater"): page.click("#onLater"); page.wait_for_timeout(300)
            out["sample_items"] = page.evaluate("()=>__wid.samples.list().length")
            out["closet_imgs"] = page.evaluate("()=>document.querySelectorAll('#furn-basic img').length")
            out["shoes_imgs"] = page.evaluate("()=>{__wid.renderStation(__wid.S.shoes); return document.querySelectorAll('#furn-shoes img').length;}")
            out["socks_imgs"] = page.evaluate("()=>{__wid.renderStation(__wid.S.socks); return document.querySelectorAll('#furn-socks img').length;}")
            out["acc_imgs"] = page.evaluate("()=>{__wid.renderStation(__wid.S.acc); return document.querySelectorAll('#furn-acc img').length;}")
            # card
            page.evaluate("()=>{__wid.renderStation(__wid.S.basic); __wid.openStation(__wid.S.basic);}")
            page.wait_for_timeout(400)
            ids = page.evaluate("()=>__wid.rowsOf(__wid.S.basic)[0].map(i=>i.id)")
            page.evaluate("(id)=>__wid.selectItem(id)", ids[0]) if ids else None
            page.wait_for_timeout(500)
            out["card_img"] = page.evaluate("()=>{const i=document.querySelector('#gcard .gpic img'); return i?i.getAttribute('src'):null;}")
            out["sel_img"] = page.evaluate("()=>{const i=document.querySelector('#selInner img'); return i?i.getAttribute('src'):null;}")
            # mirror avatar photos
            out["mirror"] = page.evaluate("()=>{__wid.goToStation(__wid.S.mirror); return true;}")
            page.wait_for_timeout(900)
            page.evaluate("()=>{const ids=__wid.rowsOf(__wid.S.basic); __wid.fit.apply(ids[0][0].id);}")
            page.wait_for_timeout(300)
            out["avatar_imgs"] = page.evaluate("()=>document.querySelectorAll('#mirrorGlass image').length")
            # bulk open
            page.evaluate("()=>__wid.bulk.open()")
            page.wait_for_timeout(400)
            out["bulk_step"] = page.evaluate("()=>__wid.bulk.state().step")
            out["bulk_pick"] = page.evaluate("()=>!!document.querySelector('#bulkPick')")
            out["errors"] = errs[:8]
            b.close()
    finally:
        httpd.shutdown()
    print(json.dumps(out, ensure_ascii=False, indent=1))

if __name__ == "__main__":
    sys.exit(main())
