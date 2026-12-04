# 象棋助手 · 三端移植交付说明

> 源项目：[sunqinji666-dotcom/xiangqi-assistant](https://github.com/sunqinji666-dotcom/xiangqi-assistant)（macOS Swift）
> 移植仓库：`https://github.com/qintengyi/xiangqi-assistant-port`

本目录是**可直接使用的交付包**。三端共用同一套识别模型、规则引擎与云引擎节点。

---

## 一、交付物清单

| 平台 | 文件 | 大小 | 说明 |
|---|---|---|---|
| **Windows** | `dist/windows/XiangqiAssistant-windows-x64.zip` | ~95 MB | 解压即用，含 exe + 本地 Pikafish 引擎 + NNUE + ONNX 模型 |
| **Android** | `dist/android/XiangqiAssistant-release-apk/app-release.apk` | ~115 MB | 已签名（debug keystore），可直接安装 |
| **Android** | `dist/android/XiangqiAssistant-debug-apk/app-debug.apk` | ~120 MB | 调试版，带调试符号 |
| **iOS** | `dist/ios/XiangqiAssistant-unsigned.ipa` | 见 CI | **未签名**，需自签/企业签后安装 |

---

## 二、三端能力矩阵

| 能力 | Windows | Android | iOS |
|---|---|---|---|
| 棋盘识别（ONNX 双模型） | ✅ 截屏 | ✅ MediaProjection | ✅ ReplayKit Broadcast |
| 引擎 | 本地 Pikafish **优先** + 云兜底 | 仅云引擎 | 仅云引擎 |
| 自动下棋 | ✅ SendInput（默认关） | ✅ 无障碍手势（默认关） | ❌ 系统限制，不提供 |
| 中文记谱 | ✅ | ✅ | ✅ |
| 高 DPI | ✅ PerMonitorV2 | — | — |

**关于 iOS 不做自动下棋**：iOS 沙箱不允许应用向其他应用注入触摸事件，非越狱设备无法实现。Windows 与 Android 按你的要求都做了，且**默认关闭**，需手动开启。

---

## 三、云引擎

| 节点 | 地址 | 引擎 | 状态 |
|---|---|---|---|
| **A（公网）** | `http://47.106.203.46:8018` | 源码编译 Pikafish（本机 8019） | ✅ 对外可直连 |
| B（内网） | `http://192.168.1.9:8017` | Docker Pikafish v1.3.0，2 workers | ✅ 已稳定运行 12 天 |

A 服务器的**关键工程事实**（重要，避免后续误判）：

- A 是 Alibaba Cloud Linux 3 / **glibc 2.32**，官方预编译 Pikafish 需要 glibc ≥ 2.33，**无法直接运行**。
- A 只有 **2 核 1.8GB 内存**，`make -j2` 编译会 OOM（`Killed signal terminated program cc1plus`）。
- 解决方式：加 2GB swap + `make -j1 build optimize=no` → 编译成功，产出 3.0MB 二进制。
- 最终架构：A 本机跑 Pikafish（`127.0.0.1:8019`，仅本机可访问）+ 网关（`8018`）代理并做 chessdb 兜底。
- 此前 A 的网关上游指向 `192.168.1.9:8017`，但 A 在阿里云公网**无法路由到家庭内网**，
  导致 `upstream_healthy` 长期为 `false`、失败 360+ 次，所有请求实际都走 chessdb 兜底（`depth: 0`）。
  现已改为本机上游，实测返回真引擎结果。

**实测输出（外网直连 A）**：
```json
{"ok": true, "depth": 14, "score_cp": 24,
 "pv": ["h2e2","h9g7","h0g2","i9h9","i0h0","g6g5","b0c2","h7h3","c3c4","b7e7","a0b0"],
 "nodes": 19121, "nps": 23289, "bestmove": "h2e2", "ponder": "h9g7",
 "time_ms": 820, "source": "pikafish"}
```

健康检查：
```bash
curl http://47.106.203.46:8018/health
# {"ok":true, "upstream_healthy":true, "stats":{"pika_hits":1,...}}
```

> 若要把 B 的 Pikafish 也开放到公网，需要在家用路由器 / Lucky 上做 `8017` 端口映射（当前未配置）。

---

## 四、安装与使用

### Windows
1. 解压 zip 到任意目录（**不要**放在含中文或空格的深层路径）。
2. 双击 `XiangqiAssistant.exe`（需 .NET 8 桌面运行时；若缺失，装 `windowsdesktop-runtime-8.x-win-x64`）。
3. 「开始识别」→ 自动截图识别；识别不准时用「手动选择棋盘区域」框选。
4. 「分析」取推荐着法；确需托管时再打开「自动下棋」开关。

### Android
1. 安装 `app-release.apk`（允许「未知来源」）。
2. 首次进入授予**屏幕录制**权限（系统弹窗，选「整个屏幕」）。
3. 若要自动下棋：设置 → 无障碍 → 开启「象棋助手」服务。
4. 主界面「开始录屏」→ 切到象棋 App → 回本 App 点「识别」/开启「连续监控」。

### iOS
1. `XiangqiAssistant-unsigned.ipa` 用 **全能签 / AltStore / Sideloadly / 爱思助手** 自签安装（需你自己的 Apple ID 或 p12 证书）。
2. 打开 App →「开始系统录屏」→ 在系统录屏列表里选「象棋助手录屏」扩展 → 开始录制。
3. 切到象棋游戏，再切回本 App，点「识别一次」或开「连续监控」。
4. **如果自签证书不含 App Group 能力**（多数免费证书都不含）：跨 App 取帧会失效，App 会提示 "App Group 不可用"，此时用「从相册导入棋局」——在象棋 App 截图后回本 App 导入，识别与推荐完全一致。

> iOS 的跨 App 取帧依赖 Broadcast Upload Extension + App Group，这是 iOS 上唯一合法的跨 App 画面获取方式。免费签名一般不带 App Group entitlement，所以相册导入是必须保留的可靠路径，已实现。

---

## 五、测试状态

| 项目 | 结果 |
|---|---|
| **规则引擎 × chessdb 权威交叉验证** | **13/13 局面 sound**（8 个着法集完全一致，5 个完全覆盖 chessdb 子集） |
| Windows 规则引擎单测 | **18/18 通过**（FEN、走法生成、合法性、中文记谱、旋转、时序共识） |
| Android 规则引擎单测 | **9/9 通过**（GitHub Actions `testDebugUnitTest`） |
| Android 构建 | **通过**（release + debug APK，run 47183346040） |
| iOS 构建 | **通过**（run 47286510329 / 47315987960，unsigned IPA 46MB） |
| iOS 二进制验证 | 主程序 arm64 + ORT 静态链接（`onnxruntime`×7320）；扩展含 `SampleHandler` |
| 云引擎 `/bestmove` | **实测通过**，`source: pikafish`、`depth 14`、`nps 23289` |
| APK 签名校验 | **通过**（apksigner verify，debug 证书） |
| IPA 结构校验 | 空壳 `onnxruntime.framework` 已剔除（否则重签工具会失败） |

### 规则引擎交叉验证详情

用 chessdb.cn 的 `queryall`（权威云库）对拍 Python 版规则引擎：

```
[OK  ] initial: 44 moves match chessdb (full set)
[OK  ] seq_1:   45 moves match chessdb (full set)
[OK  ] seq_2:   35 moves match chessdb (full set)
[OK  ] seq_3:   42 moves match chessdb (full set)
[OK  ] seq_4:   34 moves match chessdb (full set)
[OK  ] seq_5:   38 moves match chessdb (full set)
[OK  ] seq_6:   33 moves match chessdb (full set)
[OK  ] seq_7:   38 moves match chessdb (full set)
[OK* ] seq_9:   39 legal moves, chessdb partial 18 (all covered)
[OK* ] seq_10:  32 legal moves, chessdb evaluated subset 4 (all covered)
[OK* ] midgame: 29 legal moves, chessdb evaluated subset 8 (all covered)
[OK  ] in_check: 2 moves match chessdb (full set)
[OK  ] check_with_pieces: 1 moves match chessdb (full set)
=== 13/13 positions sound ===
```

> 注意：chessdb `queryall` 对**未收录局面**只返回少量「已评估」着法（4~20 条），
> 并非合法着法全集。验证必须分层判定（chessdb 子集必须被我方完全覆盖），
> 直接比较集合会误判为「多出非法着法」。

---

## 六、许可

- 上游项目：MIT。
- **Pikafish：GPLv3** —— 分发含 Pikafish 的二进制时须一并提供源码或书面报价，详见 `shared-assets/THIRD_PARTY_NOTICES.md`。
- NNUE 权重与 ONNX 模型再分发条款请自行确认上游授权。

---

## 七、仓库结构

```
象棋移植/
├── windows/            # WPF + .NET 8
├── android/            # Kotlin + Compose Material 3
├── ios/                # SwiftUI + Broadcast Extension
├── cloud-engine/       # 云引擎（gateway.py + cloud_server.py + Dockerfile）
├── shared-assets/      # 三端共用模型与开局库
├── dist/               # 交付产物（windows zip / android apk / ios ipa）
└── .github/workflows/  # Android + iOS 云编译
```
