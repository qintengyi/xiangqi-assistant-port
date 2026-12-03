# 象棋助手 - Windows 版

## 技术栈
- WPF + C# / .NET 8
- ONNX Runtime 1.17.3（棋盘识别）
- Pikafish 引擎（本地 UCI 子进程）
- 云引擎 HTTP 客户端（多节点轮询 + 故障转移）

## 构建
```bash
cd windows/XiangqiAssistant
dotnet build -c Release
dotnet publish -c Release -r win-x64 -o dist --self-contained false
```

## 运行
1. 确保已安装 .NET 8 桌面运行时
2. 运行 `dist/XiangqiAssistant.exe`
3. 可选：将 `pikafish.exe` + `pikafish.nnue` 放在 exe 同目录启用本地引擎

## 功能
- **棋盘识别**：截屏 → ONNX 模型自动定位棋盘 → 整盘识别 90 个交点
- **手动选区**：点击「手动选择棋盘区域」拖拽框选
- **引擎分析**：本地 Pikafish 优先，失败转云引擎（A公网网关 + B内网Pikafish）
- **自动下棋**：开关默认关闭，开启后识别到轮到己方自动点击落子（SendInput）
- **中文记谱**：UCI 着法转中文纵线记谱（炮二平五等）

## 单元测试
```bash
cd windows/XiangqiAssistant.Tests
dotnet run -c Release
```
18 项测试全部通过（FEN/走法/中文记谱/合法性/旋转等）。

## 云引擎
- 默认端点：`http://47.106.203.46:8018`（公网，始终可用）+ `http://192.168.1.9:8017`（内网 Pikafish 主力）
- 可在设置中修改

## 文件结构
```
windows/XiangqiAssistant/
├── Models/BoardState.cs          # 规则引擎（从 Swift 移植）
├── Engine/
│   ├── ChineseNotation.cs        # 中文记谱
│   └── PikafishEngine.cs         # 本地引擎+云客户端+调度器
├── Recognition/BoardRecognizer.cs # ONNX 识别（pose+layout）
├── Capture/ScreenCapture.cs      # GDI 截图+区域选择
├── AutoPlay/AutoPlayManager.cs   # SendInput 自动下棋
├── UI/MainWindow.xaml            # WPF 主界面
└── Assets/                       # ONNX 模型+开局库
```
