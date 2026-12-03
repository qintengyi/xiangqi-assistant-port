# 象棋助手 - Android 版

## 技术栈
- Kotlin + Jetpack Compose + Material 3
- ONNX Runtime Android 1.17.3（棋盘识别）
- MediaProjection（系统屏幕录制识别棋盘）
- AccessibilityService（无障碍自动下棋）
- 云引擎 HTTP 客户端（多节点轮询 + 故障转移）

## 构建
用 Android Studio 打开 `android/` 目录，或命令行：
```bash
cd android
./gradlew assembleRelease
# 产物：app/build/outputs/apk/release/app-release.apk
```

## 权限说明
1. **屏幕录制**：点击「开始屏幕录制」，系统弹窗授权 MediaProjection
2. **无障碍服务**：系统设置 → 无障碍 → 开启「象棋助手」服务（用于自动下棋点击）
3. **网络**：连接云引擎（默认 http://47.106.203.46:8018）

## 功能
- **棋盘识别**：系统屏幕录制截帧 → ONNX 识别
- **引擎分析**：只接云引擎（A公网 + B内网）
- **自动下棋**：开关默认关闭，开启后无障碍服务模拟点击棋盘交点落子
- **中文记谱**：UCI 转中文纵线记谱

## 单元测试
```bash
cd android
./gradlew test
```
11 项规则引擎测试（与 Windows 版同源）。

## 文件结构
```
android/app/src/main/java/com/xiangqi/assistant/
├── model/BoardState.kt           # 规则引擎
├── engine/EngineClient.kt        # 云引擎客户端+中文记谱
├── recognition/BoardRecognizer.kt # ONNX 识别
├── capture/ScreenCapture.kt      # MediaProjection 屏幕录制
├── accessibility/AutoPlayAccessibilityService.kt # 无障碍自动下棋
└── ui/MainActivity.kt            # Compose Material 3 界面
```
