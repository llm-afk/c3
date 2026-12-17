import sys
from time import perf_counter

import numpy as np
import ctypes
from ctypes import wintypes
from PySide6 import QtWidgets as W
from PySide6.QtCore import Qt, QTimer, QAbstractNativeEventFilter
from PySide6.QtGui import QShortcut
from link import Link
from scope import Scope, load_wave, render_linked

STYLE = """
QWidget {background:#090a0c;color:#e3e6eb;font:10pt "Microsoft YaHei UI";}
QLabel#section {font: bold 12pt Consolas;color:#f4f6fa;}
QFrame#panel {background:#121418;border:1px solid #272b32;border-radius:7px;}
QLabel {background:transparent;}
QDoubleSpinBox,QPushButton,QComboBox {background:#1d2026;border:1px solid #30353d;border-radius:5px;
    padding:5px 7px;min-height:22px;}
QPushButton:hover {background:#2a3039;}
QPushButton:pressed,QPushButton:checked {background:#38404b;}
QPushButton#stop {color:#ff8189;border-color:#713139;background:#32191e;}
QPushButton#stop:hover {background:#542329;}
QPushButton#enable {color:#72ddbf;border-color:#24554c;background:#112c28;}
QPushButton#enable:hover {background:#1a453b;}
QPushButton:disabled,QPushButton#enable:disabled,QPushButton#stop:disabled {
    color:#727b88;background:#191c20;border-color:#2a2e35;}
QSlider {background:transparent;}
QSlider::groove:horizontal {height:4px;border-radius:2px;background:#373c46;}
QSlider::handle:horizontal {width:12px;margin:-5px 0;border-radius:6px;background:#c9d3e1;}
QSlider::handle:horizontal:hover {background:#5edebc;}
QDoubleSpinBox:focus {border-color:#5edebc;}
QDoubleSpinBox {font:11pt Consolas;}
QToolTip {background:#20232a;color:white;border:1px solid #434955;padding:4px;}
"""


class EscapeFilter(QAbstractNativeEventFilter):
    # Wave 接管鼠标焦点后，原生子窗口的按键不会进入 Qt 快捷键处理。
    def __init__(self, window):
        super().__init__()
        self.window = window

    def nativeEventFilter(self, kind, message):
        m = wintypes.MSG.from_address(int(message))
        if m.message == 0x100 and m.wParam == 27 and not (m.lParam & (1 << 30)):
            if any(s.view and s.view.handle == m.hWnd for s in self.window.plots):
                self.window.disarm()
                return True, 0
        return False, 0


def label(text, kind=""):
    w = W.QLabel(text)
    w.setObjectName(kind)
    return w


def button(text, fn, kind=""):
    w = W.QPushButton(text)
    w.setObjectName(kind)
    w.clicked.connect(fn)
    return w


def row(parent, *items):
    layout = W.QHBoxLayout()
    parent.addLayout(layout)
    for w in items:
        if w is None:
            layout.addStretch()
        else:
            layout.addWidget(w)
    return layout


def panel(layout):
    box = W.QFrame()
    box.setObjectName("panel")
    layout.addWidget(box)
    return W.QVBoxLayout(box)


class Window(W.QWidget):
    def __init__(self, auto=True):
        super().__init__()
        self.setWindowTitle(" ")
        self.resize(1090, 690)
        self.setMinimumSize(850, 560)
        self.setStyleSheet(STYLE)
        self.worker = None
        self.online = self.busy = self.quitting = False
        self.last = 0
        self.values_rx = None
        self.detail = ""
        root = W.QVBoxLayout(self)
        root.setContentsMargins(8,8,10,8)
        body = W.QHBoxLayout()
        body.setSpacing(10)
        root.addLayout(body)
        left = W.QVBoxLayout()
        left.setSpacing(4)
        body.addLayout(left, 1)
        self.library = load_wave()
        self.plots = []
        for i, name in enumerate(("位置", "速度", "扭矩")):
            scope = Scope(self.library, name, i, self)
            left.addWidget(scope, 1)
            self.plots.append(scope)
        sidebar = W.QWidget()
        sidebar.setFixedWidth(324)
        right = W.QVBoxLayout(sidebar)
        right.setContentsMargins(0, 0, 0, 0)
        body.addWidget(sidebar)
        right.setSpacing(12)
        controls = panel(right)
        controls.setContentsMargins(15, 14, 15, 15)
        controls.setSpacing(11)
        self.rate = None
        QShortcut("F5", self, activated=lambda: self.toggle() if not self.worker else None)
        QShortcut("Ctrl+D", self, activated=lambda: self.toggle() if self.worker else None)
        self.choice = W.QComboBox()
        self.choice.hide()
        self.choice.activated.connect(self.select_node)
        controls.addWidget(self.choice)
        self.fields, self.sliders = [], []
        for i, (name, limit) in enumerate(zip(("位置", "速度", "力矩", "Kp", "Kd"),
                                               (30, 30, 30, 50, 5))):
            digits = 3 if i < 3 else 2
            scale = 10**digits
            minimum = -limit if i < 3 else 0
            field = W.QDoubleSpinBox()
            field.setDecimals(digits)
            field.setRange(minimum, limit)
            field.setButtonSymbols(W.QAbstractSpinBox.NoButtons)
            field.setKeyboardTracking(False)
            field.setSingleStep((.01, .1, .1, 1, .1)[i])
            field.setAlignment(Qt.AlignRight)
            field.setFixedWidth(78)
            slider = W.QSlider(Qt.Horizontal)
            slider.setRange(minimum*scale, limit*scale)
            slider.setSingleStep(round(field.singleStep()*scale))
            slider.setPageStep(5*slider.singleStep())
            slider.setToolTip(f"{minimum} … {limit}")
            slider.valueChanged.connect(lambda v, f=field, s=scale: f.setValue(v/s))
            field.valueChanged.connect(lambda v, n=i: self.changed(n))
            title = label(name)
            title.setFixedWidth(42)
            title.setToolTip(("rad","rad/s","N·m","Kp","Kd")[i])
            row(controls, title, slider, field)
            self.fields.append(field)
            self.sliders.append(slider)
        self.enable = button("使能", self.arm, "enable")
        self.disable = button("失能", self.disarm, "stop")
        row(controls, self.enable, self.disable)
        QShortcut("Esc", self, activated=self.disarm)
        temps = panel(right)
        temps.setContentsMargins(15, 13, 15, 13)
        self.temps = [label("—", "section"), label("—", "section")]
        for txt, value in zip(("电机温度", "驱动器温度"), self.temps):
            row(temps, label(txt), None, value)
        right.addStretch()
        self.timer = QTimer(self, timeout=self.paint_data)
        self.timer.start(20)
        self.guard = EscapeFilter(self)
        W.QApplication.instance().installNativeEventFilter(self.guard)
        dark = ctypes.c_int(1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(int(self.winId())), 20,
                                                   ctypes.byref(dark), ctypes.sizeof(dark))
        for scope in self.plots:
            scope.reset()
        self.refresh()
        if auto:
            QTimer.singleShot(0, self.toggle)

    def values(self):
        return tuple(f.value() for f in self.fields)

    def changed(self, index):
        field, slider = self.fields[index], self.sliders[index]
        slider.setValue(round(field.value() * 10**field.decimals()))
        self.publish()

    def publish(self):
        if self.worker and not self.worker.closing.is_set():
            self.worker.jobs.put(self.values())

    def refresh(self):
        fresh = self.online and self.last and perf_counter()-self.last < .2
        self.enable.setEnabled(bool(fresh and not self.busy and not self.values_rx[-1]))
        self.disable.setEnabled(self.online)

    def toggle(self):
        if self.worker:
            self.online = False
            self.worker.closing.set()
        else:
            if self.last:
                for s in self.plots:
                    s.reset()
            self.last = 0
            self.rate = None
            self.detail = "探测中"
            self.worker = Link(self.values())
            self.worker.start()
        self.refresh()

    def select_node(self, i):
        if i > 0 and self.worker:
            self.worker.jobs.put(str(self.choice.itemData(i)))
            self.choice.hide()

    def poll(self):
        link = self.worker
        finished = not link.process.is_alive()
        for kind, data in link.drain(link.events):
            if kind == "rate":
                self.rate = data
            elif kind == "nodes":
                self.choice.clear()
                self.choice.addItem("选择节点")
                for node in data:
                    self.choice.addItem(f"ID {node}",node)
                self.choice.show()
            elif kind == "open":
                self.online = not link.closing.is_set()
                node, (arb, rate, sp, dsp) = data
                self.detail = f"ID {node}   {arb/1e6:g}M / {rate/1e6:g}M   {sp:.0%} / {dsp:.0%}"
                self.setToolTip(self.detail)
            else:
                self.detail = data
                if kind == "done":
                    self.busy = False
                if kind == "status" or "受理" not in data:
                    W.QToolTip.showText(self.disable.mapToGlobal(self.disable.rect().bottomLeft()),
                                        data, self)
        rows = [item for batch in link.drain(link.samples) for item in batch]
        if rows:
            self.push(np.asarray(rows))
        if finished:
            self.online = self.busy = False
            link.release()
            self.worker = None
            self.choice.hide()
            self.setToolTip(self.detail if not self.detail.startswith("ID ") else "")
            if self.quitting:
                self.close()

    def push(self, rows):
        self.last = rows[-1,0]
        self.values_rx = rows[-1,4:].copy()
        error = int(self.values_rx[-1])
        self.enable.setToolTip(f"MC 0x{error:04X}" if error else "")
        for s in self.plots:
            s.append(rows)

    def arm(self):
        self.busy = True
        self.worker.jobs.put(1)
        self.detail = "正在请求使能"
        self.refresh()

    def disarm(self):
        if self.online:
            self.busy = True
            self.worker.jobs.put(2)
            self.detail = "正在请求失能"
            self.refresh()

    def paint_data(self):
        if self.worker:
            self.poll()
        if self.quitting:
            return
        self.refresh()
        fresh = self.online and self.last and perf_counter()-self.last < .25
        for i, temp in enumerate(self.temps):
            t = self.values_rx[3+i] if fresh else -3276.8
            temp.setText(f"{t:.1f} °C" if t > -3276.8 else "—")
        if not self.isMinimized():
            render_linked(self.plots)

    def closeEvent(self, event):
        if self.worker:
            self.quitting = True
            self.worker.closing.set()
            self.setEnabled(False)
            event.ignore()
            return
        self.timer.stop()
        W.QApplication.instance().removeNativeEventFilter(self.guard)
        for s in self.plots:
            s.dispose()
        event.accept()


if __name__ == "__main__":
    app = W.QApplication(sys.argv)
    try:
        window = Window(auto="--offline" not in sys.argv)
    except (ImportError, OSError, RuntimeError) as exc:
        W.QMessageBox.critical(None, "Wave", str(exc))
        sys.exit(1)
    window.show()
    sys.exit(app.exec())
