# 虚拟麦克风录音“变快/音质差”的根因与修复

## 1. 现象

通过 `pc_mic_bridge.py --virtual-mic` 写入 VB-Audio Virtual Cable 后，目标软件录音听感“加快、音调变高、音质差”，约 5% 时间出现周期零空洞。

## 2. 根因

修复前 `SinkSet` 使用：

```python
sd.RawOutputStream(device=<WASAPI CABLE Input>, channels=1, samplerate=16000, dtype='int16')
```

VB-CABLE 的 WASAPI 端点实际对外是 **2 声道 48 kHz**。单声道样本流被驱动按立体声交错 `(L, R) = (s[2k], s[2k+1])` 解释，消费速率翻倍：

- 440 Hz 受控输入 → 实测主频约 840–880 Hz（2× 变调）；
- 有效样本在 1/5/10/20 ms 缓冲边界被重新解释，产生零填充、回绕与相位跳变；
- 该问题与设备端 `mic_tee`、ZMIC 协议、`adb-hexdump` 传输的采样率无关（设备侧 WAV 与 `CABLE Output` 回环在修复后均正确）。

### 受控 440 Hz 回环对照

| 输出方式 | 主频 | RMS | 结果 |
|---|---|---|---|
| WASAPI `channels=1` | ≈840.1 Hz | 4698 | 损坏（2× 交错变调、零填充） |
| WASAPI `channels=2`（L/R 同 440 Hz） | 440.0 Hz | 5656.9（理论 5656.85） | 正确 |

### 旧录音为何不可还原

已录制的 AAC 文件可测出 `L[k]=s[2k], R[k]=s[2k+1]` 交错指纹、约 5.3–5.4% 的 20/60/80 ms 周期零空洞及 >8 kHz 伪影；叠加 AAC 有损编码后信息不可逆，**只能重录**。

## 3. 修复（`robot-mic/pc_mic_bridge.py`）

1. **立体声输出**：`SinkSet` 优先以 `channels=2` 打开 WASAPI `RawOutputStream`（失败才回退 1）；`expand_mono_channels()` 把单声道样本复制到 L/R。
2. **多相 FIR 重采样**：`PolyphaseResampler` 实现整数比 1:3（16 kHz → 48 kHz）多相 FIR，16 taps/phase（Blackman-windowed sinc），固定 320→960 样本/帧，消除浮点相位抖动与线性插值镜像混叠；非整数比或非 48 kHz 设备回退到线性 `StreamResampler`。
3. **预缓冲与写线程**：`VirtualMicSink` 150 ms 预缓冲 + 独立写线程，解耦 adb-hexdump 突发与 WASAPI 输出；退出时等待排空并输出 `underflows`/`overflow_bytes` 统计。
4. **设备解析**：`resolve_sounddevice_device()` 支持名称子串或数字索引，名称匹配时优先 WASAPI 端点，避免 MME/DirectSound/WASAPI 同名端点导致的 `Multiple ... devices found`。

## 4. 验证

- 离线自测：`firmware/mic-tee/tests/run_pc_bridge_selftest.py` → `RESULT: ALL PASS`（含多相重采样频率/RMS、单声道→立体声扩展、设备解析、坏头重同步）。
- 受控 440 Hz：WASAPI 2ch 输出主频 440.0 Hz、RMS 5656.9。
- 真机 15 s 虚拟麦：日志 `@ 48000 Hz stereo (PolyphaseResampler, 150 ms prebuffer)`、`closing (underflows=0, overflow_bytes=0)`、`frames=746 drop=1 pcm_bytes=477440 resyncs=0 bad_headers=0 reconnects=0`，`rc=0`；`CABLE Output` 实录推流期间每秒 RMS 31–67（非静音），推流前后为 0。

## 5. 使用与限制

- 目标软件麦克风选择 **`CABLE Output (VB-Audio Virtual Cable)`**；启动入口 `robot-mic/start_robot_mic.cmd`，详见 `docs/VIRTUAL_MIC_SETUP.md`。
- **不要**把 VB-CABLE 的 WASAPI 端点改成 `channels=1`。
- WASAPI 共享模式 + 部分采集端在个别运行中仍可能观察到 8 ms 级零空洞（bridge 自身 `underflows=0`）；若重录后仍有轻微爆音，可增大预缓冲或改用 WASAPI 事件驱动。
- 旧录音请重录 15–30 秒正常说话复验。
