# 方案 B 纯离线宿主原型：SPSC 环缓冲 + ZMIC 帧 + TCP 推流（127.0.0.1:19876）

> 范围声明：本目录是**宿主机（Windows PC）逻辑原型与单元测试**，仅模拟“16kHz/16bit/mono 正弦 PCM → SPSC 环缓冲 → TCP 推流”的数据通路。
> 全程**未执行任何 adb/ssh/设备连接命令**，未修改同仓其它目录或任何产品文件。
> 编译产物是 PC x86_64 可执行文件，**不可**刷到 GS705B。

## 1. 目录结构

| 文件 | 作用 |
|---|---|
| `spsc_ring.h` / `spsc_ring.c` | 单生产者单消费者无锁字节环缓冲。存储由调用者提供（内部零 `malloc`），默认容量 `SPSC_RING_DEFAULT_CAPACITY = 16384`（16KB，2 的幂），支持 `init/push/pop/pop_exact/flush/reset/used/free/drop_pushes/drop_bytes`；所有计数器为 32-bit 原子，无 `libatomic`/64-bit 原子依赖 |
| `zmic_proto.h` / `zmic_proto.c` | `ZMIC` 16B 帧头的小端打包、解析与整帧封装 |
| `mic_stream.h` / `mic_stream.c` | TCP 推流服务：绑定 `127.0.0.1:19876`（仅回环），Winsock2（封装了 `WSAStartup/WSACleanup`）+ 非阻塞 socket，无客户端时清空不积压，断开后回到 `accept` 支持重连；慢客户端超过 `max_stall_ms`（默认 500ms）自动断开 |
| `sine_gen.h` / `sine_gen.c` | 最小正弦波 PCM 源（默认测试用 440Hz、幅度 12000、16kHz/16bit/mono） |
| `test_mic_host.c` | 5 组单元/集成测试（49 条断言），含超时保护与线程回收验证 |
| `build.cmd` / `test.cmd` | Windows 一键构建/测试脚本（优先 `%CC%` / PATH 中的 `gcc`，回退 `%ZIG%` / PATH 中的 `zig cc`） |

## 2. 协议与组帧约定

16B 帧头（多字节字段全部**小端**）：

| 偏移 | 长度 | 字段 | 默认值 |
|---|---|---|---|
| 0 | 4 | magic `"ZMIC"` | `5A 4D 49 43` |
| 4 | 4 | u32 `sample_rate` | `16000` (`0x3E80` → `80 3E 00 00`) |
| 8 | 2 | u16 `channels` | `1` |
| 10 | 2 | u16 `bits` | `16` |
| 12 | 4 | u32 `payload_bytes` | `640` (`0x0280` → `80 02 00 00`) |
| 16 | `payload_bytes` | 裸 PCM payload | 640B = 320 样本 = 20ms @16kHz/16bit/mono |

**v1 线协议唯一标准（已固化，消除文档二义性）**：**每个 640B PCM 帧前均带 16B `ZMIC` 头**（线上每帧 656B）的自描述帧格式，便于在发生丢帧/重连后逐帧对齐校验、无需依赖流内字节计数对齐。

`research/mic_pc_bridge_plan_20261222.md` §3 与 `research/sair_patch_eval_20261222/evaluation.md` §1 中曾出现“首包 16B meta + 后续裸 PCM”的描述，现统一废止；设备端 `mic_tee.c` 与 PC 端 `pc_mic_bridge.py` 均严格按本节的**逐帧 16B `ZMIC` 头（656B/帧）**实现，禁止再按“仅首包 meta”解析，否则会把每帧 16B 头当作 PCM 产生周期性爆音。

## 3. 并发假设与丢帧策略（重要）

- **SPSC 模型**：`head`（写位置）只由唯一生产者写，`tail`（读位置）只由唯一消费者写。实现使用 GCC/Clang **32-bit** `__atomic_load_n` / `__atomic_store_n`（acquire/release 语义，兼容 MinGW GCC 与 `zig cc`；`drop_pushes`/`drop_bytes` 均为 `uint32_t`，不依赖 `<stdatomic.h>`、64-bit 原子或 libatomic）。
- **丢新不阻塞（drop-new，整批丢弃）**：`spsc_ring_push` 先检查 `free >= n`。若空间不足：
  - **本次 n 字节一个也不写**（绝不部分写入，保证 640B 帧不会半个进缓冲导致后续拼帧错位）；
  - `drop_pushes += 1`、`drop_bytes += n`（计数仅由生产者写）；
  - 立即返回 `0`，**不自旋、不睡眠、不加锁、不覆盖未读旧数据**。
- **为什么选“丢新”而不是“覆盖最旧”**：保护 `audio_rec`（真机上是 `SCHED_RR` 优先级 12 实时线程）的确定性；网络消费者卡住时最多丢新到的音频帧，生产者耗时恒定（实测 20 万次满队列 push 仅 0.34ms，平均 **~1.7ns/次**）。
- **无客户端不积压**：服务端在等待 `accept` 的循环里反复 `spsc_ring_flush`，客户端刚连入时也先 `flush` 一次，只发送连接后的实时数据，避免播放几百毫秒前的陈旧音频。即使不调用 `flush`，环满后生产者也只是丢新，**生产者永远不会因无消费者或慢消费者而阻塞**。
- `spsc_ring_reset` 只用于初始化或外部确保静止时；并发运行中清空请用消费者侧的 `spsc_ring_flush`。

## 4. 构建与测试（Windows）

直接双击或在终端执行：

```bat
cd /d <REPO_ROOT>\robot-mic\host-prototype
test.cmd
```

`test.cmd` 会先调用 `build.cmd` 再运行 `test_mic_host.exe`，并回显 `exit code`。手动用 `zig cc` 编译的命令：

```bat
zig cc -std=gnu11 -O2 -Wall -Wextra -Werror spsc_ring.c zmic_proto.c sine_gen.c mic_stream.c test_mic_host.c -o test_mic_host.exe -lws2_32 -lm
```

注意：`.cmd` 文件已刻意写成纯 ASCII（cmd.exe 默认按 GBK 解析批处理，UTF-8 中文注释曾导致解析串行报错）。

## 5. 实测结果（2026-12-24 本机真实运行）

编译参数：`-std=gnu11 -O2 -Wall -Wextra -Werror`（零警告通过）。

1. **MinGW GCC 13.2.0**（`gcc` 位于 `PATH` 或通过 `%CC%` 指定，`test.cmd`）：
   - 退出码 `0`。
   - 输出摘要：
     ```text
     [TEST 1] SPSC ring empty/full/wrap/partial...
     [TEST 2] Full ring push non-blocking drop policy...
       200000 full pushes took 0.341 ms, drop_pushes=200000
     [TEST 3] SPSC concurrent producer/consumer smoke (sequence monotonic)...
       consumer verified 233497280 uint32 values strictly monotonic, drop_pushes=8140482
     [TEST 4] ZMIC 16B header pack/parse round-trip...
     [TEST 5] TCP 127.0.0.1:19876 loopback push smoke (with timeouts)...
       received 25+5 frames OK, server frames_sent=32
     ===============================================
     SUMMARY: passes=49 failures=0 -> ALL PASS
     [test] exit code = 0
     ```
2. **Zig 0.13.0 `zig cc`**（手动编译验证跨编译器兼容）：编译退出码 `0`，运行同样 `passes=49 failures=0 -> ALL PASS`，测试退出码 `0`（20 万次满 push 耗时 0.045ms）。

覆盖点：
- 环空读、`pop_exact` 不足不弹、部分读写、物理回绕拼接、满态读写与 `flush/reset`；
- 满时 20 万次 push 全部返回丢弃、计数精确、原有未读数据未被覆盖、耗时远低于 500ms 上限；
- 1 生产者线程 + 1 消费者线程跑 500ms，随机块大小消费约 2.3 亿个 `uint32` 序列号，验证**严格单调递增**（无重排/重复/字节损坏，丢弃仅造成跳号）；
- 16B 头逐字节小端校验、round-trip、坏 magic 拒绝、长度不匹配拒绝；
- TCP `127.0.0.1:19876` 回环：无客户端先跑 120ms 验证生产者独立推进；客户端 1 收 25 帧并校验头与 640B payload（非全零正弦）；断开重连客户端 2 再收 5 帧；`connect` 用 `select` 2s 超时、`SO_RCVTIMEO=2000ms` 防挂死；`mic_server_stop` 后服务端线程在 3s 内正常退出。

## 6. 与真实 GS705B 部署的差距（移植清单）

本原型**不等于可直接部署的固件补丁**。要上 GS705B（ARMv7 Cortex-A5、Linux 3.10.52、uClibc 0.9.33.2 hard-float、56.4MB RAM）仍有以下差距与注意事项：

1. **工具链与 ABI（当前硬阻断，对应 evaluation §3 / Gate G1）**
   - 必须获取与社区 4.2.6 `build.sh` 同源的 **`arm-buildroot-linux-uclibcgnueabi`（uClibc 0.9.33.2、soft-float）SDK** 交叉编译。
   - 本机 Zig 0.13 只能用于 PC 宿主测试：`arm-linux-musl` 是 64-bit `time_t` + `__stat_time64` 重定向，与设备 uClibc 32-bit `time_t` ABI 冲突；glibc 头文件符号也不兼容；`ld.lld` 会拒绝原厂 `libapplib.so` 的异常本地符号。
   - 真机上的 `sair.bin` 是 soft-float 编译但链接 hard-float 系统库（社区既有怪癖），复用社区 `build.sh` 工具链与参数即可保持一致，切勿混用 `lib_sf/*.a`。
2. **与 `audio_dispatcher` 的集成点（替代本原型的 `sine_gen` 生产者）**
   - 在 `recorder_thread_func` 分发链里用第 3 个回调槽（`AUDIO_DISPATCHER_MAX_CALLBACKS=8`，当前仅 2 个已用）注册 `mic_tee_on_audio`。
   - 回调收到的是 **3 通道交错 `int16_t`（6144B/批 ≈ 1024 样本 × 3ch）**，需抽取 `data[i*3 + 0]`（mic0）转成 **2048B/批**写入环缓冲；16KB 环在回调前改为**静态 BSS 数组**（`static uint8_t s_ring_buf[16384]`），彻底零堆分配。
   - 运行回调的 `audio_rec` 线程是 `SCHED_RR` 优先级 12：回调内**严禁 socket I/O、`malloc`、互斥锁、睡眠或打印日志**，只做一次抽取拷贝（目标 <50µs）。网络发送只能放在独立普通优先级（`SCHED_OTHER`）线程中，线程栈控制在 32KB。
   - 可只在 `s_client_connected`（由 TCP 服务端维护的原子/volatile 标志）为真时才入队，无 PC 拉流时回调零额外开销；真机上也不必在无客户端时 `flush` 太激进（回调 `push` 满则丢已足够）。
3. **POSIX 化改造**
   - `mic_stream.c` 已用 `#ifdef _WIN32` 隔离 Winsock2，POSIX 分支使用 `socket/select/fcntl/usleep`，移植时换用 `pthread_create` + `pthread_join` 驱动 `mic_server_run`。
   - Linux 下 `send` 必须带 `MSG_NOSIGNAL`（源码已加保护），否则 PC 拔线/断开瞬间 `sair` 进程可能被 `SIGPIPE` 杀死，触发 `manager` 重启整机！
   - 时钟与超时用 `CLOCK_MONOTONIC`（设备无 RTC，OTA 校时会跳变 `CLOCK_REALTIME`）。
4. **唤醒暂停与 `main.c` 自愈陷阱**
   - PC 连入 `19876` 时建议 `wakeup_pause_feed(&app->wakeup)` 防止 PC 说话误唤醒“智伴智伴”；断开时恢复。
   - **必须同步改 `main.c:3398–3403` 的唤醒 feed 自愈判断**，加上 `&& !mic_tee_is_client_active()` 条件，否则主循环每 200ms 会把 `wakeup_feed` 强制重新打开（见 evaluation §2.2）。
5. **applib / manager 看门狗与 `boot_watchdog.sh` 红线**
   - 方案 B 的最大优势是**不退出 `sair`、不碰进程生命周期**，因此正常推流不会触碰 `applib_quit` 软看门狗撤防（`+0x70`）与 `exit_msg_loop` 问题；但前提是推流线程绝不能拖垮主循环喂狗或 `audio_rec`（硬狗/软狗 30–50s 超时，`manager` 会 `system("reboot")`）。
   - 若推流线程异常崩溃导致整个 `sair` 收到致命信号退出（`status & 0x7f != 0`），`manager @ 0x12e04` 同样会 `system("reboot")`；存活 <120s 连续 3 次会触发 `boot_watchdog.sh` 删除 `sair/sair_old/sair_new/sair_backup` 并覆盖 `test.sh`（连带影响 `dsh_disp` 开机自启）。
   - 将来测试二进制**绝不可命名为 `sair_new`**（`pre_applib_init` 会自动 rename 替换）；原版 golden 备份命名建议 `sair.v426.golden`（不在删除清单内）；上线前应落实 evaluation §4.3 的阈值=2 两级自回退 wrapper。
   - 真机 PC 访问方式：`adb forward tcp:19876 tcp:19876` 后连接 PC 侧 `127.0.0.1:19876`（服务端只绑回环，不暴露局域网）。
