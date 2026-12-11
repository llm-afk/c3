"""Dump the C3 system log partition through a live J-Link MCP session."""

import argparse
import asyncio
import json
import os
from pathlib import Path
import sys


LOG_ADDRESS = 0x0807A000
LOG_SIZE = 0x6000


async def fetch_flash(serial, mcp_dir):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    env = os.environ.copy()
    if mcp_dir:
        env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(mcp_dir), env.get("PYTHONPATH")]))
    server = StdioServerParameters(command=sys.executable, args=["-m", "jlink_mcp"], env=env)

    async with stdio_client(server) as streams, ClientSession(*streams) as client:
        await client.initialize()

        async def call(tool, **request):
            response = await client.call_tool(tool, {"request": request})
            if response.isError:
                raise RuntimeError(response.content[0].text)
            result = response.structuredContent or json.loads(response.content[0].text)
            if result.get("success") is False:
                raise RuntimeError(result)
            return result

        session = await call("session", action="open", chip="N32H473CE", serial_number=serial,
                             interface="SWD", architecture="cortex-m", speed_khz=2000)
        session_id = session["meta"]["session_id"]
        try:
            items = [
                dict(kind="memory", address=LOG_ADDRESS + offset, size=2048, width=32)
                for offset in range(0, LOG_SIZE, 2048)
            ]
            result = await call("read", action="read", session_id=session_id, consistency="live", items=items)
            if len(result["items"]) != len(items) or any("data" not in item for item in result["items"]):
                raise RuntimeError("Incomplete log partition read")
            return b"".join(bytes.fromhex(item["data"]["data_hex"]) for item in result["items"])
        finally:
            await call("session", action="close", session_id=session_id)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="Output path for the raw Flash dump")
    parser.add_argument("--serial", required=True, help="J-Link probe serial number")
    parser.add_argument("--mcp-dir", type=Path, help="Path to the local jlink-mcp checkout")
    args = parser.parse_args()
    try:
        image = asyncio.run(fetch_flash(args.serial, args.mcp_dir))
        if len(image) != LOG_SIZE:
            raise ValueError(f"Expected {LOG_SIZE} bytes, got {len(image)}")
        args.output.write_bytes(image)
    except (OSError, ValueError, RuntimeError, ModuleNotFoundError, ExceptionGroup) as error:
        parser.exit(1, f"导出日志失败：{error}\n")
    print(f"已导出 {len(image)} 字节到 {args.output}")


if __name__ == "__main__":
    main()
