# NOTICE / 致谢与第三方组件边界

## 上游与社区致谢

- **tojoevan/xiaozhi-zhiban-1x**（`main` `a09991b`，MIT，Copyright (c) 2025 xiaozhi-zhiban contributors）
  - `sair` v4.2.6 预编译基线及 `mic_tee` 补丁所针对的上游源码树。
  - `sair.v426.golden` 与 `sair.patched` 均基于该基线构建。历史补丁 `sair_v426_mic_tee.patch` 仅包含 `mic_tee` 相关最小改动；v1.0.1 新增 `sair_v426_mic_tee_0x39.patch`（干净基线完整补丁，含 `mic_tee` + 顶部触摸 `0x39` 防抖）与 `0x39_only.patch`（仅 `include/app_context.h`、`src/main.c` 的增量补丁）。
- **moyu929/xiaozhi-zhiban** 与 **xiaozhi** 社区
  - 底层小智语音助手架构与设备软件生态。
- **ChrisTheCoolHut/uClibc-Cross-Compilers**
  - 交叉编译工具链来源（Buildroot 2019.05-rc2，GCC 7.4.0，`arm-buildroot-linux-uclibcgnueabi`，soft-float）。
  - 归档：`arm-buildroot-linux-uclibcgnueabi_sdk-buildroot.tar.xz`
  - SHA-256：`b0f0b110b3f69ed9bb52d9b5f799c575cef7f00c70ce14ce609a339b9502c3b6`
  - **本仓库不打包/再分发 SDK 二进制**，仅在文档中给出上游获取方式与校验值。

## 第三方组件边界（不随仓库分发）

- **VB-Audio Virtual Cable**（VB-Audio 专有免费/捐赠软件）：请从 VB-Audio 官方网站下载安装；本仓库不包含 `VBCABLE_Driver_Pack*.zip` 或任何驱动、安装器文件。
- **Android Platform Tools (`adb.exe`)**：由用户自行安装并加入 `PATH`，或通过 `ZHIBAN_ADB` / `--adb-path` 指定。
- **FFmpeg**：可选，仅用于 `--stdout-raw` 管道验证；不打包。
- **Navidrome、Python、PyQt5、sounddevice、numpy、Pillow、requests**：由用户按 `zhiban-center/requirements.txt` 与文档自行安装；不打包。
- **原厂闭源系统库**：不分发设备提取的 `libc.so.0`、`libapplib.so`、`libaudio_recorder.so`、`libaudio_service_api.so` 等文件。
- **上游 `sair` 源码树与 `xwebd` / `music-web` / `dsh_disp`**：不在本仓重复分发，请从下列仓库获取：
  - `https://github.com/niuniu668/zhiban1x-xiaozhi-base`
  - `https://github.com/niuniu668/zhiban1x-xiaozhi-speaker`
  - `https://github.com/niuniu668/zhiban1x-dsh-secondary-screen`

## 免责声明

本仓库为面向用户自有设备的**用户态 `/var/upgrade` 扩展与 PC 辅助工具**，非官方固件；不刷写 rootfs、内核或 bootloader。固件补丁与部署脚本存在使设备进入异常状态的风险，请在理解 `docs/DEPLOY_AND_ROLLBACK.md` 并完成备份后自行决定是否部署。仓库不含任何真实设备序列号、用户目录、私有网络地址、密钥或用户录音。

## v1.0.1 第三方构建路径与已知限制

1. 5 条上游 `libmbedtls.a` 构建绝对路径继承自 v1.0.0/golden，非本次新引入；来自预编译静态库，不含本机用户名/设备号/凭据，未改写已验收 ELF。
2. 保护窗 1s/1.5s，持续 >1s 连发未覆盖，真机防抖手感未实测闭环；仅承诺拦截 200–500ms 间隔短时连发。
3. 设备端仅 MD5 校验（无 `sha256sum`），PC 侧 SHA-256 已知；新 `sair.patched` MD5 `ff9246f7716ed82d635dae17e49daa91`、SHA-256 `a6a0b4a57561cf533716a1531af96e7cb4c9cd8b6e39963cfc4a3b973169ba81`。
4. 内嵌 4.2.7 与 v1.0.0 相同，须用 SHA-256 区分版本（旧 `f4903ad1…` / 新 `a6a0b4a5…`）。

## 许可

本项目代码与文档以 **MIT License** 发布，见 `LICENSE`。上游组件与第三方软件遵循各自许可证。
