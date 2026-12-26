# v1.0.1 — 顶部触摸 `0x39` 连发防抖（智伴控制中心 + mic_tee 补丁固件）

发布日期：2026-12-26

本 Release 在 v1.0.0 基础上修复顶部触摸 `0x39` 短时连发误关会话问题，提供更新后的 GS705B 用户态 `sair.patched` 与两份新补丁；PC 端虚拟麦克风桥接器、PyQt5 桌面控制中心、`sair.wrapper.sh` 与 `sair.v426.golden` 保持 v1.0.0 不变，未改 ZMIC 协议、PC 接口或 GUI 功能，保留 `v1.0.0` 标签与附件。

## 本次修复范围

- 活跃态（`Connecting`/`Listening`/`Speaking`）：距按钮唤醒或新会话启动 `<1000 ms`、或距上次顶部关闭 `<1500 ms` 时忽略 `0x39` 关闭消息；`Cleaning` 直接忽略。
- 非活跃态：先检查关闭后 1500 ms、清理后 2000 ms、按钮后 2000 ms，全部通过才更新按钮时间。
- 针对 200–500ms 间隔的短时连发风暴；被忽略的消息**不延长** 1s 保护窗。
- 两条补丁路线重放得到相同源码树：干净 v4.2.6 基线 + `sair_v426_mic_tee_0x39.patch`（首选），或已有 v1.0.0 `files/` + `sair_v426_mic_tee.patch` + `0x39_only.patch`（增量）。

## 升级与回滚

**已有 v1.0.0 wrapper 的设备**：仅需原子替换 `/var/upgrade/sair.patched`（`.staging` 中转 + MD5 核对），保留 `sair.wrapper.sh`、`sair.v426.golden` 与现有 `sair.patched.prev…` 旧版备份。首次安装仍按 `docs/DEPLOY_AND_ROLLBACK.md` §2–§4 执行完整 G1–G5 门槛。

```sh
# 一级：秒级软禁用（保留文件，不改二进制）
touch /var/upgrade/DISABLE_SAIR_PATCH && reboot

# 二级：原子还原原厂二进制
md5sum /var/upgrade/sair.v426.golden   # 必须为 3b0304f426c52eaace2b83277c1b2465
cp /var/upgrade/sair.v426.golden /var/upgrade/sair.tmp && chmod 755 /var/upgrade/sair.tmp && sync && mv /var/upgrade/sair.tmp /var/upgrade/sair && sync && reboot

# 回退至 v1.0.0 补丁版：用已保留的 sair.patched.prev… 原子替换，核对 MD5 c44666a4938258555e31cda94ab9cf26

# 三级：PC 端清理
adb forward --remove tcp:19876
```

**命名红线**：不得创建 `sair_new`、`sair_backup`、`sair_old`；不得覆盖 `/var/upgrade/test.sh`；不得用 Zig 编译声称可上机的 `sair`。

## 版本辨认（重要）

- 上游基线为 `sair` **v4.2.6**；`build.sh` 在编译时自动递增 `.version`，因此 v1.0.0 与 v1.0.1 的 `sair.patched` 内嵌版本**均为 4.2.7**，真机 `xwebd` 均回报 `"version": "4.2.7"`，文件大小同为 981,760 B。
- **必须用 SHA-256 区分版本**：v1.0.0 旧版 `f4903ad1…`（MD5 `c44666a4938258555e31cda94ab9cf26`）/ v1.0.1 新版 `a6a0b4a5…`（MD5 `ff9246f7716ed82d635dae17e49daa91`）。
- 静态 ABI 未变：7 项 `DT_NEEDED`、176 个动态未定义符号一致，无新增 ABI 依赖；相对 v1.0.0 `.text` +248 B、`.rodata` +88 B、`.bss` +8 B。
- `sair.v426.golden` 与 `zhiban1x-xiaozhi-base` 仓库的 `sair`（v4.2.6）字节级一致，仅作离线回滚副本。

## 资产清单与 SHA-256

| 资产 | 字节数 | SHA-256 |
|---|---:|---|
| `sair.patched` | 981,760 | `a6a0b4a57561cf533716a1531af96e7cb4c9cd8b6e39963cfc4a3b973169ba81` |
| `sair_v426_mic_tee_0x39.patch` | 19,553 | `4ff17229c98b2831b8ee123c9ed19fd02325df98bdac281b7367d48d1891be4c` |
| `0x39_only.patch` | 2,878 | `923fa6fd5a9e752871899225287cbc96ce89fa62e35ecf4e66be2b4ea918c716` |
| `sair.wrapper.sh` | 1,381 | `a9030f6e5388fa8e325f976ac5829017a80e8c6edcdc656b6dd80e77c05effce` |
| `SHA256SUMS.txt` | — | 全部签出交付件 SHA-256 列表（见文件内） |
| `MANIFEST.txt` | — | 交付文件字节数/MD5/SHA-256/换行符/来源（见文件内） |

仓库内保留 `sair.v426.golden`（977,640 B，`483b393967d705bdb3c7ba0e37d55618281f0ce484c6e619f6883f9a0a5ceed6`）与历史补丁 `sair_v426_mic_tee.patch`（2,931 B，`fa9394c4ac7dd37397b2561430850f954feeff56fcffff620e262fee77ec69c4`），不重复附发。

## 实测与验证范围

- 离线：两份新补丁 `git apply --check -p1` 与反向检查均 `rc=0`；完整补丁与增量补丁重放得到相同源码树（169 个文件）。新旧补丁版各 176 个动态未定义符号，逐名一致，无新增 ABI 依赖。
- 离线：控制中心单测 19/19、PC 桥接离线自测 ALL PASS、宿主 C 原型 49/49、`mic_tee` 宿主单测 23/23（与 v1.0.0 相同，本次未改对应源码）。
- 表达式核对：活跃态 45 组、Idle 9 组、Cleaning 5 组共 59 组保护窗判定符合 1s/1.5s 规格；未执行固件或完整状态机。
- 真机：v1.0.0 的 Gate 1（3 分钟 WAV）与 Gate 2（15 s 虚拟麦）结论沿用；v1.0.1 固件已构建并做短时启动健康采样（存活标志、Idle、启动崩溃计数 0），**未做主动连发/喊话试验**。

## 已知限制

1. **上游构建绝对路径**：5 条上游 `libmbedtls.a` 构建绝对路径继承自 v1.0.0/golden，非本次新引入；与预编译 `libmbedtls.a` 完全相同，不含本机用户名/设备号/凭据。重编静态库会改变已真机验收二进制哈希，故保留原样并如实披露。
2. **防抖边界**：保护窗固定 1s/1.5s，持续 >1s 的连发未覆盖，真机防抖手感未实测闭环。本次只覆盖 200–500ms 间隔的短时连发风暴，不宣称彻底解决所有连发。
3. **设备端校验**：设备端仅 MD5 校验（BusyBox 无 `sha256sum`），PC 侧 SHA-256 已知；新 `sair.patched` MD5 `ff9246f7716ed82d635dae17e49daa91`。
4. **版本辨认**：内嵌 4.2.7 与 v1.0.0 相同，须用 SHA-256 区分版本（旧 `f4903ad1…` / 新 `a6a0b4a5…`）。

其余沿用 v1.0.0 限制：旧版 `channels=1` 录下的 AAC 不可可靠还原；WASAPI 共享模式个别采集端可能观察到 8 ms 级零空洞；`sair` VmRSS 约 10.8–11.2 MB，未做长期泄漏与 >72h 稳定性试验；唤醒词现场人声确认需由设备持有者完成；不分发交叉 SDK、设备库、VB-CABLE 驱动或上游源码树。

## 许可

MIT License（见 `LICENSE`）；上游致谢与第三方边界见 `NOTICE.md`。

---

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

## v1.0.0 已知限制（v1.0.1 新增限制见文首）
- 旧版用 `channels=1` 写 VB-CABLE 录下的 AAC 文件带交错指纹与周期零空洞，不可可靠还原，需重录。
- WASAPI 共享模式 + 部分采集端个别运行中可能观察到 8 ms 级零空洞（bridge 自身 `underflows=0`）。
- `sair` VmRSS 约 10.8–11.2 MB，较早期基线高约 0.5 MB，180 s 采集期间基本恒定；未做长期泄漏试验。
- 唤醒词现场人声确认与 >72h 长期稳定性未在仓库记录中闭环。
- 仓库不分发交叉 SDK、原厂系统库、VB-CABLE 驱动、`adb`、FFmpeg 或上游 v4.2.6 源码树；复现构建请阅 `firmware/mic-tee/BUILD_AND_TEST.md` 与 `NOTICE.md`。

## 许可

MIT License（见 `LICENSE`）；上游致谢与第三方边界见 `NOTICE.md`。
