# 架构与安全说明

## 1. 为什么不用“停掉 sair 独占采麦”（方案 A）

早期实验尝试 `kill -TERM sair` 释放麦克风，结果：

- SIGTERM 后事件循环退出、录音器停止，但进程在 20 秒内仍未退出，主线程卡在 `futex_wait_queue_me`/`pthread_join`；
- 约 2 分钟后设备自行重启；
- 该路径会触碰 `manager` 看门狗、`boot_watchdog.sh`（3 次短命会删除 `sair`/`xwebd` 并重写 `test.sh`）与 `pre_applib_init()` 的 `sair_new` 覆盖逻辑，风险不可接受。

因此最终采用 **方案 B**：不退出 `sair`，在其内部通过 `audio_dispatcher` 的一个回调槽旁路复制 PCM，经本机回环 TCP 提供给 PC。

## 2. 数据通路

```text
麦克风硬件
  → audio_rec（SCHED_RR prio 12）
  → audio_dispatcher 回调：mic_tee_on_audio()      [仅 memcpy/原子操作，零堆分配]
       3ch interleaved int16 (mic0, mic1, ref)
       → 抽取 data[i*3+0]
       → 3ch 残帧对齐（320 样本 = 640B）
       → 静态 BSS SPSC 环缓冲（16KB，drop-new 不阻塞）
  → mic_tee TCP 线程（SCHED_OTHER prio 0，32KB 栈，127.0.0.1:19876）
       → 每帧 16B ZMIC 头 + 640B PCM（656B/帧）
  → adb shell 'nc 127.0.0.1 19876 | hexdump -v -C'   （adb-hexdump 无损通道）
  → PC: robot-mic/pc_mic_bridge.py
       → ZmicParser 逐帧校验/坏头重同步
       → WAV (16kHz/16bit/mono) / stdout-raw / VirtualMicSink
       → VB-Audio Virtual Cable (WASAPI 48kHz stereo, L/R 同数据)
```

### 为什么用 `adb-hexdump` 而不是 `adb forward` / 裸 `nc`

- 本设备 adbd 的 `tcp:` forward 到设备 loopback 监听器后连接立即 EOF；
- `adb shell -T` 报 `device only supports allocating a pty`；PTY 的 ONLCR 会把 PCM 中 `0x0A` 改写为 `0x0D 0x0A`，裸 `nc` 会损坏数据；
- `adb shell 'nc 127.0.0.1 19876 | hexdump -v -C'` 输出纯 ASCII 十六进制，PC 端还原为字节，`ZmicParser` 按 `ZMIC` magic + 长度逐帧对齐，可抗丢帧/重连/坏头。

## 3. 线程与实时性约束

- `audio_rec` 回调运行在实时线程：**禁止** socket I/O、`malloc`、互斥锁、睡眠、日志打印；只做一次抽取拷贝（目标 <50µs）。
- 环缓冲满时**整批丢弃新帧**（不部分写入、不自旋、不阻塞生产者），仅累加 32-bit 原子计数；保证 640B 帧不会半帧入环导致后续错位。
- 网络线程显式 `pthread_attr_setinheritsched(PTHREAD_EXPLICIT_SCHED)` + `SCHED_OTHER` + `sched_priority=0`：若继承 `sair_main` 的 `SCHED_RR` prio 8，可能饿死 `wd_feed`（prio 6）触发软看门狗重启。
- Linux 下 `send` 带 `MSG_NOSIGNAL`，防止 PC 断开触发 `SIGPIPE` 杀死 `sair`；超时使用 `CLOCK_MONOTONIC`（设备无 RTC）；慢客户端 >500ms 自动踢出。

## 4. 唤醒词暂停与自愈守卫

- `mic_tee` 仅在 PC 客户端连接期间把原子 `s_client_active` 置 1，并向主循环 `self_pipe[1]` 写 1 字节通知。
- 主循环 `mic_tee_sync_wakeup()` 统一调用 `wakeup_pause_feed()` / `wakeup_resume_feed()`；唤醒模块音频回调在暂停期间直接跳过送 ASR。
- `main.c` 中每 200ms 的 Idle 自愈逻辑增加 `&& !mic_tee_is_client_active()` 守卫，避免推流期间被强制恢复唤醒。
- 效果：PC 推流期间不误唤醒；断开后自动恢复。无需修改机器人任何持久化设置。

## 5. 安全设计（控制中心与脚本）

- **只读优先**：设备总览、副屏预览、健康检查均为只读。
- **危险接口不直接执行**：`/api/reboot`、`/api/poweroff`、`/api/logs/clean`、`/api/files/cleanup`、`/api/assistant/deploy|update|upgrade|uninstall|activate`、`/api/self-update`。
- **adb 命令构造**：不向 `adb shell` 传递含内层双引号的命令；不使用 `ps w`、不建立 `adb forward` 依赖；写操作使用 `adb push` 原始 HTTP 请求到 `/tmp/.zc_req` + 固定 `nc 127.0.0.1 8080 < /tmp/.zc_req`。
- **脱敏**：`ws_token`、`navidrome_password`、`agent_key`、`frame.token` 在界面/日志/导出结果中掩码为 `前4***后4`；配置文件修改先备份再原子写入。
- **可回滚**：`safe_robot.ps1` 仅允许白名单命令，重启需显式 `-Reboot -IUnderstandReboot`；固件侧使用两级自回退 wrapper。
- **无内置个人数据**：仓库不包含设备序列号、用户目录路径、局域网 IP、真实密钥、录屏/录音或运行日志；测试使用 RFC 5737 文档 IP 与 `dummy_*` 占位符。

### 4.1 v1.0.1 顶部触摸 `0x39` 保护窗与边界

- 顶部触摸关闭会话消息（`0x39`）在 `Connecting`/`Listening`/`Speaking` 活跃态下，若距按钮唤醒或新会话启动 `<1000 ms`、或距上次顶部关闭 `<1500 ms` 则忽略；`Cleaning` 状态直接忽略。
- 非活跃态先检查关闭后 1500 ms、清理后 2000 ms、按钮后 2000 ms，全部通过才更新按钮唤醒时间；`mic_tee_sync_wakeup()` 与 Idle 自愈守卫保持不变。
- **边界**：忽略的 `0x39` 消息不延长 1s 保护窗；持续 >1s 的连发仍可能触发关闭，语音打断提前返回路径不经过新会话计时。保护窗针对 200–500ms 间隔的短时连发风暴，不能区分长连发与有意的第二次按键。
- 补丁仅改变用户态 `sair` 顶部关闭判定，未改 ZMIC 协议、PC 接口、GUI 功能、`sair.wrapper.sh` 或 `sair.v426.golden`。

### v1.0.1 已知限制

1. 5 条上游 `libmbedtls.a` 构建绝对路径继承自 v1.0.0/golden，非本次新引入；不含本机用户名/设备号/凭据。
2. 保护窗 1s/1.5s，持续 >1s 连发未覆盖，真机防抖手感未实测闭环。
3. 设备端仅 MD5 校验（无 `sha256sum`），PC 侧 SHA-256 已知。
4. 内嵌 4.2.7 与 v1.0.0 相同，须用 SHA-256 区分版本（旧 `f4903ad1…` / 新 `a6a0b4a5…`）。

## 6. 命名红线

- 永不生成 `/var/upgrade/sair_new`、`sair_backup`、`sair_old`（`pre_applib_init()` 会自动 rename `sair_new`）。
- 原版备份：`sair.v426.golden`；补丁：`sair.patched`；wrapper：`sair.wrapper.sh`（LF）。
- 不覆盖 `/var/upgrade/test.sh`（可能承载 `dsh_disp` 自启）。

## 7. 离线实验记录（方案 A No-Go 要点）

- `kill -TERM sair` 后 20s 进程仍存活，`/proc/<pid>/task` 主线程处于 `futex_wait_queue_me`；随后设备自发重启；重启后唤醒、副屏、`audio_service`、ADB 均恢复。
- 探针补齐 `applib_init`/`applib_register_app`/`applib_quit` 与 `alarm(10)` 后**未推送、未运行**即中止。
- 结论：在查明退出卡死 futex 与看门狗条件前，不采用停 `sair` 的独占采麦路径。
