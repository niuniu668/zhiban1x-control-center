# v1.0.0 — 智伴控制中心 + mic_tee 补丁固件 + 虚拟麦克风

发布日期：2026-12-25

首版发布。本 Release 提供 GS705B 用户态 `mic_tee` 补丁的预编译制品与源码、PC 端虚拟麦克风桥接器，以及 PyQt5 桌面控制中心。

## 资产清单与 SHA-256

| 资产 | 字节数 | SHA-256 |
|---|---:|---|
| `sair.patched` | 981,760 | `f4903ad12a53e57503cab91a4c3fa03f3980250d42f0958d2396b312e1c507bd` |
| `sair.wrapper.sh` | 1,381 | `a9030f6e5388fa8e325f976ac5829017a80e8c6edcdc656b6dd80e77c05effce` |
| `sair.v426.golden` | 977,640 | `483b393967d705bdb3c7ba0e37d55618281f0ce484c6e619f6883f9a0a5ceed6` |
| `sair_v426_mic_tee.patch` | 2,931 | 见 `SHA256SUMS.txt` |
| `SHA256SUMS.txt` | — | 全部关键交付件 SHA-256 列表 |
| `MANIFEST.txt` | — | 交付文件字节数/MD5/SHA-256/换行符/来源 |

MD5 参考：`sair.patched = c44666a4938258555e31cda94ab9cf26`、`sair.v426.golden = 3b0304f426c52eaace2b83277c1b2465`、`sair.wrapper.sh = a41cfa095e75ced254c5c2b9d2c52ba1`。

## 版本号说明（重要）

- 上游基线为 `sair` **v4.2.6**；其 `build.sh` 在编译时自动递增 `.version`，因此基于 v4.2.6 源码 + 补丁构建的 `sair.patched` 内嵌版本为 **4.2.7**，真机 `xwebd` 会回报 `"version": "4.2.7"`。这是预期行为，不是误刷入其它版本。
- `sair.v426.golden` 与 `zhiban1x-xiaozhi-base` 仓库的 `sair`（v4.2.6）字节级一致，仅作离线回滚副本。

## 主要功能

- **`mic_tee` 固件补丁**：不退出 `sair`，通过 `audio_dispatcher` 回调抽取 mic0（3ch 残帧对齐），经 16 KB 静态 BSS SPSC 环与 `SCHED_OTHER` 线程在设备 `127.0.0.1:19876` 输出逐帧 `ZMIC`（16 B 头 + 640 B PCM，656 B/帧）；PC 连接期间自动暂停唤醒，断开后恢复。
- **两级自回退 wrapper**：`DISABLE_SAIR_PATCH` 秒级软禁用；连续 2 次启动存活 <120s 自动切回 golden（抢在 `boot_watchdog.sh` 阈值 3 之前止损）；不产生 `sair_new`/`sair_backup`。
- **PC 虚拟麦克风**：`robot-mic/pc_mic_bridge.py` 通过 `adb shell 'nc 127.0.0.1 19876 | hexdump -v -C'` 无损接收 PCM，`ZmicParser` 抗丢帧/坏头重同步；可选 WAV 落盘、`--stdout-raw` 管道、VB-CABLE 虚拟麦（WASAPI 2ch、1:3 多相 FIR 16k→48k、150 ms 预缓冲）。
- **控制中心 v1.0**：PyQt5 GUI 集成设备总览、录音与虚拟麦、音乐台（WebEngine + 原生降级）、AI 副屏、安全工具与快捷入口；配置全面环境变量化，测试使用合成假数据。

## 验证摘要

- 控制中心离线单测：**19/19 PASS**（设置 `NO_PROXY=127.0.0.1,localhost`）。
- PC 桥接离线自测 `run_pc_bridge_selftest.py`：**ALL PASS**（`rc=0`），覆盖 440 Hz WAV/FFT、坏头重同步、部分头、hexdump 解码、线性/多相重采样、单声道→立体声、WASAPI 端点解析、虚拟麦缺省降级。
- 宿主 C 原型：`passes=49 failures=0 -> ALL PASS`；`mic_tee` 宿主单测：`passes=23 failures=0 -> ALL PASS`。
- 交叉编译 ABI：未改 4.2.6 重编与 golden 字节级一致（MD5 `3B0304F426C52EAACE2B83277C1B2465`，172 个 UND 完全一致）；`sair.patched` 仅新增 4 个标准 POSIX/uClibc UND（`pthread_attr_setinheritsched`、`pthread_attr_setschedparam`、`pthread_attr_setschedpolicy`、`send`），全部命中设备原生库导出表；无 `time64`/`GLIBC`/`__xstat`/`__atomic_*_8`/`libatomic`。
- 真机验证（维护者自有设备）：Gate 1 3 分钟 WAV `frames=8995 drop=1 pcm_bytes=5756800 resyncs=0 bad_headers=0 reconnects=0`（16000/16/mono、179.900 s、RMS 44.66）；Gate 2 15 s 虚拟麦 `frames=746 drop=1 pcm_bytes=477440 resyncs=0 bad_headers=0 reconnects=0`、`underflows=0 overflow_bytes=0`、`rc=0`。
- 音质修复：WASAPI 1ch 440 Hz 回环实测约 840 Hz（2× 变调）；改为 2ch + 多相 FIR 后 440.0 Hz、RMS 5656.9（理论 5656.85）。

## 部署与三级回滚

完整门槛、备份与灰度步骤见 `docs/DEPLOY_AND_ROLLBACK.md`。摘要：

```sh
# 一级：秒级软禁用（保留文件，不改二进制）
touch /var/upgrade/DISABLE_SAIR_PATCH && reboot

# 二级：原子还原原厂二进制
md5sum /var/upgrade/sair.v426.golden   # 必须为 3b0304f426c52eaace2b83277c1b2465
cp /var/upgrade/sair.v426.golden /var/upgrade/sair.tmp && chmod 755 /var/upgrade/sair.tmp && sync && mv /var/upgrade/sair.tmp /var/upgrade/sair && sync && reboot

# 三级：PC 端清理
adb forward --remove tcp:19876
```

**命名红线**：不得创建 `sair_new`、`sair_backup`、`sair_old`；不得覆盖 `/var/upgrade/test.sh`；不得用 Zig 编译声称可上机的 `sair`。

## 已知限制

- 旧版用 `channels=1` 写 VB-CABLE 录下的 AAC 文件带交错指纹与周期零空洞，不可可靠还原，需重录。
- WASAPI 共享模式 + 部分采集端个别运行中可能观察到 8 ms 级零空洞（bridge 自身 `underflows=0`）。
- `sair` VmRSS 约 10.8–11.2 MB，较早期基线高约 0.5 MB，180 s 采集期间基本恒定；未做长期泄漏试验。
- 唤醒词现场人声确认与 >72h 长期稳定性未在仓库记录中闭环。
- 仓库不分发交叉 SDK、原厂系统库、VB-CABLE 驱动、`adb`、FFmpeg 或上游 v4.2.6 源码树；复现构建请阅 `firmware/mic-tee/BUILD_AND_TEST.md` 与 `NOTICE.md`。

## 许可

MIT License（见 `LICENSE`）；上游致谢与第三方边界见 `NOTICE.md`。
