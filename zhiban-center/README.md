# 智伴控制中心（Zhiban Center）v1.0

Windows 桌面可视化 GUI，集中管理 **智伴 1X（GS705B，ADB 序列号自动探测或由 `ZHIBAN_ADB_SERIAL` 指定）** 的录音与虚拟麦克风、网络播放器/音乐台、AI 副屏、设备状态与安全工具。

全部代码位于本目录（`zhiban-center/`），不修改机器人固件，也不改动同仓 `robot-mic/` 或其他仓库的既有组件。

---

## 1. 启动方式

- **桌面快捷方式**：运行 `powershell -NoProfile -ExecutionPolicy Bypass -File create_shortcut.ps1` 在桌面生成 `智伴控制中心.lnk`（双击无控制台黑框）
  - Target：`pythonw.exe`（优先 `ZHIBAN_PYTHONW`，否则自动在 `PATH` 中查找）
  - Arguments：`"<本目录>\main.py"`
  - WorkingDirectory：本目录
  - IconLocation：`<本目录>\assets\zhiban.ico`
  - WindowStyle：`1`（Normal，由 `pythonw.exe` 保证无黑框）
- **备用启动**：`start_zhiban_center.cmd`（自动探测 `pythonw.exe` 或读取 `ZHIBAN_PYTHONW`）
- **单实例保护**：`QLockFile`（`run\app.lock`），重复双击不会双开抢占 `mic_tee` / `CABLE Input`。

环境变量（均可选）：`ZHIBAN_ADB`（`adb.exe` 路径）、`ZHIBAN_ADB_SERIAL`（ADB 序列号，默认空＝自动选择唯一在线设备）、`ZHIBAN_PYTHON` / `ZHIBAN_PYTHONW`、`ZHIBAN_ROBOT_MIC_DIR`、`ZHIBAN_MUSIC_CONFIG`、`ZHIBAN_SPEAKER_DIR`（默认 `C:\opt\zhiban-speaker`）、`ZHIBAN_FRAME_DIR`（副屏渲染器目录）。

---

## 2. 功能分区

| 分区 | 功能 | 安全级别 |
| :--- | :--- | :--- |
| 设备总览 | 型号/内核/CPU/内存/磁盘/uptime/电量/Wi-Fi、sair 状态/版本/激活码/补丁模式/崩溃计数、PC 服务健康、快速操作 | 只读 + 低风险确认 |
| 录音与虚拟麦 | `pc_mic_bridge.py` 子进程托管（`--transport adb-hexdump --virtual-mic --stdout-raw`），实时 RMS/Peak/削波电平、fps/frames/drop/underflow 统计、边推流边录 16kHz/16-bit/mono WAV、录音列表与试听/删除、可选 `--mock` 440Hz 离线测试 | 日常安全（推流期间 `mic_tee` 自动暂停唤醒词，停止即恢复；文案按连接状态推断） |
| 音乐台 | 顶部健康条 + `QWebEngineView` 嵌入 `18082`；若 WebEngine 渲染不可用自动降级为**功能等价原生精简播放器**（搜索/随机 20/点播/停止/上传 MP3/WAV/已上传管理/电脑声音投送），并提供「一键修复网络配置并重启音乐台」 | 日常安全；配置修复需确认并先备份 |
| AI 副屏 | `18085/preview.png` 800×480 实时预览（仅本页可见时 1s 刷新）、`frame_ver`/`robot_last_seen`/`stale`/会话信息、可逆 `hide_content` 隐私开关、服务未启动时一键拉起 | 只读为主 |
| 设备工具 | 日常按钮（唤醒/中止/停媒体）、音量与息屏等设置（仅提交修改字段）、只读自检与日志查看、`safe_robot.ps1 -Check` 流式体检、服务开关分级、插件路由探测、默认折叠的高级危险区（仅二次确认，不主动执行） | 分级 |
| 快捷入口 | 常用网页/目录、快捷方式检查、版本与安全约束说明 | 只读 |

---

## 3. 覆盖端口与数据源

| 端口/通道 | 用途 | 访问方式 |
| :--- | :--- | :--- |
| 设备 `127.0.0.1:8080` | `xwebd 1.6.3-loopback` | GET：`adb shell 'wget -qO- http://127.0.0.1:8080/api/...'`；POST/PUT：`adb push` 原始 HTTP/1.0 请求至 `/tmp/.zc_req` 后执行固定命令 `adb shell 'nc 127.0.0.1 8080 < /tmp/.zc_req'` |
| PC `127.0.0.1:18082` | `music-web` 控制口 | 本机 HTTP（状态/搜索/随机/点播/上传/投送） |
| PC `<你的 PC 局域网 IP>:18081`（动态） | `music-web` 媒体口，`sair_agent` 轮询 `/agent/poll` | 由 `media_host` 决定 |
| PC `127.0.0.1:18083` | `dsh-display-bridge` | 只读健康灯，不强启/停止 |
| PC `0.0.0.0:18084` / `127.0.0.1:18085` | AI 副屏机器人拉帧 / 本地预览与 API | `18085/{healthz,api/state,preview.png,api/settings}` |
| 设备 `19876` | `mic_tee` PCM 流 | 由 `pc_mic_bridge.py` 的 `adb shell nc 127.0.0.1 19876 \| hexdump -v -C` 提供；GUI 停止时 `taskkill /T /F` 清理整棵进程树 |

**严禁**：向 `adb shell` 传含内层双引号的命令、`ps w`、`adb forward tcp:... tcp:19876`；`/api/reboot`、`/api/poweroff`、`/api/logs/clean`、`/api/files/cleanup`、`/api/assistant/deploy|update|upgrade|uninstall|activate`、`/api/self-update` 不会直接执行。

**脱敏**：`ws_token`、`navidrome_password`、`agent_key`、`frame.token` 等密钥在界面、日志、导出结果中统一掩码为 `前4***后4`。

---

## 4. 网络配置修复与回滚

当 PC 局域网 IP 或机器人热点 IP 变化时，`music-web` 与 `sair_agent` 可能失联。GUI「音乐台」页的「一键修复配置并重启音乐台」会：

- 文件：`%USERPROFILE%\.zhiban-speaker\config.json`（可用 `ZHIBAN_MUSIC_CONFIG` 覆盖）
- 仅修改 `media_host`（PC 当前局域网 IP）与 `robot_source_ip`（机器人当前 Wi-Fi IP）两个字段；
- 其他字段（含 `navidrome_*`、`agent_key`、`ssh_host`、`adb_path`）保持原样；
- 执行前自动备份为 `config.json.bak-<YYYYMMDD_HHMMSS>`；
- 重启方式：`C:\opt\zhiban-speaker\stop.ps1` → `start.ps1`（可用 `ZHIBAN_SPEAKER_DIR` 覆盖目录）。

**手工回滚示例**：
```powershell
Copy-Item "$env:USERPROFILE\.zhiban-speaker\config.json.bak-<YYYYMMDD_HHMMSS>" "$env:USERPROFILE\.zhiban-speaker\config.json" -Force
& 'C:\opt\zhiban-speaker\stop.ps1'
& 'C:\opt\zhiban-speaker\start.ps1'
```
也可在 GUI「音乐台」页点击「一键修复配置并重启音乐台」重新应用，或使用「仅重启音乐台」。

**整体回滚 GUI**：删除桌面快捷方式 `智伴控制中心.lnk` 并删除本目录即可，对现有系统零影响。

---

## 5. 已知限制

1. **QtWebEngine 偶发加载超时**：`18082` 服务健康时内嵌页面可正常加载；若 8 秒超时或渲染进程终止，会自动切换到功能等价的原生精简播放器，加载成功后自动切回。网页自带蓝顶栏与外壳健康卡形成轻度双顶栏（可选，未做）。完整网页仍可用「在浏览器打开」访问 `http://127.0.0.1:18082/`。
2. **蓝牙/热点切换会改变本机路由 IP**：Wi-Fi 或以太网 IP 变化后需重新点击「一键修复配置并重启音乐台」以更新 `media_host`，否则 `18081` 绑定失效。
3. **机器人端点仅支持 PTY**：`adb shell -T` 返回 `device only supports allocating a pty`，因此写操作采用固定 `nc ... < /tmp/.zc_req` 命令 + `adb push` 请求体，命令行无引号、无管道。
4. **安全体检耗时**：`safe_robot.ps1 -Check` 每条命令间隔 10s，全程约 2.5 分钟，支持取消；不在高频定时器中执行。
5. **录音目录与日志**：默认 `recordings\`、`logs\`；`mic_bridge.log` 超过 5MB 自动轮转。
6. **唤醒词状态文案**：`pc_mic_bridge.py` stderr 不输出 `wakeup_pause_feed` 字段，因此界面明确标注「依据连接状态推断」。

---

## 6. 界面实现要点

- **字体与高 DPI**：`main.py` 在 `QApplication` 前设置 `PassThrough` 缩放策略；应用字体显式设为 `Microsoft YaHei UI 10pt` 并设回退族。
- **视觉系统**：`ui/theme.py` 统一 pt 字号、深墨标题、圆角 `Card` 卡片、浅底细边状态胶囊、完整按钮三态、表格去网格斑马纹、细滚动条、Tab 与下拉框样式、内联 SVG 导航图标。
- **音乐台 WebEngine**：独立 `QWebEngineProfile("ZhibanMusic")`（`MemoryHttpCache` + `NoPersistentCookies`）+ `QWebEnginePage`；服务健康后再加载，`loadFinished` + JS 正文长度 + `renderProcessTerminated` + 8s 超时看门狗判定；超时自动切至原生精简播放器，加载成功自动切回。
- **刷新不卡 UI**：「全局刷新」为后台串行 worker（复用 `XwebdClient` 锁），刷新期间按钮禁用。

---

## 7. 测试

```powershell
$env:NO_PROXY='127.0.0.1,localhost'; $env:no_proxy='127.0.0.1,localhost'
python -m unittest discover -s zhiban-center\tests -v
```

共 19 项离线单元测试（全部使用合成假数据，不访问设备）。
