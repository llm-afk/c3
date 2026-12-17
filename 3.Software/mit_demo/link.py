"""Temporary C3 MC PDO5 and control word. All USB calls stay on one thread."""
import math
import struct
import multiprocessing as mp
from queue import Empty, Full
from time import perf_counter, sleep
from canable25 import CanEventError, Frame, SendUncertain, open_can

TARGET = struct.Struct("<fffHH")
FEEDBACK = struct.Struct("<fffhh")
ACK = bytes.fromhex("60 02 20 00 00 00 00 00")


def target_bytes(values):
    p, v, t, kp, kd = values
    return TARGET.pack(p, v, t, round(kp * 100), round(kd * 100))


def feedback(data):
    if len(data) not in (FEEDBACK.size, 20):
        return None
    p, v, t, motor, board = FEEDBACK.unpack_from(data)
    if not all(map(math.isfinite, (p, v, t))):
        return None
    return p, v, t, motor / 10, board / 10, int.from_bytes(data[16:18], "little")


class Link:
    """Separate the 1 ms USB loop from Qt rendering and the GUI's Python GIL."""
    def __init__(self, target, factory=open_can):
        self.jobs = mp.Queue()
        self.events = mp.Queue()
        self.samples = mp.Queue(maxsize=8)
        self.closing = mp.Event()
        self.process = mp.Process(target=run, args=(target, factory, self.jobs,
                                  self.events, self.samples, self.closing), daemon=True)

    def start(self):
        self.process.start()

    def drain(self, queue):
        while True:
            try:
                yield queue.get_nowait()
            except Empty:
                return

    def release(self):
        self.process.join()
        self.process.close()
        for q in (self.jobs, self.events, self.samples):
            q.close()


def discover(bus, closing):
    """Read 0x2002 only. No motion commands or PDO until discovery completes."""
    found = set()
    query = bytes.fromhex("40 02 20 00 00 00 00 00")
    for node in range(1, 128):
        if closing.is_set():
            return []
        bus.send(Frame(0x600 + node, query, fd=True, brs=True), echo=False)
        until = perf_counter() + (.05 if node == 127 else .002)
        while perf_counter() < until:
            f = bus.recv(timeout=0)
            if f is None:
                sleep(.0004)
            elif (f.fd and not f.remote and not f.extended and
                  0x581 <= f.arbitration_id <= 0x580 + node and
                  len(f.data) == 8 and f.data[:4] == bytes.fromhex("4B 02 20 00")):
                found.add(f.arbitration_id - 0x580)
    return sorted(found)


# 仲裁速率、数据速率、仲裁采样点、数据采样点
TIMINGS = (
    (1_000_000, 4_000_000, .75, .65),
    (1_000_000, 4_000_000, .85, .80),
    (1_000_000, 2_000_000, .80, .80),
    (1_000_000, 5_000_000, .80, .75),
    (500_000, 2_000_000, .80, .80),
    (500_000, 4_000_000, .80, .80),
)


def detect(factory, closing):
    for timing in TIMINGS:
        if closing.is_set():
            return None
        arb, data, sp, dsp = timing
        bus = factory(bitrate=arb, data_bitrate=data, sample_point=sp,
                      data_sample_point=dsp, one_shot=True)
        try:
            nodes = discover(bus, closing)
        except CanEventError:
            nodes = []
        except Exception:
            bus.close()
            raise
        if nodes and not closing.is_set():
            return bus, nodes, timing
        bus.close()
    return None


def run(target, factory, jobs, events, samples, closing):
    period = 0.001
    parent = mp.parent_process()
    pending = 0
    last_rx = 0
    fault = 0
    owned = False
    batch = []
    tx = rx = 0

    def command(action):
        nonlocal pending, deadline, owned
        if action == 1:
            owned = True
        data = bytes((0x2B, 2, 0x20, 0, action, 0, 0, 0))
        bus.send(Frame(0x600 + node, data, fd=True, brs=True), echo=False)
        deadline = perf_counter() + .25
        pending = action

    def receive():
        nonlocal pending, last_rx, rx, owned, fault
        frame = bus.recv(timeout=0)
        if frame is None:
            return False
        if frame.extended or frame.remote or not frame.fd:
            return True
        data = frame.data
        if frame.arbitration_id == 0x190 + node:
            values = feedback(data)
            if values:
                fault = values[-1]
                last_rx = perf_counter()
                rx += 1
                batch.append((last_rx, *target[:3], *values))
        elif (frame.arbitration_id == 0x580 + node and pending
              and len(data) == 8 and data[1:4] == bytes((2, 32, 0)) and data[0] in (0x60, 0x80)):
            name = "使能" if pending == 1 else "失能"
            if data == ACK and pending == 2:
                owned = False
            pending = 0
            events.put(("done", name + ("请求已受理" if data == ACK else "请求被拒绝")))
        return True

    try:
        match = detect(factory, closing)
    except Exception as exc:
        events.put(("status", f"连接失败  {exc}"))
        return
    if not match:
        if not closing.is_set():
            events.put(("status", "未找到响应的节点"))
        return
    bus, nodes, timing = match
    try:
        if len(nodes) == 1:
            node = nodes[0]
        else:
            events.put(("nodes", nodes))
            while not closing.is_set() and parent.is_alive():
                try:
                    selection = jobs.get(timeout=.05)
                except Empty:
                    continue
                if isinstance(selection, tuple):
                    target = selection
                elif isinstance(selection, str) and int(selection) in nodes:
                    node = int(selection)
                    break
            else:
                return
        events.put(("open", (node, timing)))
        start = due = flush = perf_counter()
        payload = Frame(0x100 + node, target_bytes(target), fd=True, brs=True)
        deadline = 0
        while not closing.is_set() and parent.is_alive():
            action = 0
            updated = None
            while True:
                try:
                    job = jobs.get_nowait()
                except Empty:
                    break
                if isinstance(job, tuple):
                    updated = job
                else:
                    action = max(action, job)  # 同拍失能优先
            if updated is not None:
                target = updated
                payload = Frame(0x100 + node, target_bytes(target), fd=True, brs=True)
            if action == 2:
                uncertain = bool(pending)
                command(2)
                if uncertain:
                    pending = 0
                    events.put(("done", "已优先发送失能，请确认关桥"))
            now = perf_counter()
            # 绝对时基。单次轻微延迟分几拍消化，长时间卡顿后跳过积压帧。
            bus.send(payload, echo=False)
            tx += 1
            due += period
            if due < now - 2 * period:
                due = now + period
            wake = max(due, now + .00065)
            if action == 1:
                if last_rx and now-last_rx < .2 and not pending and not fault:
                    command(1)
                else:
                    events.put(("done", "反馈异常，未发送使能"))
            for _ in range(32):
                if not receive():
                    break
            now = perf_counter()
            if pending and now > deadline:
                pending = 0
                events.put(("done", "控制应答超时，请确认驱动器状态"))
            if now >= flush:
                if batch:
                    try:
                        samples.put_nowait(batch)
                    except Full:
                        pass  # 画面跟不上时不阻塞总线
                    batch = []
                flush = now + .02
            if now-start >= 1:
                events.put(("rate", (round(tx/(now-start)), round(rx/(now-start)))))
                start, tx, rx = now, 0, 0
            # Windows 上 sleep 可能晚约半毫秒，最后一小段用高精度计数器对齐。
            remaining = wake - perf_counter()
            if remaining > .00055:
                sleep(remaining - .00055)
            while perf_counter() < wake:
                pass
    except (CanEventError, SendUncertain) as exc:
        code = f"0x{exc.event.error_id:X}" if isinstance(exc, CanEventError) else "发送失败"
        events.put(("status", f"CAN 总线异常（{code}），请确认关桥、供电及 CAN 连接后重连"))
    except Exception as exc:
        events.put(("status", f"通信中断，请确认关桥  {exc}"))
    finally:
        try:
            if owned or pending == 2:
                uncertain = pending == 1
                if pending != 2:
                    command(2)
                if uncertain:
                    events.put(("status", "已发送失能，请确认关桥"))
                else:
                    while pending and perf_counter() < deadline:
                        if not receive():
                            sleep(.001)
                    if pending:
                        events.put(("status", "失能应答超时，请确认关桥"))
        except Exception:
            events.put(("status", "无法确认失能，请检查现场"))
        finally:
            bus.close()
