"""C3 关桥读数预检。零点应在已知电角度定向后采集。"""
import argparse
import math
import time

import pylink


def decode(word):
    angle = ((word & 0xff) << 8) | (word >> 24)
    crc = 0
    for byte in angle.to_bytes(2, "big"):
        crc ^= byte
        for _ in range(8):
            crc = ((crc << 1) ^ (7 if crc & 128 else 0)) & 255
    if word & 0xff00 or (crc ^ 0x55) != ((word >> 16) & 255):
        return None
    return angle


def summarize(values):
    base = values[0]
    delta = [(x - base + 32768) % 65536 - 32768 for x in values]
    return (base + math.floor(sum(delta) / len(delta) + 0.5)) % 65536, max(delta) - min(delta)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serial", type=int, required=True)
    parser.add_argument("--dll", required=True)
    args = parser.parse_args()
    probe = pylink.JLink(lib=pylink.library.Library(dllpath=args.dll))
    probe.open(serial_no=args.serial)
    try:
        probe.set_tif(pylink.enums.JLinkInterfaces.SWD)
        probe.connect("N32H473CE", speed=2000, verbose=False)
        def read32(address):
            return probe.memory_read32(address, 1)[0]

        def check_bridge():
            if read32(0x40032050) & 0x100:
                raise RuntimeError("ATIM1 MOEN=1，停止关桥预检")

        check_bridge()
        adc_buffers = [read32(0x40020004 + i * 0x14) for i in range(3)]
        if not all(0x20000000 <= p <= 0x20030000 - 6 and p % 2 == 0 for p in adc_buffers):
            raise RuntimeError("ADC DMA buffers missing")
        adc1 = probe.memory_read16(adc_buffers[0], 3)
        currents = [adc1[0]] + [probe.memory_read16(p, 1)[0] for p in adc_buffers[1:]]
        print(f"Vbus={adc1[1] * 31 * 3.3 / 4096:.2f} V; A/B/C ADC={currents}")
        buf = read32(0x40020454)  # DMA2_CH5.MADDR，SPI1 RX
        if not (0x20000000 <= buf <= 0x20030000 - 8 and buf % 4 == 0):
            raise RuntimeError(f"SPI1 DMA 缓冲区地址异常：0x{buf:08X}")
        values = []
        for _ in range(32):
            check_bridge()
            # 只读一个完整的 32 位帧，CRC 校验后纳入统计。
            angle = decode(read32(buf))
            if angle is not None:
                values.append(angle)
            time.sleep(0.01)
        check_bridge()
        if not values:
            raise RuntimeError("32 次观测均无有效角度")
        mean, span = summarize(values)
        print(f"MOEN=0  CRC通过={len(values)}/32  主编码器均值={mean}  峰峰值={span} 码")
    finally:
        probe.close()


if __name__ == "__main__":
    main()
