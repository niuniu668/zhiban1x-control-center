# zhiban1x-control-center（v1.0.1）

智伴 1X（GS705B）**控制中心 v1.0** + **`mic_tee` 固件补丁（v1.0.1 含顶部触摸 `0x39` 防抖）** + **PC 虚拟麦克风**：一个仓库克隆即得 PyQt5 桌面 GUI、`sair` 4.2.6 `mic_tee` 补丁源码/预编译二进制/自回退包装脚本、`pc_mic_bridge`（ZMIC 逐帧解析 + 16k→48k 多相 FIR + VB-CABLE）与安全白名单体检脚本。

> 本仓库仅面向用户自有设备的个人学习与使用，非官方固件；不刷写 rootfs/bootloader。所有内容已脱敏：不含设备序列号、用户目录、私有 IP、密钥或用户录音。

---

## 1. 组件一览

| 目录 | 内容 |
|---|---|
| `zhiban-center/` | Windows 桌面控制中心（PyQt5）：设备总览、录音与虚拟麦、音乐台、AI 副屏、设备工具、快捷入口 |
| `robot-mic/` | `pc_mic_bridge.py`（adb-hexdump 无损接收 + WAV/raw/虚拟麦）、`safe_robot.ps1` 白名单体检/受控重启、`start_robot_mic.cmd`、`host-prototype/` 纯离线 C 原型与单测 |
| `firmware/mic-tee/` | `sair.patched`（v1.0.1）、`sair.wrapper.sh`、`sair.v426.golden`、v1.0.0 与 v1.0.1 补丁、补丁源码与宿主单测、`BUILD_AND_TEST.md` |
| `docs/` | 架构与安全、部署与回滚、虚拟麦设置、音质修复说明 |

## 2. 四仓生态总览

| 组件 | 所属仓库 | 说明 |
|---|---|---|
| 原厂基线 `sair` 4.2.6、`xwebd 1.6.3-loopback`、`boot_watchdog.sh`、`test.sh`、`use_limit_exhausted.mp3`、`xwebd_persist.conf` | [`zhiban1x-xiaozhi-base`](https://github.com/niuniu668/zhiban1x-xiaozhi-base) | 纯对话裁剪基线；本仓 `firmware/mic-tee/sair.v426.golden` 与其 `sair` 字节一致，仅作离线回滚副本 |
| `music-web` 服务端/前端、`sair_agent` | [`zhiban1x-xiaozhi-speaker`](https://github.com/niuniu668/zhiban1x-xiaozhi-speaker) | 音乐台 / 网络音响 |
| `dsh-display-bridge`、渲染器、`dsh_disp` v1.5.0 | [`zhiban1x-dsh-secondary-screen`](https://github.com/niuniu668/zhiban1x-dsh-secondary-screen) | DSH AI 副屏 |
| **`mic_tee` 补丁固件 + `sair.wrapper.sh` + `pc_mic_bridge.py` + `host-prototype` + `safe_robot.ps1` + 控制中心 GUI** | **本仓库** | 录音/虚拟麦克风与控制中心 |

## 3. 架构

```text
┌──────────────────────── 设备（GS705B / ARMv7 / uClibc）────────────────────────┐
│ mic 硬件 → audio_rec (SCHED_RR) → audio_dispatcher 回调 mic_tee_on_audio       │
│            抽取 mic0 + 3ch 残帧对齐 → 16KB 静态 BSS SPSC 环 (drop-new 不阻塞)   │
│            → mic_tee 线程 (SCHED_OTHER prio 0, 32KB 栈) → 127.0.0.1:19876       │
│            每帧 16B ZMIC 头 + 640B PCM (656B/帧)                                │
│            客户端连接期间原子 s_client_active=1 → 主循环暂停/恢复唤醒 feed       │
│ /var/upgrade/sair = sair.wrapper.sh → 连续 2 次短命自动切回 sair.v426.golden    │
└───────────────────────────────────────────────────────────────────────────────┘
                                    │ adb shell 'nc 127.0.0.1 19876 | hexdump -v -C'
                                    ▼
┌──────────────────────────── PC（Windows）─────────────────────────────────────┐
│ robot-mic/pc_mic_bridge.py                                                      │
│   ZmicParser（坏头重同步）→ WAV 16k/16-bit/mono / stdout-raw / VirtualMicSink   │
│   PolyphaseResampler 1:3 FIR (16 taps/phase, 320→960) → 48kHz stereo L=R        │
│   → VB-Audio Virtual Cable (WASAPI 2ch) → 目标软件选 CABLE Output               │
│                                                                                 │
│ zhiban-center/（PyQt5）── xwebd 127.0.0.1:8080 / music-web 18082 / 副屏 18085    │
│   ├─ 录音与虚拟麦：托管 pc_mic_bridge 子进程、电平、统计、WAV 试听              │
│   ├─ 音乐台：内嵌 18082 + 原生精简播放器降级 + 一键修复网络配置                  │
│   ├─ AI 副屏 / 设备工具（safe_robot 白名单）/ 快捷入口                           │
└─────────────────────────────────────────────────────────────────────────────────┘
```

更多细节：[`docs/ARCHITECTURE_AND_SAFETY.md`](docs/ARCHITECTURE_AND_SAFETY.md)。

## 4. 快速上手（PC 端）

### 4.1 前置

- Windows 10/11 + Python 3.10+（开发验证于 Python 3.12）
- Android Platform Tools（`adb`）在 `PATH` 中，或用 `ZHIBAN_ADB` 指定
- 可选：`sounddevice` + [VB-Audio Virtual Cable](https://vb-audio.com/Cable/)（虚拟麦克风）；`numpy`（离线自测）；`PyQt5`、`PyQtWebEngine`、`requests`、`Pillow`

```powershell
python -m pip install -r zhiban-center\requirements.txt
```

### 4.2 设备端准备（已有 `mic_tee` 补丁时）

把 `firmware/mic-tee/sair.wrapper.sh` 部署为 `/var/upgrade/sair`，`sair.patched`、`sair.v426.golden` 放入 `/var/upgrade/`（LF、755）。**已有 v1.0.0 wrapper 的设备升级到 v1.0.1 只需替换 `sair.patched`**，保留现有 wrapper、golden 与旧版备份；完整门槛、备份与回滚见 [`docs/DEPLOY_AND_ROLLBACK.md`](docs/DEPLOY_AND_ROLLBACK.md)。

### 4.3 启动控制中心

```powershell
# 方式 A：双击/运行
zhiban-center\start_zhiban_center.cmd
# 方式 B：生成桌面快捷方式
powershell -NoProfile -ExecutionPolicy Bypass -File zhiban-center\create_shortcut.ps1
# 方式 C：直接运行
python zhiban-center\main.py
```

环境变量（均可选）：`ZHIBAN_ADB`、`ZHIBAN_ADB_SERIAL`、`ZHIBAN_PYTHON`、`ZHIBAN_PYTHONW`、`ZHIBAN_ROBOT_MIC_DIR`、`ZHIBAN_MUSIC_CONFIG`、`ZHIBAN_SPEAKER_DIR`、`ZHIBAN_FRAME_DIR`。

### 4.4 启动虚拟麦克风（命令行）

```powershell
robot-mic\start_robot_mic.cmd
# 等价：
python robot-mic\pc_mic_bridge.py --transport adb-hexdump --port 19876 --virtual-mic --virtual-mic-device "CABLE Input"
```

在微信/Teams/Zoom/OBS/录音机等软件中把麦克风选为 **`CABLE Output (VB-Audio Virtual Cable)`**。推流期间设备唤醒自动暂停，停止后自动恢复。详见 [`docs/VIRTUAL_MIC_SETUP.md`](docs/VIRTUAL_MIC_SETUP.md)。

## 5. 固件制品与校验

| 文件 | 字节数 | SHA-256 |
|---|---:|---|
| `firmware/mic-tee/sair.patched`（v1.0.1） | 981,760 | `a6a0b4a57561cf533716a1531af96e7cb4c9cd8b6e39963cfc4a3b973169ba81` |
| `firmware/mic-tee/sair.wrapper.sh` | 1,381 | `a9030f6e5388fa8e325f976ac5829017a80e8c6edcdc656b6dd80e77c05effce` |
| `firmware/mic-tee/sair.v426.golden` | 977,640 | `483b393967d705bdb3c7ba0e37d55618281f0ce484c6e619f6883f9a0a5ceed6` |
| `firmware/mic-tee/sair_v426_mic_tee.patch`（v1.0.0 历史） | 2,931 | 见 `SHA256SUMS.txt` |
| `firmware/mic-tee/sair_v426_mic_tee_0x39.patch`（v1.0.1 完整） | 19,553 | `4ff17229c98b2831b8ee123c9ed19fd02325df98bdac281b7367d48d1891be4c` |
| `firmware/mic-tee/0x39_only.patch`（v1.0.1 增量） | 2,878 | `923fa6fd5a9e752871899225287cbc96ce89fa62e35ecf4e66be2b4ea918c716` |

- 源码基线为 `sair` **v4.2.6**；上游 `build.sh` 编译时自动递增 `.version`，因此 `sair.patched` 内嵌版本为 **4.2.7**，真机 `xwebd` 会回报 `"version": "4.2.7"`（符合预期）。
- **区分两个 4.2.7**：v1.0.0 与 v1.0.1 内嵌版本、文件大小、7 项 `DT_NEEDED` 与 176 个动态未定义符号均相同，须以 SHA-256 区分（旧 `f4903ad1…` / MD5 `c44666a4…`；新 `a6a0b4a5…` / MD5 `ff9246f7…`）；设备端无 `sha256sum`，仅能用 MD5 校验。
- v1.0.1 改动：顶部触摸 `0x39` 连发防抖（活跃态 1s 保护窗、关闭后 1.5s 保护窗，`Cleaning` 直接忽略），未改 ZMIC 协议、PC 接口或 GUI。详见 [`firmware/mic-tee/BUILD_AND_TEST.md`](firmware/mic-tee/BUILD_AND_TEST.md) §3.5。
- `sair.wrapper.sh` 为 LF 换行、无 BOM；`DISABLE_SAIR_PATCH` 可秒级软禁用；连续 2 次启动存活 <120s 自动切回 golden（抢在 `boot_watchdog.sh` 阈值 3 之前止损）。
- 校验：`Get-FileHash firmware\mic-tee\sair.patched -Algorithm SHA256` 或 `sha256sum -c SHA256SUMS.txt`。完整清单见 `MANIFEST.txt`。

### 回滚速查

```sh
# 一级：秒级软禁用（保留文件）
touch /var/upgrade/DISABLE_SAIR_PATCH && reboot
# 二级：还原原厂二进制
cp /var/upgrade/sair.v426.golden /var/upgrade/sair.tmp && chmod 755 /var/upgrade/sair.tmp && sync && mv /var/upgrade/sair.tmp /var/upgrade/sair && sync && reboot
```

## 6. 测试与验证

```powershell
# 控制中心离线单测（19 项，使用合成假数据）
$env:NO_PROXY='127.0.0.1,localhost'; $env:no_proxy='127.0.0.1,localhost'
python -m unittest discover -s zhiban-center\tests -v

# PC 桥接器离线自测（生成 WAV/管道/解析/重采样断言；会在脚本旁写 pc_bridge_selftest.log）
python firmware\mic-tee\tests\run_pc_bridge_selftest.py

# 宿主 C 原型（需要 gcc 或 zig）
robot-mic\host-prototype\test.cmd
```

真机验证摘要见 [`firmware/mic-tee/BUILD_AND_TEST.md`](firmware/mic-tee/BUILD_AND_TEST.md) 与 [`RELEASE_NOTES.md`](RELEASE_NOTES.md)。

## 7. 安全与隐私

- 控制中心只读优先；`/api/reboot`、`/api/poweroff`、`/api/logs/clean`、`/api/assistant/deploy|update|...` 等危险接口不会直接执行。
- 不向 `adb shell` 传含内层双引号的命令；不使用 `ps w`；不依赖 `adb forward`。
- `ws_token`、`navidrome_password`、`agent_key`、`frame.token` 在界面/日志/导出中掩码为 `前4***后4`。
- 仓库不含 `evidence/`、`recordings/`、`logs/`、`run/`、工具链、设备系统库、第三方安装包或任何真实密钥/录音。

## 8. 已知限制

- 真机 15 s 虚拟麦已验证 `underflows=0`；部分采集端在 WASAPI 共享模式下仍可能观察到 8 ms 级零空洞（bridge 自身无欠载）。
- `sair` VmRSS 约 10.8–11.2 MB，较早期基线高约 0.5 MB，180 s 采集期间基本恒定；未做长期泄漏试验。
- 唤醒词现场人声确认与长期稳定性需由设备持有者完成。
- 不包含交叉 SDK、设备库、VB-CABLE 驱动；复现构建需按 `BUILD_AND_TEST.md` 自备工具链与上游 v4.2.6 源码。
- **v1.0.1 限制 1**：5 条上游 `libmbedtls.a` 构建绝对路径继承自 v1.0.0/golden，非本次新引入；不含本机用户名/设备号/凭据。
- **v1.0.1 限制 2**：保护窗 1s/1.5s，持续 >1s 连发未覆盖，真机防抖手感未实测闭环；仅承诺拦截 200–500ms 间隔短时连发。
- **v1.0.1 限制 3**：设备端仅 MD5 校验（无 `sha256sum`），PC 侧 SHA-256 已知（`a6a0b4a5…`）。
- **v1.0.1 限制 4**：内嵌 4.2.7 与 v1.0.0 相同，须用 SHA-256 区分版本（旧 `f4903ad1…` / 新 `a6a0b4a5…`）。

## 9. 许可与致谢

MIT License，见 [`LICENSE`](LICENSE)。上游致谢与第三方组件边界见 [`NOTICE.md`](NOTICE.md)。
