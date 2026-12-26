# 部署、上机门槛与分级回滚

> 本文档描述如何在**明确授权**后把 `mic_tee` 补丁部署到 GS705B 设备，以及出现异常时的三级回滚。日常使用不需要阅读本页；未获授权的设备请勿执行任何 `adb` 写操作。

## 1. 事实基线与红线

- 设备 `/var/upgrade/sair` 为 v4.2.6，977,640 B，MD5 `3B0304F426C52EAACE2B83277C1B2465`；`/var/upgrade` 为 vfat，约 9.8 MB。
- `pre_applib_init()` 启动时会把 `/var/upgrade/sair_new` 自动 `rename` 覆盖 `/var/upgrade/sair` → **禁止任何文件命名为 `sair_new` / `sair_backup` / `sair_old`**。原版备份命名为 `sair.v426.golden`，补丁二进制命名为 `sair.patched`，上传中转用 `.staging`，校验后原子 `mv`。
- `boot_watchdog.sh` 在连续 3 次启动存活 <120s 时会删除 `/var/upgrade/sair`、`sair_backup`、`sair_old`、`sair_new`、`xwebd` 等，并**重写 `/var/upgrade/test.sh`**（可能连带冲掉 `dsh_disp` 开机自启）。因此 **不得覆盖 `/var/upgrade/test.sh`**，连续 2 次短命即中止。
- `manager` 的软看门狗（30–50s）超时会直接 `system("reboot")`；`sair` 主线程为 `SCHED_RR` prio 8，因此新增 TCP 线程必须显式 `PTHREAD_EXPLICIT_SCHED` + `SCHED_OTHER` prio 0 + 32KB 栈。
- **严禁**向 `adb shell` 传递含内层双引号的命令（如 `dmesg | grep -iE "...reboot..."`），否则引号被剥离后设备 shell 可能直接执行 `/sbin/reboot`；也严禁 `ps w`（可能挂起设备 shell 数分钟）。
- **禁止**用 Zig 编译任何声称可上机的 `sair` 二进制；Zig 仅限宿主机测试程序。

## 2. 上机前门槛（G1–G5，任一不满足即 No-Go）

| Gate | 通过判据 | 状态 |
|---|---|---|
| **G1 工具链与 ABI** | 匹配 `arm-buildroot-linux-uclibcgnueabi` SDK（GCC 7.4.0，soft-float，`/lib/ld-uClibc.so.0`）；未改 4.2.6 重编与 golden 字节级一致；`sair.patched` 新增 UND 全部命中设备库导出表，无 `time64`/`GLIBC`/`__xstat`/`__atomic_*_8`/`libatomic` | PASS（离线，见 `firmware/mic-tee/BUILD_AND_TEST.md` §5） |
| **G2 宿主单测 + PC 桥接** | `host-prototype/test.cmd` 49/49 PASS；`test_mic_tee_host` 23/23 PASS；`pc_mic_bridge.py` 440Hz WAV/管道校验通过；`run_pc_bridge_selftest.py` ALL PASS | PASS（离线）；真机 Gate 1/2 已由维护者验证 |
| **G3 方案 B 路线** | 不退出 `sair`；TCP 线程显式 `SCHED_OTHER`；主循环 `self_pipe` 同步唤醒暂停/恢复并加 `!mic_tee_is_client_active()` 自愈守卫 | PASS（设计/代码核对） |
| **G4 真机现场前置门** | 连续 `uptime > 1800s`；`/var/upgrade` 剩余 `>= 3MB`；`.boot_crash_count == 0`；`/tmp/sair_state.json` 为 `{"state":"Idle"}`；`dsh_disp`/`audio_service`/`sair` 存活；先 `adb pull` 备份 `/var/upgrade/sair`（MD5 校验）与 `/var/upgrade/test.sh` | 需在授权窗口内执行 |
| **G5 两级回退就绪** | 设备端 `sair.v426.golden` 就位；`/var/upgrade/sair` 为 `sair.wrapper.sh`（LF、755），先以 `DISABLE_SAIR_PATCH` 验证 golden 存活 `>120s`，再切 `sair.patched`；wrapper 阈值=2 抢在 `boot_watchdog` 阈值=3 之前止损 | 离线干跑 PASS；真机干跑见 §5 |

### G4 只读检查清单

```sh
uptime
cat /var/upgrade/.boot_crash_count
cat /tmp/sair_state.json
df -h /var/upgrade
md5sum /var/upgrade/sair          # 应为 3B0304F426C52EAACE2B83277C1B2465
adb pull /var/upgrade/sair ./sair.v426.golden
adb pull /var/upgrade/test.sh ./test.sh.pre_mic_tee.bak
```

## 3. 三级回滚

### 一级：秒级软禁用（保留文件，不改二进制）

```sh
touch /var/upgrade/DISABLE_SAIR_PATCH && reboot
```

- wrapper 检测到 `DISABLE_SAIR_PATCH` 后直接 `exec /var/upgrade/sair.v426.golden "$@"`；后续启动保持原版，直到人工移除该标志。
- 连续 2 次短命（<120s）时 wrapper 会自动 `touch DISABLE_SAIR_PATCH` 并切回 golden，日志写入 `/var/upgrade/sair_wrapper.log`。
- 不动 `sair.patched`、`test.sh`、`xwebd`，便于后续离线分析。

### 二级：原子还原原版二进制

仅在需要彻底移除 wrapper 时执行；确认 `/var/upgrade` 剩余 `>= 3MB`：

```sh
md5sum /var/upgrade/sair.v426.golden   # 必须为 3B0304F426C52EAACE2B83277C1B2465
cp /var/upgrade/sair.v426.golden /var/upgrade/sair.tmp && chmod 755 /var/upgrade/sair.tmp && sync && mv /var/upgrade/sair.tmp /var/upgrade/sair && sync && reboot
```

还原后核对：`uptime > 180s`、`.boot_crash_count` 不增、`/tmp/sair_state.json` 为 `Idle`、`dsh_disp` 持续 `pull ok`、唤醒正常、`test.sh` 与本地备份一致。

### 三级：PC 端清理

```sh
adb forward --remove tcp:19876
# 或 adb forward --remove-all
```

并关闭 `pc_mic_bridge.py`（Ctrl+C 会最终化 WAV 头）；如启用 `--virtual-mic`，关闭占用 `CABLE Input` 的桥接进程。

## 4. 部署顺序与灰度验收

1. 核对 G1 的 `readelf`/`nm` 输出；核对 `sair.patched` 体积增量（`.bss` 约 +17KB）。
2. 上传 `sair.v426.golden`、`sair.patched`、`sair.wrapper.sh`（`.staging` 中转后原子 `mv`）；`/var/upgrade/sair` 设为 wrapper（LF、755）。
3. 先以 `DISABLE_SAIR_PATCH` 验证 golden 存活 `>120s`、`crash_count` 不增、`dsh_disp pull ok`、唤醒正常；再移除标志切到 `sair.patched`。
4. 验收：存活 `>180s` 且 `.boot_crash_count == 0`；唤醒与对话正常；`dsh_disp` 持续 `pull ok`；`pc_mic_bridge.py --transport adb-hexdump` 拉流 3 分钟 PCM 清晰无断流；断开 TCP 后唤醒恢复；`sair` RSS 稳定无持续增长。

## 5. 异常判据（命中任一即执行一级回滚）

- `sair` 存活 <120s 或 `.boot_crash_count` 增加；
- `sair_wrapper.log` 出现 `short-boot x2 -> auto DISABLE_SAIR_PATCH`；
- `/var/upgrade/test.sh` 内容变化或 `dsh_disp` 不再 `pull ok`；
- 唤醒失灵、对话异常、持续爆音/断流；
- `sair` RSS 持续增长。

## 6. 维护者已完成的真机验证摘要

| 阶段 | 结果 | 关键数值 |
|---|---|---|
| G4 复核 + 受控清零 | PASS | `uptime 170.79s`、`crash_count=0`、dmesg `crash counter reset to 0` |
| G5a golden + wrapper（禁用标志置位） | PASS | `DISABLE_SAIR_PATCH present -> exec golden`；`uptime 189.39s`；`test.sh` 未变 |
| G5b 切 `sair.patched` | PASS | `exec patched` 无 fallback；`mic_tee started (127.0.0.1:19876, SCHED_OTHER prio0)`；`.sair_patch_crash=0` |
| Gate 1 真机 3 分钟 WAV | PASS | `frames=8995 drop=1 resyncs=0 bad_headers=0`；16000/16/mono、179.900s、RMS 44.66 |
| Gate 2 虚拟麦 | PASS | `underflows=0 overflow_bytes=0`；`frames=746 drop=1 pcm_bytes=477440`；48 kHz stereo 多相 FIR |
| 回滚/止损 | 未触发 | 无 `.boot_recovery_log`；无 `sair_new`/`sair_backup`/`sair_old` |

- `sair` VmRSS 约 10.8–11.2 MB，较早期基线高约 0.5 MB，但 180s 采集期间基本恒定；未做长期泄漏试验。
- 现场唤醒词人声确认与长期稳定性需由设备持有者完成。

## 6.1 v1.0.1 升级（已有 wrapper）与首次安装的区别

- **已有 v1.0.0 wrapper 的升级（推荐最小变更）**：只替换 `/var/upgrade/sair.patched`（`.staging` 中转 + MD5 校验 + 原子 `mv`，保持 LF/755），**不改动** `/var/upgrade/sair`（wrapper）、`/var/upgrade/sair.v426.golden`、`/var/upgrade/test.sh` 和现有 `sair.patched.prev…` 旧版备份。
  - 新 `sair.patched`：981,760 B，MD5 `ff9246f7716ed82d635dae17e49daa91`，SHA-256 `a6a0b4a57561cf533716a1531af96e7cb4c9cd8b6e39963cfc4a3b973169ba81`。
  - 旧 v1.0.0 `sair.patched`：981,760 B，MD5 `c44666a4938258555e31cda94ab9cf26`，SHA-256 `f4903ad12a53e57503cab91a4c3fa03f3980250d42f0958d2396b312e1c507bd`。
  - 设备端无 `sha256sum`，只能用 `md5sum` 核对；PC 端必须用 `Get-FileHash -Algorithm SHA256` 或 `sha256sum -c SHA256SUMS.txt` 确认。
  - 升级到 v1.0.1 后仍沿用三级回滚：一级 `touch DISABLE_SAIR_PATCH && reboot`；二级原子还原 golden；三级 PC 端清理。若需回退到 v1.0.0 补丁版，用已保留的 `sair.patched.prev…` 备份原子替换回去，再复核 MD5。
- **首次安装（尚无 wrapper）**：按 §2–§4 完整门槛执行，上传 `sair.wrapper.sh`、`sair.v426.golden`、`sair.patched`（v1.0.1），并把 `/var/upgrade/sair` 设为 wrapper（LF、755）。不要把 1,381 B 的 wrapper 入口当成 golden 备份。
- **版本辨认**：v1.0.1 与 v1.0.0 内嵌版本均为 4.2.7、体积相同，真机 `xwebd` 回报的版本号无法区分，必须以 SHA-256（PC）/ MD5（设备）判定。

### v1.0.1 已知限制（升级前须知）

1. 5 条上游 `libmbedtls.a` 构建绝对路径继承自 v1.0.0/golden，非本次新引入；不含本机用户名/设备号/凭据，重编静态库会改变已真机验收二进制哈希。
2. 保护窗固定 1s/1.5s，持续 >1s 的连发未覆盖，真机防抖手感未实测闭环；本次仅覆盖短时（200–500ms 间隔）连发风暴。
3. 设备端仅 MD5 校验（BusyBox 无 `sha256sum`），PC 侧 SHA-256 已知并以 `SHA256SUMS.txt` 为准。
4. 内嵌 4.2.7 与 v1.0.0 相同，须用 SHA-256 区分版本（旧 `f4903ad1…` / 新 `a6a0b4a5…`）。

## 7. 最终 Go / No-Go

| 项目 | 决策 |
|---|---|
| 离线交付（源码/补丁/预编译制品/测试/文档，v1.0.1） | Conditional Go：以上 4 条已知限制须随发布说明一并保留 |
| 真机部署 | 需用户明确授权并按 §2–§4 执行；未获授权时 No-Go |
| 未来灰度 | Conditional Go：G1–G5 全部通过、完成备份、使用阈值=2 的 wrapper |
