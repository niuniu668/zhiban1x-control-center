# 把智伴 1X（GS705B）当电脑麦克风用：安装、设置与使用

## 一、结论

- 设备端 `sair.patched` 的 `mic_tee` 已部署并运行；PC 端 `robot-mic/pc_mic_bridge.py` 可以接收 16 kHz/16-bit/mono PCM，并通过 **VB-Audio Virtual Cable** 写入系统虚拟录音设备。
- 目标软件里把麦克风选为 **`CABLE Output (VB-Audio Virtual Cable)`** 即可把机器人当麦克风用。
- **当麦克风期间，智伴唤醒会自动暂停，不需要手动关**：PC 连上推流后设备日志出现 `[WAKEUP] 音频输入已暂停`，断开后自动 `[WAKEUP] 音频输入已恢复`。实测 180 秒采集期间全程暂停、状态保持 `Idle`，没有误唤醒。

## 二、需要自行安装的软件

| 软件 | 说明 |
|---|---|
| `sounddevice`（Python 包） | `pip install sounddevice`（见 `zhiban-center/requirements.txt`） |
| VB-Audio Virtual Cable（官方安装包） | 请从 VB-Audio 官方网站下载并安装；安装后 Windows 声音设置中会出现 `CABLE Input (VB-Audio Virtual Cable)` 与 `CABLE Output (VB-Audio Virtual Cable)` 端点。本仓库**不打包**任何 VB-CABLE 安装包或驱动文件。官方建议安装后重启电脑。 |

> 注意：安装后默认录音设备可能变为 `CABLE Output (VB-Audio Virtual Cable)`，默认播放设备也可能改变。如果不想让默认设备被改，可在系统「声音设置」里改回；保持 `CABLE Output` 为默认则其它软件会默认使用机器人麦克风。

## 三、怎么开始使用（最简单）

1. 确保机器人已开机、USB 数据线连到电脑（ADB 在线）。
2. 双击运行：`robot-mic\start_robot_mic.cmd`（自动探测 `python` 与 `adb`，可用 `ZHIBAN_PYTHON` / `ZHIBAN_ADB` 指定）
   - 等价命令（示例路径请按本机环境替换）：
     ```powershell
     & "$env:USERPROFILE\python.exe" 'robot-mic\pc_mic_bridge.py' `
       --transport adb-hexdump `
       --adb-path "$env:USERPROFILE\platform-tools\adb.exe" `
       --port 19876 --virtual-mic --virtual-mic-device 'CABLE Input'
     ```
   - 保持这个黑色命令行窗口打开；窗口开着期间机器人就是麦克风。
3. 在你要使用的软件（微信/Teams/Zoom/OBS/录音机等）里，把麦克风/输入设备选为：`CABLE Output (VB-Audio Virtual Cable)`。
4. 用完按 `Ctrl+C` 或关闭窗口停止；设备的唤醒检测会自动恢复，无需改机器人任何设置。

## 四、唤醒词会误触发吗？

不会（推流期间）。实现方式：

- `mic_tee` 只在 PC 客户端连接期间把 `s_client_active` 置 1；`sair` 主循环检测到 active 变化后调用 `wakeup_pause_feed(&app->wakeup)`，唤醒模块的音频回调直接跳过送 ASR；断开后调用 `wakeup_resume_feed()`。
- `main.c` 里 200ms 的 Idle 自愈逻辑已加 `!mic_tee_is_client_active()` 守卫，不会在推流期间把唤醒强行恢复。
- 也就是说：**只要你运行着 `start_robot_mic.cmd`（推流连接保持），唤醒词检测就是暂停的**；停止推流后恢复。

## 五、如果需要同时留一份 WAV

```powershell
& "$env:USERPROFILE\python.exe" 'robot-mic\pc_mic_bridge.py' `
  --transport adb-hexdump `
  --adb-path "$env:USERPROFILE\platform-tools\adb.exe" `
  --port 19876 --virtual-mic --wav '.\robot_record.wav' --duration 180
```

（`--wav` 写 16 kHz/16-bit/mono WAV；`--virtual-mic` 同时以 **48 kHz 立体声（L/R 复制同一 16k→48k 多相 FIR 重采样样本）** 写入 VB-CABLE。**严禁**把 VB-CABLE 的 WASAPI 端点设成 `channels=1`，否则会 2× 变调、产生零填充和相位跳变。）

## 六、常见问题

- **提示找不到设备 / `no output device matching 'CABLE Input'`**：确认 VB-CABLE 已安装（Windows 声音设置里应能看到 `CABLE Input` 和 `CABLE Output`），或把 `--virtual-mic-device` 传成设备索引（不同机器索引不同，可在 Windows 声音设置或 `sounddevice.query_devices()` 中查看）。脚本默认按名称匹配并优先选择 WASAPI 端点。
- **不要用 `adb forward tcp:19876 tcp:19876` + 默认 TCP 模式**：本设备 adbd 的 `tcp:` forward 到设备本地回环不可用（连接后立即 EOF）。`--transport adb-hexdump` 不需要 PC 端 19876 端口，也避免与本机其它占用 19876 端口的程序冲突。
- **不要执行 `dmesg | grep -iE "...|reboot|..."` 这类命令**：在 Windows PowerShell→adb 下内层双引号会被剥掉，设备 `/bin/sh` 会直接执行 `/sbin/reboot` 导致机器人重启。只读检查请用 `robot-mic\safe_robot.ps1 -Check`。
- **断线重连**：bridge 默认每 0.5 秒重连（指数退避到 4 秒）；设备 `mic_tee` 在断开后恢复唤醒，重连后再次暂停唤醒。
- **想回退到原厂 `sair`**：在设备上 `touch /var/upgrade/DISABLE_SAIR_PATCH` 后重启，wrapper 会直接 `exec /var/upgrade/sair.v426.golden`，虚拟麦克风将停止工作。

## 七、录音“变快/音质差”的根因与修复

- **根因**：修复前 `pc_mic_bridge.py` 用 `RawOutputStream(channels=1)` 写 VB-CABLE 的 WASAPI 端点。该端点实际是 2 声道 48 kHz，单声道样本被按 `(L,R)=(s[2k], s[2k+1])` 交错读取，消费速率翻倍 → 440 Hz 变约 840–880 Hz（2× 变调），并出现零填充、回绕与相位跳变。
- **受影响的旧录音**：已录制的 AAC 有损录音带有该交错指纹与约 5.3–5.4% 周期零空洞，**不可可靠还原，只能重录**。
- **修复**：`pc_mic_bridge.py` 改为 WASAPI 2 声道（L/R 同数据）、`PolyphaseResampler` 1:3 多相 FIR（16 taps/phase）16 kHz→48 kHz、`VirtualMicSink` 150 ms 预缓冲 + 独立写线程。
- **受控 440 Hz 回环结果**：WASAPI 1ch 输出 → `dom_hz=840.1`、`rms=4698`；WASAPI 2ch 输出 → `dom_hz=440.0`、`rms=5656.9`（理论 5656.85）。
- 详细实测记录见 `firmware/mic-tee/BUILD_AND_TEST.md` §8.8–§8.9 与 `docs/AUDIO_QUALITY_FIX.md`。
- **请重新录音验证**：保持 `start_robot_mic.cmd` 运行，在 Windows 录音机/微信等软件里选择 `CABLE Output (VB-Audio Virtual Cable)`，录 15–30 秒正常说话；若仍有异常，请检查 `--transport` 与设备选择。
