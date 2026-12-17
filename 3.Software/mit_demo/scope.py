"""Native desktop Wave surfaces owned by the Qt UI thread."""
import ctypes
import ctypes.wintypes
import os
import sys
from pathlib import Path
import numpy as np
from PySide6 import QtWidgets as W
from PySide6.QtCore import Qt, QTimer

ROOT = Path(os.getenv("C3_WAVE_DIR", Path(__file__).resolve().parents[3] / "wave"))


def load_wave():
    sys.path.insert(0, str(ROOT / "python"))
    try:
        from wave_native import Library
        dll = Path(__file__).with_name("build") / "Wave.dll"
        return Library(dll if dll.is_file() else ROOT / "build" / "Wave.dll")
    finally:
        sys.path.pop(0)


class Scope(W.QWidget):
    def __init__(self, library, name, index, parent):
        super().__init__(parent)
        self.library, self.name, self.index = library, name, index
        self.view = self.stream = self.session = None
        self.setAttribute(Qt.WA_NativeWindow)
        self.setMinimumHeight(140)
        # Qt 的布局事件可能早于原生 HWND 尺寸更新，等本轮窗口消息处理完再同步。
        self.sync_size = QTimer(self, singleShot=True, timeout=self.resize_view)

    def reset(self):
        self.dispose()
        self.session = self.library.session()
        self.session.set_capacity(32000)
        self.stream = self.session.open_stream("pdo5", [
            {"id": "ref", "name": self.name + "目标"},
            {"id": "fb", "name": self.name + "反馈"}], 1000)
        self.view = self.session.create_window(int(self.winId()))
        self.view.set_auto_y()
        self.view.set_time_span(10)
        self.timeline = (False, 10., 0.)
        self.resize_view()

    def resize_view(self):
        if self.view:
            rect = ctypes.wintypes.RECT()
            ctypes.windll.user32.GetClientRect(ctypes.c_void_p(int(self.winId())), ctypes.byref(rect))
            self.view.set_bounds(0, 0, max(1,rect.right), max(1,rect.bottom))

    def showEvent(self, event):
        super().showEvent(event)
        self.sync_size.start(0)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.sync_size.start(0)

    def append(self, rows):
        self.stream.append(np.ascontiguousarray(rows[:,[1+self.index,4+self.index]], dtype=np.float32))

    def dispose(self):
        for item in (self.view, self.stream, self.session):
            if item:
                item.close()
        self.view = self.stream = self.session = None


def render_linked(scopes):
    # 只比较缩放及暂停后的平移，实时推进不算用户操作。
    for i, scope in enumerate(scopes):
        scope.view.render()
        state = scope.view.state()
        timeline = (bool(state.paused), round(state.x_max - state.x_min, 9),
                    state.x_min if state.paused else 0.)
        if timeline == scope.timeline:
            continue
        scope.timeline = timeline
        for other in scopes:
            if other is scope:
                continue
            view = other.view
            view.set_paused(state.paused)
            if state.paused and hasattr(view.library.dll, "wave_window_set_paused_range"):
                if not view.state().paused:
                    continue
                view.set_paused_range(state.x_min, state.x_max)
            else:
                view.set_time_span(state.x_max - state.x_min)
            other.timeline = timeline
            if other in scopes[:i]:
                view.render()
