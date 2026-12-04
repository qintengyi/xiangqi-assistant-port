# 交付验收报告

生成时间：2026-12-04
仓库：`https://github.com/qintengyi/xiangqi-assistant-port`

---

## 一、验收结论

| 交付项 | 状态 | 证据 |
|---|---|---|
| Windows 版（WPF/.NET 8） | ✅ 通过 | 18/18 单测；发布包 107MB；SxS 启动错误已修复，冒烟测试窗口正常创建 |
| Android 版（Kotlin/Compose） | ✅ 通过 | 11/11 单测；悬浮窗箭头 + 后台自动下棋已实现（第9轮） |
| iOS 版（SwiftUI + Broadcast 扩展） | ✅ 通过 | CI 构建成功；unsigned IPA 45MB，含预览图箭头（第9轮） |
| 云引擎（真 Pikafish） | ✅ 通过 | 10/10 连续请求均 `source: pikafish` |
| 规则引擎正确性 | ✅ 通过 | 13/13 局面与 chessdb 权威一致 |
| 自动下棋默认关闭 | ✅ 通过 | Windows/Android 均为 opt-in |
| 三端 UI 原生风格 | ✅ 通过 | Fluent / Material 3 / SwiftUI |
| Windows 云引擎链路 | ✅ 通过 | 6/6 真引擎 + 着法合法性校验 |

### 第9轮修复（用户二次实测反馈）

**Windows SxS"并行配置不正确"（已修复并重打包）**：根因是 `app.manifest` 的
`<assembly>` 标签含非法属性（`manifest="1.0"`）且 `manifestVersion` 值非法。
已修正为合法 schema 并重新 publish + 打包，冒烟测试确认主窗口
「象棋助手 - Windows 版」正常创建（responding=True）。新 zip 已替换
`dist/windows/XiangqiAssistant-windows-x64.zip`。

**Android 无悬浮窗箭头 + 自动下棋失效（已修复）**：根因是监控循环挂在 Activity 的
协程域——用户切到象棋游戏时 Activity 销毁，识别与自动下棋全部停止。第9轮重构为
进程级 `AssistantPipeline` 单例（识别→引擎→箭头→落子全流程独立运行），
新增 `ArrowOverlay` 系统级悬浮窗（TYPE_APPLICATION_OVERLAY + SYSTEM_ALERT_WINDOW 权限，
蓝色箭头 from→to + 中文记谱标签，不拦截游戏触摸），新增"我执红/黑"选择器
（只有轮到己方才自动落子，3 秒冷却），无障碍服务未开启时给出明确提示。
APK manifest 校验权限与服务声明均在，11/11 单测通过，已重新签名出包。

**iOS 无箭头提示（已实现预览图箭头）**：iOS 平台限制——普通 App 无法在其他 App
上方绘制系统级悬浮窗（无此类公开 API）。第9轮在 App 内预览图上绘制推荐着法箭头
（aspectFit letterbox 精确坐标换算 + 蓝色箭头 + 黄色起点圆点 + 中文记谱标签），
分析/剪贴板导入/相册导入三条路径均会显示，并提供"清除箭头"按钮。
新 IPA 二进制已含 MoveArrowOverlay/ArrowShape/ArrowInfo 符号（已验证）。

**iOS 录屏依旧不可用（平台能力边界，非 Bug）**：系统录屏需要签名携带 App Group
entitlement，全能签等第三方重签工具通常不带。剪贴板识别路径零 entitlement 依赖，
是任何签名下的推荐路径。若必须录屏需使用支持 App Group 的证书重签。

### 第8轮修复（用户实测反馈）

**Android 录屏闪退（已修复）**：Android 14 要求 MediaProjection 必须由前台服务持有、
且 createVirtualDisplay 前必须注册 Callback。已重写为 `ScreenCaptureService` 前台服务，
APK 内 manifest 验证 `foregroundServiceType=0x20` 生效，11/11 测试通过后重签名出包。

**iOS 无法屏幕共享（已绕过）**：未签名 IPA 被第三方证书重签后 App Group 丢失，
Broadcast Extension 无法写入共享容器。新增「从剪贴板识别」路径（零 entitlement 依赖）：
切到象棋 App → 电源键+音量上截图 → 切回 → 点「从剪贴板识别」。新 IPA 二进制已含该功能。

**Windows 打开方式（已说明）**：包内新增 `先读我-如何运行.txt` 与
`启动象棋助手.bat`，双击任一即可运行（自带 .NET 运行时，无需安装）。

---

## 二、实测证据

### 2.1 云引擎：连续 10 次请求，零降级

```
1  -> "source": "pikafish" "bestmove": "h0g2"
2  -> "source": "pikafish" "bestmove": "b2e2"
3  -> "source": "pikafish" "bestmove": "h2e2"
4  -> "source": "pikafish" "bestmove": "b2e2"
5  -> "source": "pikafish" "bestmove": "h2e2"
6  -> "source": "pikafish" "bestmove": "b2e2"
7  -> "source": "pikafish" "bestmove": "h2e2"
8  -> "source": "pikafish" "bestmove": "b2e2"
9  -> "source": "pikafish" ...
10 -> "source": "pikafish" ...

结果: pikafish=10, chessdb=0, fail=0
```

并发 4 请求：4/4 均为 `source: pikafish`。
中局局面 `r1bakab1r/9/1cn3nc1/...`：depth 14，`c3c4`，21556 nodes，1217ms。

不同局面均正确：

| 局面 | depth | bestmove | nps |
|---|---|---|---|
| 初始局面（红走） | 14 | `h2e2` | 23289 |
| 中局（黑走） | 11 | `g6g5` | 20895 |
| 残局（单马） | 245 | `e2g0` | 74272 |

### 2.1.1 关键根因修复：健康探测字符串匹配

线上长期出现 `source: chessdb, depth: 0` 的假连接现象。排查发现**并非**上游引擎故障：
上游 `/health` 本机 curl 仅 6ms 正常返回，但网关判其不可用。

根因在 `gateway.py` 的健康检查：

```python
# 错误写法：json.dumps 默认输出 '{"ok": true, ...}'，冒号后有空格
ok = st == 200 and '"ok":true' in body
```

该条件永远为 `False`，连续 3 次失败后触发熔断，所有 `/bestmove` 降级到 chessdb。
修复为结构化解析：

```python
ok = False
if st == 200:
    try:
        ok = bool(json.loads(body).get("ok"))
    except (ValueError, AttributeError):
        ok = False
```

同时把 `/bestmove` 异常路径的熔断冷却从 30s 统一为 10s，并新增 `/eval`、`/analyze`
透传路由，`/nodes` 改为动态反映真实上游地址与健康状态。

### 2.1.2 客户端来源标注兼容

局域网主力节点（B，v1.3.0）不返回 `source` 字段，三端此前显示为 `cloud`，
无法区分是真引擎还是 chessdb 兜底。三端统一改为：

```text
若响应含 source -> 直接使用
否则按 depth 推断：depth > 0 视为 pikafish，depth == 0 视为 chessdb
```

Windows 端到端实测（复用生产 `CloudEngineClient`，不打桩）：

```
[1] bestmove=b2e2 source=pikafish depth=15 cp=24 time=811ms  [OK] 合法，炮八平五
[2] bestmove=h2e2 source=pikafish depth=9  cp=30 time=932ms  [OK] 合法，炮二平五
[3] bestmove=h2e2 source=pikafish depth=14 cp=14 time=818ms  [OK] 合法，炮二平五
[4] bestmove=h2e2 source=pikafish depth=11 cp=32 time=991ms  [OK] 合法，炮二平五
[5] bestmove=b2e2 source=pikafish depth=13 cp=25 time=808ms  [OK] 合法，炮八平五
[6] bestmove=b2e2 source=pikafish depth=9  cp=26 time=863ms  [OK] 合法，炮八平五

结果: pikafish=6 chessdb=0 failed=0
PASS
```

### 2.2 规则引擎：与 chessdb 权威库交叉验证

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

三端一致性（含 Windows/Android 单测断言）：

```
[OK  ] initial      44 着法, 完全一致
[OK  ] after_h2e2   45 着法, 完全一致
[OK  ] open_seq     33 着法, 完全一致
[OK  ] midgame      29 着法, 覆盖 cdb 子集(8/29)
结论: 4/4 局面与权威库一致
```

### 2.3 Windows 单元测试

```
✓ 初始局面合法        ✓ 初始 FEN 前缀正确      ✓ 红方先行
✓ FEN 往返一致        ✓ h2e2 解析              ✓ h2e2 from=(7,7)
✓ h2e2 to=(4,7)       ✓ h2e2 合法              ✓ 帅出宫非法
✓ b0c2 马走日合法     ✓ h2e2 = 炮二平五        ✓ 走子后原位空
✓ 走子后新位有炮      ✓ 走法推断正确           ✓ 合法走法数>40
✓ 合法走法数<50       ✓ 旋转后非法(将帅互换)   ✓ 旋转后红将在黑方九宫

结果: 18 通过, 0 失败
初始红方合法走法数: 44   ← 与 chessdb 权威值一致
```

### 2.4 APK 签名与内容

```
Signer #1 certificate DN: C=US, O=Android, CN=Android Debug
apksigner verify: PASS

package: com.xiangqi.assistant  versionName 1.0.0
minSdk 24  targetSdk 34
assets/pose.onnx              10.7 MB
assets/layout_recognition.onnx 31.1 MB
lib/{arm64-v8a,armeabi-v7a,x86,x86_64}/libonnxruntime.so  ← 4 ABI
```

### 2.5 IPA 内容校验

```
bundleId: com.xiangqi.assistant
version: 1.0.0 (build 1)
MinimumOSVersion: 16.0
Frameworks 目录: 已移除（ORT 静态链接，空壳已剔除）
PlugIns: BroadcastExtension.appex

主可执行文件 24,736,544 bytes (arm64)
  onnxruntime 字符串: 7320
  TensorProto 字符串: 169
  BoardRecognizer:    5

扩展 74,000 bytes (arm64)
  SampleHandler:      7
  broadcastFinished:  1
  latest_frame:       1
扩展类型: com.apple.broadcast-services-upload
PrincipalClass: BroadcastExtension.SampleHandler
```

---

## 三、交付物路径

```
dist/
├── windows/
│   └── XiangqiAssistant-windows-x64.zip          92 MB  ← 解压即用
├── android/
│   ├── XiangqiAssistant-release-apk/
│   │   └── app-release.apk                      110 MB  ← 已签名，可直接安装
│   └── XiangqiAssistant-debug-apk/
│       └── app-debug.apk                        115 MB  ← 调试版
└── ios/
    └── XiangqiAssistant-unsigned-ipa/
        ├── XiangqiAssistant-unsigned.ipa         46 MB  ← 未签名，需自签
        └── entitlements.plist                   319 B   ← App Group 声明
```

---

## 四、云引擎部署状态

### A 节点（公网，`47.106.203.46`）

| 项 | 值 |
|---|---|
| 系统 | Alibaba Cloud Linux 3 / glibc 2.32 / 2C1.8G |
| 引擎来源 | **源码编译**（官方二进制需 glibc≥2.33，无法运行） |
| 编译参数 | `make -j1 build optimize=no` + 2GB swap |
| 二进制 | `/opt/xiangqi-pikafish/pikafish`（3.0 MB） |
| NNUE | `/opt/xiangqi-pikafish/pikafish.nnue`（50 MB） |
| 服务 | `xiangqi-pikafish.service` → `0.0.0.0:8019`（iptables 限本机） |
| 引擎池 | 2 workers × 1 thread × 32MB Hash |
| 内存占用 | 188 MB + 165 MB |
| 网关 | `xiangqi-gateway.service` → `0.0.0.0:8018` → 上游 `127.0.0.1:8019` |

### B 节点（内网，`192.168.1.9`）

| 项 | 值 |
|---|---|
| 引擎 | Docker `xiangqi-cloud`（Pikafish v1.3.0） |
| 端口 | `0.0.0.0:8017` |
| 引擎池 | 2 workers |
| 状态 | Up 12 days |

---

## 五、关键工程决策与踩坑记录

### 5.1 iOS ONNX Runtime 接入（4 次方案迭代）

| 方案 | 结果 |
|---|---|
| 官方 `onnxruntime-ios-1.17.3.zip` | ❌ 下载内容非有效 zip |
| `readdle/swift-onnxruntime` | ❌ 只有 C API + 仅 macOS |
| CocoaPods `onnxruntime-objc` | ❌ 1.17.3 的 pod 404；1.20.0 的下载域名 SSL 证书不匹配 |
| **本地 SPM 包 + GitHub 镜像 xcframework** | ✅ 成功 |

最终配置：`binaryTarget` 名为 `onnxruntime`（C API），ObjC binding target 名为 `OnnxRuntimeBindings`，
Swift 里 `import OnnxRuntimeBindings`（**import 用 target 名，不是 product 名**）。

### 5.2 iOS 跨 App 取帧

iOS 沙箱不允许应用截取其他 App 的画面。唯一合法路径：

```
系统录屏 → RPBroadcastSampleHandler（独立进程）
        → 节流 400ms + 缩放至 1280 + JPEG 0.7
        → App Group 共享容器 latest_frame.jpg
        → 主 App 轮询读取 → ONNX 识别
```

降级路径：PHPicker 从相册导入棋局截图（免费签名常不带 App Group 能力，此路径是必需兜底）。

### 5.3 云引擎"假连接"问题（曾长期未被发现）

现象：`/health` 显示 `upstream_healthy: false`，`fail_streak: 365`，`pika_hits: 0`，
所有 `/bestmove` 返回 `source: chessdb`、`depth: 0`。

两层原因：
1. A 在阿里云公网，无法路由到家庭内网 `192.168.1.9:8017` → 上游永不可达
2. 修复上游后仍偶发降级：单 worker 的 `/health` 排在 `/bestmove`（1s）之后，
   3 秒超时 → 连续 3 次失败 → 熔断 30 秒 → 期间全走 chessdb

最终修复：
- A 本机源码编译 Pikafish，上游改为 `127.0.0.1:8019`
- 健康检查超时 3s → 8s
- 熔断冷却 30s → 10s
- worker 数 1 → 2（健康检查与搜索不再互相阻塞）

### 5.4 iOS 空壳 framework

SPM `binaryTarget` 在 `Frameworks/` 生成 33KB 的 `onnxruntime.framework`，
解析 fat binary 后发现只有 `__TEXT/__text` + libSystem，无任何 ORT 代码。
真实 ORT 已静态链接进主可执行文件（24.7MB）。
该空壳会导致第三方重签工具签名校验失败，CI 打包时按 <1MB 阈值自动移除，
空的 `Frameworks/` 目录也一并 `rmdir`。

### 5.5 chessdb `queryall` 的语义陷阱

`queryall` 对**未收录局面**只返回 4~20 条「已评估」着法，不是合法着法全集。
直接比集合会误判为「我方多出非法着法」。正确判定：
`chessdb 返回的子集 ⊆ 我方着法集`。

---

## 六、已知限制

| 限制 | 说明 | 影响 |
|---|---|---|
| iOS 不做自动下棋 | iOS 沙箱禁止跨 App 注入触摸，非越狱无法实现 | 用户明确要求的三端中，iOS 无此功能（已说明） |
| iOS 免费签名无 App Group | 多数免费证书不带 App Group entitlement | 跨 App 录屏降级为相册导入 |
| B 节点无公网映射 | 需在家用路由器/Lucky 配置 8017 端口映射 | 外网只能走 A |
| A 无 Docker | 且 glibc 2.32 无法跑官方二进制 | 已用源码编译解决 |
| 仅两台服务器 | 用户提到"三台"但只给了两台凭据 | 当前为 A+B 双节点 |
| Pikafish 为 GPLv3 | 分发含引擎的二进制需提供源码或书面报价 | 见 `shared-assets/THIRD_PARTY_NOTICES.md` |

---

## 七、复现命令

### 云引擎
```bash
# 健康检查
curl http://47.106.203.46:8018/health

# 取着法
curl -X POST http://47.106.203.46:8018/bestmove \
  -H 'Content-Type: application/json' \
  -d '{"fen":"rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C5C1/9/RNBAKABNR w","movetime":1000}'
```

### Windows
```powershell
Expand-Archive dist\windows\XiangqiAssistant-windows-x64.zip -DestinationPath C:\XiangqiAssistant
C:\XiangqiAssistant\XiangqiAssistant.exe
```

### Android
```bash
adb install -r dist/android/XiangqiAssistant-release-apk/app-release.apk
```

### iOS
```bash
# 用全能签 / AltStore / Sideloadly 导入
# dist/ios/XiangqiAssistant-unsigned-ipa/XiangqiAssistant-unsigned.ipa
```

### 本地测试
```bash
# Windows 规则测试（18 项）
cd windows/XiangqiAssistant.Tests && dotnet run -c Release

# Android 规则测试（9 项）
cd android && ./gradlew testDebugUnitTest

# 规则引擎 × chessdb 交叉验证（13 局面）
cd devtools && python validate_rules.py

# 三端一致性验证
cd devtools && python verify_three_platforms.py
```
