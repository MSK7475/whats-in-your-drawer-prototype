#!/usr/bin/env python3
import os, threading, socketserver, sys
from functools import partial
from http.server import SimpleHTTPRequestHandler
from playwright.sync_api import sync_playwright
ROOT=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORT=int(os.environ.get("SHOT_PORT","8798"))
URL="http://127.0.0.1:%d/index.html"%PORT
OUT=os.path.join(ROOT,"screenshots")
class Q(SimpleHTTPRequestHandler):
    def log_message(self,*a): pass
def main():
    socketserver.TCPServer.allow_reuse_address=True
    httpd=socketserver.TCPServer(("127.0.0.1",PORT),partial(Q,directory=ROOT))
    threading.Thread(target=httpd.serve_forever,daemon=True).start()
    try:
        with sync_playwright() as pw:
            b=pw.chromium.launch(args=["--no-sandbox"])
            ctx=b.new_context(viewport={"width":390,"height":844},device_scale_factor=2,is_mobile=True,has_touch=True)
            p=ctx.new_page()
            p.route("https://wid-ai-vision.**", lambda r: r.fulfill(status=200,content_type="application/json",body='{"ok":false}'))
            p.goto(URL+"?t=1"); p.wait_for_timeout(1200)
            if p.is_visible("#onLater"): p.click("#onLater"); p.wait_for_timeout(300)
            p.evaluate("()=>localStorage.setItem('wid_samples_v1', JSON.stringify({on:true,hidden:[]}))")
            p.reload(); p.wait_for_timeout(1800)
            if p.is_visible("#onLater"): p.click("#onLater"); p.wait_for_timeout(300)
            for sid,name in [("basic","v09_1_basic"),("outer","v09_2_outer"),("acc","v09_3_acc"),("shoes","v09_4_shoes"),("mirror","v09_5_mirror"),("socks","v09_6_socks")]:
                p.evaluate("(id)=>__wid.goToStation(__wid.S[id])",sid)
                p.wait_for_timeout(1100)
                p.evaluate("(id)=>{const s=__wid.S[id]; s.state='open'; __wid.applyState(s); __wid.updateArm();}",sid)
                p.wait_for_timeout(1200)
                p.screenshot(path=os.path.join(OUT,name+".png"))
            # 카드
            p.evaluate("()=>{__wid.goToStation(__wid.S.basic);}"); p.wait_for_timeout(800)
            p.evaluate("()=>{const it=__wid.rowsOf(__wid.S.basic)[0][0]; __wid.selectItem(it.id);}")
            p.wait_for_timeout(900)
            p.screenshot(path=os.path.join(OUT,"v09_7_card.png"))
            p.evaluate("()=>__wid.closeCard()")
            # 거울 피팅(사진 옷)
            p.evaluate("()=>{__wid.fit.apply(__wid.rowsOf(__wid.S.basic)[0][0].id); __wid.fit.apply(__wid.rowsOf(__wid.S.basic)[1][0].id);}")
            p.evaluate("()=>__wid.goToStation(__wid.S.mirror)"); p.wait_for_timeout(900)
            p.evaluate("()=>{__wid.openSheet? null:null;}")
            p.evaluate("()=>{const s=__wid.S.mirror; s.state='open'; __wid.applyState(s);}")
            p.wait_for_timeout(700)
            p.screenshot(path=os.path.join(OUT,"v09_8_mirror_photo.png"))
            # 설정(대량 추가)
            p.click("#settingsBtn"); p.wait_for_timeout(700)
            p.screenshot(path=os.path.join(OUT,"v09_9_settings_bulk.png"))
            # 대량 추가: 진행 화면 + 결과 확인 화면
            p.click("#bulkBtn"); p.wait_for_timeout(600)
            p.screenshot(path=os.path.join(OUT,"v09_10_bulk_pick.png"))
            files=[os.path.join(ROOT,"tests","fixtures",f) for f in ("shirt.png","pants.png","shoe.png","hat.png","bag.png","sock.png")]
            p.set_input_files("#bulkPick", files)
            p.wait_for_timeout(900)
            p.screenshot(path=os.path.join(OUT,"v09_11_bulk_progress.png"))
            p.wait_for_timeout(6000)
            p.screenshot(path=os.path.join(OUT,"v09_12_bulk_review.png"))
            b.close()
    finally: httpd.shutdown()
main()
