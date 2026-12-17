"""Native Wave UI and wire regression. Never opens USB."""
import ctypes
import multiprocessing as mp
import numpy as np
from collections import deque

from math import sin
from time import perf_counter, sleep
from struct import pack
from pathlib import Path
from PySide6.QtTest import QTest
from PySide6.QtCore import Qt
from PySide6.QtGui import QFontDatabase, QFont
from canable25 import Frame
import demo
from link import TIMINGS, detect, Link, discover, feedback, target_bytes as demo_link_target


class Loop:
    def __init__(self, nodes=(17,)):
        self.nodes = nodes
        self.log = mp.Queue()
        self.replies = deque()

    def send(self, f, echo):
        assert f.fd and f.brs and not f.extended and not echo
        if f.data == bytes.fromhex("40 02 20 00 00 00 00 00"):
            node = f.arbitration_id - 0x600
            assert 1 <= node <= 127
            if node in self.nodes:
                self.replies.append(Frame(0x580+node,bytes.fromhex("4B 02 20 00 00 00 00 00"),fd=True,brs=True))
            return
        packet=(f.arbitration_id,f.data)
        if packet != getattr(self,"last",None):
            self.log.put(packet)
            self.last=packet
        if f.arbitration_id == 0x111:
            assert len(f.data) == 16
            self.replies.append(Frame(0x1a1,pack("<fffhh", .15, -.2, .5, 253, 307),fd=True,brs=True))
        else:
            assert f.arbitration_id==0x611 and f.data[4] in (1,2)
            self.replies.append(Frame(0x591,bytes.fromhex("60 02 20 00 00 00 00 00"),fd=True,brs=True))

    def recv(self,timeout):
        assert timeout==0
        return self.replies.popleft() if self.replies else None

    def __call__(self, **kwargs):
        assert kwargs == dict(bitrate=1000000, data_bitrate=4000000, sample_point=.75,
                              data_sample_point=.65, one_shot=True)
        return self

    def close(self):
        pass


if __name__=="__main__":
    app = demo.W.QApplication([])
    for name in ["msyh.ttc","msyhbd.ttc","consola.ttf","consolab.ttf"]:
        QFontDatabase.addApplicationFont("C:/Windows/Fonts/"+name)
    app.setFont(QFont("Microsoft YaHei UI", 10))
    for nodes in ((), (127,), (2, 45)):
        assert discover(Loop(nodes),mp.Event()) == list(nodes)
    tried = []
    def alternate(**kwargs):
        timing = tuple(kwargs[k] for k in ("bitrate","data_bitrate","sample_point","data_sample_point"))
        tried.append(timing)
        return Loop((51,) if timing==TIMINGS[2] else ())
    probe, nodes, timing = detect(alternate,mp.Event())
    assert nodes == [51] and timing == TIMINGS[2] and tried == list(TIMINGS[:3])
    probe.close()
    loop = Loop()
    demo.Link=lambda target: Link(target,loop)
    win=demo.Window()
    win.show()

    def check_bounds():
        QTest.qWait(150)
        def size(handle):
            rect = ctypes.wintypes.RECT()
            assert ctypes.windll.user32.GetClientRect(ctypes.c_void_p(int(handle)), ctypes.byref(rect))
            return rect.right, rect.bottom
        for scope in win.plots:
            host, child = size(scope.winId()), size(scope.view.handle)
            assert host[0] > 400 and host == child, (host, child)
        print("Wave bounds", host)

    def until(ok):
        start=perf_counter()
        while not ok():
            QTest.qWait(10)
            sleep(.005)
            assert perf_counter()-start<8,win.detail
    assert feedback(bytes(16)+bytes.fromhex("00 42 00 00"))[-1]==0x4200
    assert feedback(bytes(18)) is None
    for f,x in zip(win.fields,(.15,-.2,.5,12,1.25)):
        f.setValue(x)
    check_bounds()
    until(win.enable.isEnabled)
    assert loop.log.get(timeout=1)==(0x111,pack("<fffHH",.15,-.2,.5,1200,125))
    assert win.temps[0].text()=="25.3 °C"
    win.sliders[0].setValue(-321)
    assert win.fields[0].value()==-.321
    assert loop.log.get(timeout=1)==(0x111,pack("<fffHH",-.321,-.2,.5,1200,125))
    for i, raw in enumerate((100, 200, -300, 1500, 120)):
        win.sliders[i].setValue(raw)
        assert loop.log.get(timeout=1)==(0x111,demo_link_target(win.values()))
    for i in range(3):
        win.sliders[i].setValue(30000)
        assert win.fields[i].value()==30
        assert loop.log.get(timeout=1)==(0x111,pack("<fffHH",*win.values()[:3],1500,120))
        win.fields[i].setValue(-30)
        assert win.sliders[i].value()==-30000
        assert loop.log.get(timeout=1)==(0x111,pack("<fffHH",*win.values()[:3],1500,120))
    until(lambda:win.rate is not None)
    print("TX RX",win.rate)
    assert min(win.rate)>900
    win.sliders[2].setValue(100)
    assert loop.log.get(timeout=1)==(0x111,demo_link_target(win.values()))
    win.toggle()
    until(lambda:win.worker is None)
    assert loop.log.empty()
    loop.nodes=(17,42)
    win.toggle()
    until(win.choice.isVisible)
    assert loop.log.empty() and not win.enable.isEnabled()
    win.select_node(1)
    until(win.enable.isEnabled)
    win.enable.click()
    until(lambda:win.detail=="使能请求已受理")
    win.activateWindow()
    QTest.qWait(60)
    QTest.keyClick(win,Qt.Key_Escape)
    until(lambda:win.detail=="失能请求已受理")
    win.enable.click()
    until(lambda:win.detail=="使能请求已受理")
    hwnd=ctypes.c_void_p(win.plots[1].view.handle)
    assert ctypes.windll.user32.PostMessageW(hwnd,0x100,27,1)
    until(lambda:win.detail=="失能请求已受理")
    log=[]
    for _ in range(12):
        n,d=loop.log.get(timeout=1)
        if n==0x611: log.append(d)
        if len(log)==4: break
    assert log==[bytes.fromhex("2B 02 20 00 01 00 00 00"),bytes.fromhex("2B 02 20 00 02 00 00 00")]*2
    win.toggle()
    until(lambda:win.worker is None)
    assert not win.enable.isEnabled()
    rows=[]
    now=perf_counter()
    for i in range(8001):
        t=(i-8000)*.001
        rows.append((now+t, .15*sin(3*t),.45*sin(3*t+1.57),.5*sin(3*t+.7),
            .146*sin(3*t-.26),.44*sin(3*t+1.31),.47*sin(3*t+.43)+.04*sin(84*t),25.3,30.7,0))
    for s in win.plots: s.reset()
    win.push(np.array(rows))
    win.last=now
    check_bounds()
    for f,x in zip(win.fields,(.15,-.2,.5,12,1.25)):
        f.setValue(x)

    win.paint_data()
    app.processEvents()
    dest=Path(__file__).resolve().parents[2]/"2.Firmware/c3_app/build/compact/mit_preview.png"
    dest.parent.mkdir(parents=True,exist_ok=True)
    QTest.qWait(150)
    assert all(s.view.state().plotted_points>0 for s in win.plots)
    state = win.plots[0].view.state()
    assert abs(state.x_max-state.x_min-10)<.01
    fill=.3/(state.y_max-state.y_min)
    print("Y fill",fill)
    assert .68 < fill < .72
    assert win.screen().grabWindow(int(win.winId())).save(str(dest))
    # Flush the old peaks out of the 10 s viewport, verify prompt contraction.
    small=np.tile(np.asarray(rows[-3000:]),(4,1))
    small[:,1:7]*=.1
    win.push(small)
    QTest.qWait(250)
    state=win.plots[0].view.state()
    assert .04 < state.y_max-state.y_min < .05, state.y_max-state.y_min
    def linked(paused,span,left=None):
        win.paint_data()
        for s in win.plots:
            state=s.view.state()
            assert state.paused==paused and abs(state.x_max-state.x_min-span)<1e-6
            if left is not None: assert abs(state.x_min-left)<1e-6
    win.plots[2].view.set_time_span(5)
    linked(False,5)
    win.plots[0].view.set_paused(True)
    linked(True,5)
    win.plots[1].view.set_paused_range(2,6)
    linked(True,4,2)
    win.plots[2].view.set_paused(False)
    linked(False,4)
    print("PASS linked zoom, pause, pan, resume")
    win.resize(1040,650)
    check_bounds()
    print("PASS Wave, ID 17, multiple IDs, Qt, PDO5, temperatures, enable, Esc, disconnect")
    win.close()
