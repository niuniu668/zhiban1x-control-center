# Changelog

## v1.0.1 — 2026-12-26

交互行为修复：顶部触摸 `0x39` 连发防抖。未改 ZMIC 协议、PC 接口、GUI 功能、`sair.wrapper.sh` 或 `sair.v426.golden`；不改动另外三个仓库与 `v1.0.0` 标签/附件。

### 修复

- `sair.patched` 替换为 v1.0.1 构建：活跃态（`Connecting`/`Listening`/`Speaking`）距按钮唤醒或新会话启动 `<1000 ms`、或距上次顶部关闭 `<1500 ms` 时忽略 `0x39`；`Cleaning` 直接忽略；非活跃态先检查关闭后 1500 ms、清理后 2000 ms、按钮后 2000 ms。针对 200–500ms 间隔短时连发风暴，不宣称彻底解决所有连发。
- 新增 `firmware/mic-tee/sair_v426_mic_tee_0x39.patch`（干净 v4.2.6 完整补丁，19,553 B）与 `firmware/mic-tee/0x39_only.patch`（v1.0.0 增量补丁，2,878 B）；两条路线重放得到相同源码树。`.gitattributes` 对两份新补丁沿用 `whitespace=-blank-at-eol`。

### 升级与回滚

- 已有 wrapper 设备仅替换 `sair.patched`，保留 `sair.wrapper.sh`、`sair.v426.golden` 与 `sair.patched.prev…` 旧版备份；三级回滚与 v1.0.0 一致，详见 `docs/DEPLOY_AND_ROLLBACK.md` §6.1。

### 制品与校验

- 新 `sair.patched`：981,760 B，MD5 `ff9246f7716ed82d635dae17e49daa91`，SHA-256 `a6a0b4a57561cf533716a1531af96e7cb4c9cd8b6e39963cfc4a3b973169ba81`。
- 静态 ABI 与 v1.0.0 一致：7 项 `DT_NEEDED`、176 个动态未定义符号，无新增 ABI 依赖；相对 v1.0.0 `.text` +248 B、`.rodata` +88 B、`.bss` +8 B。
- 按最终签出字节重建 `MANIFEST.txt` 与 `SHA256SUMS.txt`（双清单互不收录、排除自身）。

### 已知限制

1. 5 条上游 `libmbedtls.a` 构建绝对路径继承自 v1.0.0/golden，非本次新引入；不含本机用户名/设备号/凭据。
2. 保护窗 1s/1.5s，持续 >1s 连发未覆盖，真机防抖手感未实测闭环。
3. 设备端仅 MD5 校验（无 `sha256sum`），PC 侧 SHA-256 已知。
4. 内嵌 4.2.7 与 v1.0.0 相同，须用 SHA-256 区分版本（旧 `f4903ad1…` / 新 `a6a0b4a5…`）。

## v1.0.0 — 2026-12-25

首版发布：智伴 1X（GS705B）控制中心 + `mic_tee` 固件补丁 + PC 虚拟麦克风。

### 新增

- **`zhiban-center/` 控制中心 v1.0（PyQt5）**
  - 设备总览：型号/内核/CPU/内存/磁盘/uptime/电量/Wi-Fi、`sair` 状态/版本/补丁模式/崩溃计数、PC 服务健康、快速操作。
  - 录音与虚拟麦：托管 `pc_mic_bridge.py` 子进程，实时 RMS/Peak/削波电平、fps/frames/drop/underflow 统计，边推流边录 WAV，录音试听/删除，`--mock` 440 Hz 离线测试。
  - 音乐台：内嵌 `18082`（WebEngine），不可用时降级为等价原生精简播放器；一键修复 `media_host`/`robot_source_ip` 并先备份后重启音乐台。
  - AI 副屏：`18085` 实时预览、状态/隐私开关、一键拉起。
  - 设备工具：唤醒/中止/停媒体、音量/息屏设置、`safe_robot.ps1 -Check` 流式体检、分级服务开关、折叠的高级危险区。
- **`firmware/mic-tee/` 固件补丁**
  - `sair_v426_mic_tee.patch`、`mic_tee.h/.c`：静态 BSS 16KB SPSC 环、3ch（2mic+1ref）残帧对齐、`127.0.0.1:19876` 逐帧 `ZMIC` 协议（656 B/帧）、显式 `SCHED_OTHER` 网络线程、原子客户端状态与唤醒暂停/恢复、主循环自愈守卫。
  - 预编译 `sair.patched`（981,760 B，基于 v4.2.6，内嵌版本 4.2.7）、回滚基线 `sair.v426.golden`（977,640 B）。
  - `sair.wrapper.sh`：LF、`DISABLE_SAIR_PATCH` 秒级软禁用、连续 2 次短命自动切回 golden、不产生 `sair_new`/`sair_backup`。
- **`robot-mic/` PC 桥接与脚本**
  - `pc_mic_bridge.py`：`adb-hexdump` 无损传输、`ZmicParser` 坏头重同步、WAV/stdout-raw、`--virtual-mic`（WASAPI 2ch、`PolyphaseResampler` 1:3 FIR、150 ms 预缓冲）。
  - `safe_robot.ps1`：只读白名单体检与受控重启（`-Reboot -IUnderstandReboot`）。
  - `start_robot_mic.cmd`、`host-prototype/`（49 条断言的离线 C 原型与测试）。
- **文档与校验**
  - `README.md`、`CHANGELOG.md`、`RELEASE_NOTES.md`、`LICENSE`、`NOTICE.md`、`MANIFEST.txt`、`SHA256SUMS.txt`。
  - `docs/ARCHITECTURE_AND_SAFETY.md`、`docs/AUDIO_QUALITY_FIX.md`、`docs/DEPLOY_AND_ROLLBACK.md`、`docs/VIRTUAL_MIC_SETUP.md`、`firmware/mic-tee/BUILD_AND_TEST.md`。

### 修复

- 虚拟麦克风录音 2× 变调与周期性零填充：WASAPI 端点由 `channels=1` 改为 `channels=2`（L/R 同数据）+ 1:3 多相 FIR 升采样 + 150 ms 预缓冲。
- `ZmicParser` 在坏头裁切后未复查头部长度的崩溃/错位问题；新增部分头与复位回归用例。

### 泛化与脱敏

- 配置改为环境变量驱动（`ZHIBAN_ADB`、`ZHIBAN_ADB_SERIAL`、`ZHIBAN_PYTHON`、`ZHIBAN_PYTHONW`、`ZHIBAN_ROBOT_MIC_DIR`、`ZHIBAN_MUSIC_CONFIG`、`ZHIBAN_SPEAKER_DIR`、`ZHIBAN_FRAME_DIR`），默认自动探测单设备、不再硬编码序列号/用户名/用户目录。
- 单元测试使用 RFC 5737 文档 IP 与 `dummy_*` 合成占位符；仓库不含任何真实设备状态、日志、录音、截图或第三方安装包。
