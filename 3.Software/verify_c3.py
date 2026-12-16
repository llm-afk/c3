"""Build both C3 images, check their boot vectors and CRCs, then run native tests."""

import argparse
from pathlib import Path
import tempfile
import time
from verify_upload import Upload
import struct
import subprocess
import sys

from inspect_bin import inspect
from package_bin import CRC_FIELD, STAGING_CAPACITY, TRAILER_FIELDS


FIRMWARE = Path(__file__).resolve().parents[1] / "2.Firmware"
IMAGES = (
    ("c3_boot", 0x08000000, 32 * 1024),
    ("c3_app", 0x08016000, STAGING_CAPACITY),
)


def check_image(path, base, capacity):
    data = path.read_bytes()
    body_size = len(data) - TRAILER_FIELDS.size - CRC_FIELD.size
    if body_size < 10 or len(data) > capacity:
        raise ValueError(f"{path.name} 长度异常，整包 {len(data)} 字节，分区 {capacity} 字节")
    if inspect(path):
        raise ValueError(f"{path.name} CRC32 校验失败")

    if base == 0x08016000 and data[-12:-4] != b"C3APP001":
        raise ValueError("App 缺少型号标记")
    if base == 0x08000000 and struct.unpack_from("<4I", data, 0x220) != (
        0x31423343, 0x08014000, 0x08040000, STAGING_CAPACITY
    ):
        raise ValueError("Boot 声明的搬运布局与 App 不一致")
    stack, reset = struct.unpack_from("<II", data)
    if not (0x20000000 < stack <= 0x20030000) or stack & 7:
        raise ValueError(f"{path.name} 初始栈顶异常 0x{stack:08X}")
    # The first Thumb halfword must fit after the two vectors and before the trailer.
    entry = reset & ~1
    if not (reset & 1) or not (base + 8 <= entry <= base + body_size - 2):
        raise ValueError(f"{path.name} 复位向量异常 0x{reset:08X}")


class Pipe:
    """Pass the same SDO payloads used on USB through a host build of the App."""

    def __init__(self, process):
        self.process = process
        self.answer = None
        self.frames = 0

    def start_sdo(self, data):
        self.process.stdin.write(bytes([len(data)]) + data)
        self.process.stdin.flush()
        self.answer = self.process.stdout.read(8)
        if len(self.answer) != 8:
            raise ValueError("模拟设备未返回完整 SDO 应答")
        self.frames += 1


def verify_transfer(image):
    sys.path.insert(0, str(FIRMWARE / "c3_app/tests"))
    from model_sources import APP, CONTROL, CFLAGS
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        adapter, stage, marker = folder/"device.exe", folder/"stage.bin", folder/"request.bin"
        subprocess.run(["gcc", *CFLAGS, "tests/update_pipe.c", *CONTROL, "-lm", "-o", adapter],
                       cwd=APP, check=True)
        job = Upload(image.read_bytes())
        with subprocess.Popen([adapter, stage, marker], stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
            bus = Pipe(proc)
            try:
                while not job.result:
                    job.step(bus, time.monotonic())
                if not job.committed:
                    raise ValueError(job.result)
                proc.stdin.close()
                if proc.wait(timeout=10):
                    raise ValueError("模拟设备提交失败")
            finally:
                if proc.poll() is None:
                    proc.kill()
        if stage.read_bytes() != job.image:
            raise ValueError("暂存区与发送的 App 不一致")
        print(f"PASS offline SDO to App: {bus.frames} SDO frames, {job.offset} bytes", flush=True)
        subprocess.run([sys.executable, FIRMWARE/"c3_boot/tests/run.py", stage, marker], check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--product", action="store_true", help="Verify build/product outputs")
    parser.add_argument("--compact", action="store_true", help="Build in build/compact")
    options = parser.parse_args()
    if options.product and options.compact:
        parser.error("Select a single build directory")
    build = "build/product" if options.product else "build/compact" if options.compact else "build"
    for name, base, capacity in IMAGES:
        project = FIRMWARE / name
        subprocess.run(["make", "-C", project, f"BUILD={build}"], check=True)
        print(f"检查 {name}.bin", flush=True)
        check_image(project / build / f"{name}.bin", base, capacity)
    verify_transfer(FIRMWARE / "c3_app" / build / "c3_app.bin")
    subprocess.run([sys.executable, "-B", FIRMWARE / "c3_app/tests/run.py"], check=True)
    print("C3 主机验证通过")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(f"C3 主机验证失败，{error}")
