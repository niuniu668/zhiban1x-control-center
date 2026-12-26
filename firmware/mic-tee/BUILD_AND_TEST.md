# mic-tee 离线构建与测试说明（v4.2.6 基线 / v1.0.1 0x39 防抖补丁）

> 范围：离线构建、宿主机测试、交叉编译 ABI 体检与真机验证摘要。
> 本仓库只分发**预编译固件制品**（`sair.patched`、`sair.v426.golden`、`sair.wrapper.sh`）及对应源码/补丁/测试；**不包含**交叉工具链与设备库，也不包含任何终端用户数据。

## 1. 交付物清单

| 路径 | 说明 |
|---|---|
| `files/include/mic_tee.h` | `mic_tee` 新头文件（v4.2.6 补丁新增） |
| `files/src/mic_tee.c` | `mic_tee` 源文件：静态 BSS 16KB SPSC + 3ch 残帧对齐 + POSIX TCP 19876 + 显式 `SCHED_OTHER` |
| `sair_v426_mic_tee.patch` | 针对 v4.2.6 `src/main.c` 与 `build.sh` 的标准 `diff -u` 补丁 |
| `sair_v426_mic_tee_0x39.patch` | **v1.0.1 完整补丁**（19,553 B）：干净 v4.2.6 基线 + `mic_tee` + 顶部触摸 `0x39` 防抖，首选路线；SHA-256 `4ff17229c98b2831b8ee123c9ed19fd02325df98bdac281b7367d48d1891be4c` |
| `0x39_only.patch` | **v1.0.1 增量补丁**（2,878 B）：仅给已应用 v1.0.0 `files/` 与 `sair_v426_mic_tee.patch` 的源码树；SHA-256 `923fa6fd5a9e752871899225287cbc96ce89fa62e35ecf4e66be2b4ea918c716` |
| `sair.wrapper.sh` | LF 换行两级自回退 wrapper（退出码阈值 2；保护 `test.sh`/`xwebd`；不产生 `sair_new`） |
| `tests/test_mic_tee_host.c` | `mic_tee.c` 宿主单测（3ch 残帧、连接/断开通知、重连、自愈守卫、慢消费丢帧） |
| `tests/run_pc_bridge_selftest.py` | `robot-mic/pc_mic_bridge.py` 离线自测脚本 |
| `sair.patched` | **v1.0.1** 交叉编译产物，981,760 B，MD5 `ff9246f7716ed82d635dae17e49daa91`，SHA-256 `a6a0b4a57561cf533716a1531af96e7cb4c9cd8b6e39963cfc4a3b973169ba81`；与 v1.0.0 内嵌版本同为 4.2.7，**必须用 SHA-256 区分** |
| `sair.v426.golden` | 原厂基线副本，977,640 B，SHA-256 `483b393967d705bdb3c7ba0e37d55618281f0ce484c6e619f6883f9a0a5ceed6` |
| `sair.wrapper.sh` | 1,381 B，SHA-256 `a9030f6e5388fa8e325f976ac5829017a80e8c6edcdc656b6dd80e77c05effce` |

## 2. 宿主机原型（`robot-mic/host-prototype/`）

- 协议唯一标准：每个 640B PCM 帧前均带 16B `ZMIC` 头（线上 656B/帧），见 `robot-mic/host-prototype/README.md`。
- 32-bit SPSC 原子计数（无 `libatomic`/64-bit 原子依赖）；`mic_stream.c` 单调时钟 + 实例内缓冲。
- Windows：`robot-mic\host-prototype\test.cmd`（优先 `%CC%`/`gcc`，回退 `%ZIG%`/`zig cc`）→ `SUMMARY: passes=49 failures=0 -> ALL PASS`，exit code `0`。
- 用 `zig cc` 手动编译同样 `passes=49 failures=0`、exit code `0`。

## 3. 补丁与 `mic_tee.c` 约束核对

### 3.1 补丁应用（隔离副本）

```sh
cp -a <v4.2.6-src>/device/assistant stage_patched
cp files/include/mic_tee.h stage_patched/include/
cp files/src/mic_tee.c    stage_patched/src/
patch -p1 -d stage_patched < sair_v426_mic_tee.patch   # 预期 rc=0
```

补丁对 v4.2.6 原版 `src/main.c`（LF）与 `build.sh` 均干净应用；补丁内 GBK 中文上下文按原字节保留。

### 3.2 关键约束

- 静态 BSS `s_ring_buf[16384]`、SPSC 32-bit `__atomic_*`、零 `malloc`；环满整批丢弃不阻塞。
- `mic_tee_on_audio` 无客户端立即返回；`s_residual[2]` 做 3ch（2mic+1ref）整帧对齐，按 320 样本（640B）整帧入队，抽取 `data[i*3+0]`（mic0）。
- 客户端连入/断开边沿递增原子 `s_client_gen`，回调线程据此重置残帧状态，避免跨线程改写回调私有状态。
- TCP 线程：`pthread_attr_setinheritsched(PTHREAD_EXPLICIT_SCHED)` + `SCHED_OTHER` + `sched_priority=0` + 32KB 栈 + `prctl(PR_SET_NAME, "mic_tee")`；`127.0.0.1:19876`、`poll()`、`TCP_NODELAY`、`O_NONBLOCK`、`MSG_NOSIGNAL`、`CLOCK_MONOTONIC` 500ms 慢客户端踢出。
- 唤醒解耦：`mic_tee` 只维护原子 `s_client_active` 并向主循环 `self_pipe[1]` 写 1 字节通知；主循环 `mic_tee_sync_wakeup()` 调用 `wakeup_pause_feed`/`wakeup_resume_feed`，并在 `main.c` 自愈条件中增加 `&& !mic_tee_is_client_active()`；退出先 `audio_dispatcher_unregister` 再 `mic_tee_stop()` + join。

### 3.3 宿主单测（Windows / MinGW GCC 或 zig cc）

```powershell
# 示例：CC 指向 gcc.exe
& $CC -std=gnu11 -O2 -Wall -Wextra -Werror `
  -Ifiles/include files/src/mic_tee.c tests/test_mic_tee_host.c `
  -o tests/test_mic_tee_host.exe -lws2_32 -lpthread -lm
& .\tests\test_mic_tee_host.exe
```

实测：编译 `rc=0`（零警告），运行 `rc=0`，`SUMMARY: passes=23 failures=0 -> ALL PASS`。
覆盖：无客户端回调快速返回、连接/断开/重连 3 次通知边沿、3ch 不等长批次（7/5/1/11/2/4/13/3）残帧对齐后 440Hz mic0 逐样本校验、唤醒自愈守卫、慢消费满环丢帧不阻塞。

### 3.4 `sair.wrapper.sh` 离线干跑

以 mock `sair.patched`（exit 1）与 `sair.v426.golden`（echo GOLDEN）执行：

```text
run 1 -> PATCHED (rc=1, crash=0, disable=no)
run 2 -> PATCHED (rc=1, crash=1, disable=no)
run 3 -> GOLDEN  (rc=0, crash=2, disable=yes)
test.sh 内容不变，未生成 sair_new/sair_backup
```

可通过 `SAIR_WRAPPER_UPG=<dir>` 与 `SAIR_WRAPPER_NO_ALIVE_TIMER=1` 在 PC 上复现；真机默认 `UPG=/var/upgrade`。

### 3.5 v1.0.1 顶部触摸 `0x39` 防抖补丁路线

两条路线二选一，**不要混合**（完整补丁已包含 `files/include/mic_tee.h` 与 `files/src/mic_tee.c`，应用前不要预拷 `files/`）：

```sh
# 路线 A（推荐）：干净 v4.2.6 基线 + 完整补丁
cp -a <v4.2.6-src>/device/assistant stage_039
patch -p1 -d stage_039 < sair_v426_mic_tee_0x39.patch   # 预期 rc=0

# 路线 B：已有 v1.0.0 的 files/ + sair_v426_mic_tee.patch 源码树 + 增量补丁
patch -p1 -d stage_mic_tee < 0x39_only.patch             # 预期 rc=0
```

两条路线重放后得到完全一致的源码树。补丁仅涉及 `build.sh`、`include/app_context.h`、`src/main.c`（完整补丁另含 `include/mic_tee.h`、`src/mic_tee.c`），均为 UTF-8 LF、无 BOM；上下文中的 GBK 中文注释按原字节保留，`.gitattributes` 已对两份新补丁设置 `whitespace=-blank-at-eol`。

**保护窗逻辑**：`Connecting`/`Listening`/`Speaking` 中，距按钮唤醒或新会话启动 `<1000 ms`、或距上次顶部关闭 `<1500 ms` 时忽略顶部 `0x39` 关闭消息；`Cleaning` 直接忽略。非活跃态先检查关闭后 1500 ms、清理后 2000 ms、按钮后 2000 ms 再更新按钮时间。被忽略的消息**不延长** 1 s 保护窗；持续超过 1 s 的连发不在本次覆盖范围内。

**版本辨认（双哈希）**：v1.0.0 与 v1.0.1 内嵌版本均为 `4.2.7`，长度同为 981,760 B，文件内嵌 4.2.7 字符串与 7 项 `DT_NEEDED`、176 个动态未定义符号均相同（相对 golden 仅沿用 `pthread_attr_setinheritsched`、`pthread_attr_setschedparam`、`pthread_attr_setschedpolicy`、`send`；相对 v1.0.0 `.text` +248 B、`.rodata` +88 B、`.bss` +8 B，**无新增 ABI 依赖**）。仅可用 SHA-256 区分：

| 版本 | 内嵌版本 | MD5 | SHA-256 前缀 |
|---|---|---|---|
| v1.0.0 旧 `sair.patched` | 4.2.7 | `c44666a4938258555e31cda94ab9cf26` | `f4903ad1…` |
| v1.0.1 新 `sair.patched` | 4.2.7 | `ff9246f7716ed82d635dae17e49daa91` | `a6a0b4a5…` |
| `sair.v426.golden` | 4.2.6 | `3b0304f426c52eaace2b83277c1b2465` | `483b3939…` |

## 4. PC 端 `pc_mic_bridge.py`

- 仅 Python 3.12 标准库为核心，可选 `sounddevice`。逐帧解析 16B `ZMIC` 头（`<4sIHHI`：magic + u32 `sample_rate` + u16 `channels` + u16 `bits` + u32 `payload_bytes`，小端），校验 `16000/1/16` 与 `0 < payload_bytes <= 2048`；统计 `frames/drop/bytes/fps`，断线指数退避重连（0.5s→4s）。
- 默认不调用 adb；`--transport adb-hexdump` 通过 `adb shell 'nc 127.0.0.1 19876 | hexdump -v -C'` 无损接收 PCM（避免 PTY ONLCR 与 `adb forward` 限制）。
- 参数：`--host/--port`（默认 `127.0.0.1:19876`）、`--wav <path>`、`--stdout-raw`（裸 PCM 到 stdout，日志全走 stderr）、`--duration`、`--virtual-mic`（`CABLE Input`，缺 `sounddevice` 时给出安装提示且不阻塞主功能）、`--mock`（本地 440Hz/16kHz/16bit/mono ZMIC 生成器，不连真实设备）、`--connect-timeout`/`--recv-timeout`/`--reconnect-delay`。
- `--mock --wav` 实测：WAV 16000 Hz/16-bit/mono、3.000s、峰值 440.000 Hz、PCM 中无 `ZMIC` 头混入。
- `--stdout-raw` 管道：Windows PowerShell 5.1 必须经 `cmd /c` 管道到 `ffmpeg -f s16le -ar 16000 -ac 1`，实测 `rc=0`、峰值 440.066 Hz。
- 离线自测：`python firmware\mic-tee\tests\run_pc_bridge_selftest.py` → `RESULT: ALL PASS (offline, no adb/device access)`，`rc=0`；含坏头重同步、`--virtual-mic` 降级、`--stdout-raw` 管道测试。

## 5. 交叉编译与 ABI 对齐（Gate G1/G2）

### 5.1 工具链

使用与社区 4.2.6 同源的 `arm-buildroot-linux-uclibcgnueabi` SDK（Buildroot 2019.05-rc2，GCC 7.4.0；`libc.so.0`/`ld-uClibc.so.0`、soft-float、无 `time64`）。下载并执行 `relocate-sdk.sh` 后设置 `SDK_PATH`/`SYSROOT`/`CC`/`STRIP`/`PATH`。**本仓库不包含 SDK**。

### 5.2 Gate G1：未修改基线重编

- 隔离副本中 `bash build.sh`（`SDK_PATH=...`），产物 `977,640 B`，MD5 `3B0304F426C52EAACE2B83277C1B2465`，与 `sair.v426.golden` 字节级一致。
- ABI 核对：`ELF32/ARM/EXEC`、`Flags: 0x5000200, Version5 EABI, soft-float ABI`、`Tag_CPU_name: Cortex-A5`、`Tag_CPU_arch: v7`；interpreter `/lib/ld-uClibc.so.0`；7 项 `DT_NEEDED`；`nm -D -u` 172 个 UND 集合 diff 为空；无 `time64`/`GLIBC`/`__xstat`/`__atomic_*_8`。

### 5.3 Gate G2：补丁版构建与符号体检

- `mic_tee.c` 以 `-std=gnu11 -Os -g0 -mcpu=cortex-a5 -mfloat-abi=soft --sysroot=$SYSROOT -D_GNU_SOURCE -Wall -Wextra -Werror` 交叉编译，`rc=0` 零警告；24 个 UND 符号全部在设备 `libc.so.0`/`libpthread.so.0` 等原生库导出表中（0 缺失）。
- `patch -p1` + `bash build.sh`：`PATCH_RC=0`、`PATCHED_BUILD_RC=0`，产物 `sair.patched` 981,760 B（较 golden +4,120 B；`.bss` +17,088 B）。
- `nm -D -u`：172 → 176（新增 `pthread_attr_setinheritsched`、`pthread_attr_setschedparam`、`pthread_attr_setschedpolicy`、`send`；移除 0）；全部命中设备库导出表。无禁用符号（`time64`/`GLIBC`/`__xstat`/`__atomic_*_8`/`libatomic`）。

## 6. 真机验证摘要（已授权执行）

> 真机测试由项目维护者在本机完成，以下为结论性摘要，不含个人路径与设备序列号。

- **受控重启与健康清零**：受控 `sync && reboot` 后 `crash_count=0`、状态 `Idle`、`dsh_disp pull ok`、`test.sh` 未变。
- **G5a（golden + wrapper，`DISABLE_SAIR_PATCH` 置位）**：wrapper 日志 `DISABLE_SAIR_PATCH present -> exec golden`，无禁名文件。
- **G5b（切 `sair.patched`）**：wrapper 日志 `exec patched`（无 short-boot/fallback）；`mic_tee started (127.0.0.1:19876, SCHED_OTHER prio0)`、`唤醒检测已启动`；`sair` 运行稳定。
- **Gate 1（真机 3 分钟 WAV，`--transport adb-hexdump`）**：`frames=8995 drop=1 pcm_bytes=5756800 resyncs=0 bad_headers=0 reconnects=0`；WAV 16000 Hz/16-bit/mono、179.900 s、RMS 44.66、无 `ZMIC` 头混入。
- **Gate 2（虚拟麦端到端，修复后最终版）**：`--transport adb-hexdump --virtual-mic --duration 15` → 日志 `@ 48000 Hz stereo (PolyphaseResampler, 150 ms prebuffer)`、`closing (underflows=0, overflow_bytes=0)`、`frames=746 drop=1 pcm_bytes=477440 resyncs=0 bad_headers=0 reconnects=0`，`rc=0`。
- **唤醒暂停**：推流开始设备日志 `[WAKEUP] 音频输入已暂停`，结束后 `[WAKEUP] 音频输入已恢复`；期间状态保持 `Idle`，无误唤醒。
- **端口冲突提示**：部分 PC 上 `127.0.0.1:19876` 可能被其它程序占用，宿主测试可临时改端口复跑；`--transport adb-hexdump` 不在 PC 端监听 19876，不受影响。

## 7. 虚拟麦与音质修复要点

- VB-CABLE 的 WASAPI 端点实际为 2 声道 48 kHz；早期版本用 `RawOutputStream(channels=1)` 导致样本交错、2× 变调与相位跳变。
- 修复：`SinkSet` 以 `channels=2` 打开 WASAPI（L/R 同数据）；`PolyphaseResampler` 1:3 多相 FIR（16 taps/phase，320→960 样本/帧）；`VirtualMicSink` 150 ms 预缓冲 + 独立写线程；`resolve_sounddevice_device()` 按名称匹配并优先 WASAPI。
- 受控 440 Hz 回环：WASAPI 1ch → `dom_hz=840.1`、`rms=4698`；WASAPI 2ch → `dom_hz=440.0`、`rms=5656.9`（理论 5656.85）。
- 旧 AAC 录音带交错指纹与周期零空洞，不可可靠还原，只能重录。

## 8. 已知限制

- **v1.0.1 限制 1（上游构建路径）**：新 `sair.patched` 含 5 条上游预编译 `libmbedtls.a` 带入的绝对源路径，与 v1.0.0 及 `sair.v426.golden` 完全相同（非本次新引入，不含本机用户名/设备号/凭据）。重编静态库会改变已真机验收二进制哈希，因此保留原样，不做 ELF 字符串改写。
- **v1.0.1 限制 2（防抖边界）**：保护窗固定 1s/1.5s，持续 >1s 的连发未覆盖；真机防抖手感未实测闭环。本次仅覆盖 200–500ms 间隔的短时连发风暴，不宣称彻底解决所有连发。
- **v1.0.1 限制 3（设备端校验）**：设备 BusyBox 无 `sha256sum`，设备端仅能用 MD5 校验（新 `sair.patched` MD5 `ff9246f7716ed82d635dae17e49daa91`、旧版 `c44666a4938258555e31cda94ab9cf26`）；PC 侧 SHA-256 已知并以 `SHA256SUMS.txt` 为准。
- **v1.0.1 限制 4（版本辨认）**：内嵌版本 4.2.7 与 v1.0.0 相同，须用 SHA-256 区分版本（旧 `f4903ad1…` / 新 `a6a0b4a5…`），不能以 `xwebd` 上报版本号或文件大小判定。
- 真机长期稳定性（>72h）与唤醒词现场人声确认未在本仓库记录中闭环。
- `VmRSS` 口径：运行期间约 10.8–11.2 MB，较早期基线略高但 180s 内基本恒定；未做长期泄漏试验。
- 本仓库不分发交叉 SDK、设备库、VB-CABLE 驱动或安装器；复现构建需按 §5 自备工具链与对应 v4.2.6 源码。
