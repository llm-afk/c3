# C3 关节驱动器

N32H473CEU8（Cortex-M4F @200 MHz）驱动器工程：双编码器（KTH7115）采样、20 kHz 电流环采样链路、FDCAN 通信与 FlashDB 参数/日志。

## 目录

| 目录 | 内容 | 仓库 |
|---|---|---|
| `1.Hardware` | Altium 工程、原理图、PCB 图 | 本仓库 |
| `2.Firmware/c3_app` | 应用固件（FreeRTOS + 电机控制） | submodule → `llm-afk/c3_app` |
| `2.Firmware/c3_boot` | Boot 启动固件（向量表校验与跳转） | submodule → `llm-afk/c3_boot` |
| `3.Software` | 构建与调试辅助脚本 | 本仓库 |
| `4.Doc` | 芯片/编码器手册、电机参数 | 本仓库 |

## 获取代码

```powershell
git clone --recurse-submodules git@github.com:llm-afk/c3.git
```

已 clone 后补充子模块：

```powershell
git submodule update --init --recursive
git submodule update --remote          # 拉取子模块远端最新提交
```

## 工具链

| 组件 | 版本 | 用途 |
|---|---|---|
| Arm GNU Toolchain (`arm-none-eabi-*`) | 15.3.rel1 | 交叉编译 |
| GNU Make | 4.x | 构建 |
| Python | 3.x | `3.Software/package_bin.py` 生成固件尾包 |
| SEGGER J-Link 软件 | 9.42+ | 烧录与调试（`JLink.exe` / `JLink_x64.dll`） |

## 构建

目录结构必须保持 `2.Firmware/c3_app`、`2.Firmware/c3_boot` 与 `3.Software` 的相对位置不变：两个 Makefile 通过 `../../3.Software/package_bin.py` 打包，路径写死。

```powershell
cd 2.Firmware/c3_boot ; make      # -> build/c3_boot.bin（上限 32 KiB）
cd 2.Firmware/c3_app  ; make      # -> build/c3_app.bin （上限 168 KiB）
```

`.bin` 尾部追加 39 字节：构建时间、Git SHA-1、8 字节预留、CRC32。用 `3.Software/inspect_bin.py` 可读出。

## Flash 分区（512 KiB，8 KiB 页）

| 地址范围 | 大小 | 角色 |
|---|---|---|
| `0x08000000-0x08008000` | 32 KiB | Boot |
| `0x08008000-0x08016000` | 56 KiB | 预留 |
| `0x08016000-0x08040000` | 168 KiB | App 运行区 |
| `0x08040000-0x0806A000` | 168 KiB | App 缓冲区 |
| `0x0806A000-0x0807A000` | 64 KiB | `params`（FlashDB KV） |
| `0x0807A000-0x08080000` | 24 KiB | `log`（FlashDB TSDB） |

## 烧录

```powershell
# J-Link Commander
JLink.exe -CommanderScript flash_c3.jlink
```

也支持通过 `llm-afk/jlink-mcp`（MCP 调试服务）烧录与在线调试。

## 版本

固件版本记录见各自仓库的 `README.md`（`1.0.0` → `1.0.2`）。提交信息沿用「版本号」作为标题。
