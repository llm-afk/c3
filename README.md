# C3 关节驱动器

N32H473CEU8（Cortex-M4F @200 MHz）驱动器工程：双编码器（KTH7115）采样、20 kHz 电流环采样链路、FDCAN 通信与 FlashDB 参数存储。

## 目录

| 目录 | 内容 | 仓库 |
|---|---|---|
| `1.Hardware` | Altium 工程、原理图、PCB 图 | 本仓库 |
| `2.Firmware/c3_app` | 应用固件（FreeRTOS + 电机控制） | submodule → `llm-afk/c3_app` |
| `2.Firmware/c3_boot` | Boot 启动固件（完整 App 校验与暂存搬运） | submodule → `llm-afk/c3_boot` |
| 2.Firmware/common | Boot 与 App 共用的升级格式和校验 | 本仓库 |
| 3.Software | 固件打包与回归脚本 | 本仓库 |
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
make -C 2.Firmware/c3_boot
make -C 2.Firmware/c3_app
python 3.Software/inspect_bin.py 2.Firmware/c3_boot/build/c3_boot.bin
python 3.Software/inspect_bin.py 2.Firmware/c3_app/build/c3_app.bin
```

`.bin` 尾部追加 39 字节：构建时间、Git SHA-1、8 字节包类型标记、CRC32。用 `3.Software/inspect_bin.py` 可读出。

## Flash 分区（512 KiB，8 KiB 页）

| 地址范围 | 大小 | 角色 |
|---|---|---|
| `0x08000000-0x08008000` | 32 KiB | Boot |
| `0x08008000-0x08014000` | 48 KiB | 预留 |
| `0x08014000-0x08016000` | 8 KiB | 搬运请求页 |
| `0x08016000-0x08040000` | 168 KiB | App 运行区 |
| `0x08040000-0x0806A000` | 168 KiB | App 缓冲区 |
| `0x0806A000-0x08080000` | 88 KiB | `params`（FlashDB KV） |

## 烧录

通过 J-Link 写入各工程 `build` 目录中的 BIN，Boot 起始地址为 `0x08000000`，App 为 `0x08016000`。更新 App 时只写运行区，保留参数区。原 1.0.2 Boot 检查栈顶与复位向量后直接跳转。新版 Boot 每次启动都会检查完整 App 包及 CRC32，直接烧录须使用带尾包的 App BIN。新版 Boot 提供暂存搬运，具体兼容性及异常处理见 [Boot 说明](2.Firmware/c3_boot/README.md)。实板保留原 Boot，尚未完成搬运的硬件验证。

当前 [App](2.Firmware/c3_app/README.md) 上电后启动采样，功率桥保持关闭。主任务负责请求调度，Axis 负责快慢环计算。可在项目根目录运行 `python 2.Firmware/c3_app/tests/run.py` 做主机回归。

### 交互和验收

- [CAN 交互](2.Firmware/c3_app/README.md#can-交互) 说明 MC PDO5 帧、C3 SDO 操作和参数保存。以下原台架验收记录对应旧固件。
- 在根目录运行 `python -B 3.Software/verify_c3.py --compact` 构建 Boot 和 App，校验镜像、模拟升级并执行主机回归。输出在各工程的 `build/compact`。

- [系统验收记录](4.Doc/Axis/C3_系统验收_20261215.md) 分开记录板上测量、恢复参数和离线回归。[实机回放](4.Doc/Axis/C3_实机回放_20261215.html) 可在浏览器离线打开。
- 本工程包含两个固件子仓库。发布需同时保存子仓库修改和外层公共代码。工作区未提交的版本以实际 BIN 的 CRC32 和 SHA-256 识别，包尾 Git 哈希只标识构建时的 HEAD。

## 版本

固件版本记录见各自仓库的 `README.md`（`1.0.0` → `1.0.2`）。提交信息沿用「版本号」作为标题。
