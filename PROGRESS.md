# 进度日志 PROGRESS

> 约定：新条目写在最上面；每完成一小部分必须记录。「下一步」条目始终保持在最顶。

---

## 2026-12-04 (第1轮)

### 状态：调研完成，Windows 版开工

**已完成**
- [x] 调研原项目（macOS Swift）：完整读通识别管线（pose+layout 双 ONNX）、BoardState 规则引擎、UCI/中文记谱、Pikafish UCI 对接、自动落子坐标换算（AutoPlayManager，原项目有但未随正式构建启用）。
- [x] 下载原项目源码（tarball 111MB）到 `xiangqi-assistant-upstream/`。
- [x] 提取三端共用资产到 `shared-assets/`：pose.onnx、layout_recognition.onnx、opening_book_v1.json、pikafish.nnue、THIRD_PARTY_NOTICES.md。
- [x] 实测验证 chessdb.cn 云库 API 可用（正确的端点是 `chessdb.php`，FEN 字母约定 N/B、红=w）。
- [x] 确认本机 gh CLI 已登录 qintengyi（repo+workflow 权限）→ iOS 云编译链路可行。
- [x] 写交接文档 HANDOFF.md（本文件）。
- [x] 后台进行中：.NET 8 SDK 安装（winget）；官方 Pikafish 2026-09-06 Windows 7z 下载。

**用户未答复的关键问题（按合理默认推进，用户可随时改）**
1. 云节点：默认 chessdb.cn + 可配置自建节点（cloud-engine 部署包会交付）。
2. GitHub 云编译：推到 qintengyi 名下新建公开仓库。
3. 安卓自动下棋：无障碍服务实现（不依赖 root）。
4. 手机端测试：Android 用逻辑单元测试+云构建验证（本机无模拟器）；iOS 云构建+自测指南。

**下一步**：Windows 版核心代码（Models 规则引擎移植 → ONNX 识别 → 截图 → 引擎 → UI → 自动落子 → 测试）。

---

## 2026-12-04 (第2轮 - 接手)

### 状态：阶段0完成，阶段1云引擎部署进行中

**已完成（阶段0）**
- [x] 接手项目，读取HANDOFF.md和PROGRESS.md，确认三端代码全空、仅完成调研+资产提取
- [x] 向用户确认4个关键决策：Windows用WPF+.NET8、iOS走GitHub Actions出ipa、自动下棋提供开关默认关闭、安卓不内置本地引擎
- [x] 用户提供两台服务器：A(47.106.203.46,阿里云,2核1.8G,公网静态)、B(192.168.1.9,Ubuntu,6核15G,内网+动态公网111.58.215.55)
- [x] 深入读透上游Swift源码：BoardState规则引擎(614行)、BoardRecognizer(457行)、TheOnePose/Layout双ONNX识别器、PikafishEngine UCI对接(684行)、OpeningBook开局库(432行)、AutoPlayManager自动落子(124行)、ChineseNotation中文记谱(126行)
- [x] 检查本机工具链：.NET 8.0.428 SDK ✓、Node 22.22.2 ✓、gh CLI已登录qintengyi(repo+workflow) ✓
- [x] 发现服务器B已有可运行的Pikafish云引擎v1.3.0(Docker容器,端口8017,API: /health /bestmove /eval /analyze)，实测初始局面b2e2正确，保留作为主力节点
- [x] 服务器A清理(无残留象棋项目)+装好nginx1.24
- [x] 设计云引擎网关gateway.py(Pikafish反代+chessdb代理缓存+健康检查+故障转移)，已部署到A(端口8018,systemd服务运行中)
- [x] 确认网络拓扑：A(公网静态)无法直连B(内网192.168.1.9)；B有动态公网111.58.215.55但22/8017端口未映射到公网

**架构定稿**
- B(192.168.1.9:8017)：主力Pikafish云引擎(已运行,Docker,2worker×3thread×256MB)
- A(47.106.203.46:8018)：网关(chessdb代理+缓存) + 备份Pikafish(轻量1worker×1thread×64MB，传输中)
- 客户端内置双端点[A:8018, B:8017]，A始终可用(chessdb兜底)，B为内网/同局域网直连快路径
- B公网访问需用户在路由器/Lucky面板做端口映射(8017→公网)，后续提供指引

**进行中**
- 后台传输Pikafish二进制(6.8MB)+nnue(50MB)+cloud_server.py从B→本地→A
- 传输完成后在A部署轻量Pikafish云引擎服务

**下一步**
- 完成A的Pikafish备份节点部署+联通测试
- 开始Windows版(WPF+.NET8)核心代码：BoardState规则引擎移植→ONNX识别→截图→引擎→UI→自动落子→测试

---

## 2026-12-04 (第3轮 - Windows版完成)

### 状态：阶段1云引擎完成，阶段2 Windows版完成

**已完成（阶段1云引擎）**
- [x] 服务器B保留现有Pikafish云引擎v1.3.0(Docker,端口8017,2worker×3thread×256MB)，实测b2e2正确
- [x] 服务器A部署gateway.py网关(端口8018,systemd)：chessdb代理+缓存+健康检查+故障转移，公网http://47.106.203.46:8018始终可用
- [x] 修复gateway.py的Python3.6兼容(ThreadingHTTPServer)和chessdb响应null字节清理
- [x] 发现A的glibc版本不足(GLIBC_2.38)无法跑Pikafish，确认A专注做网关+chessdb代理
- [x] 最终架构：B(内网Pikafish主力) + A(公网网关chessdb兜底)，客户端双端点轮询+故障转移

**已完成（阶段2 Windows版 WPF+.NET8）**
- [x] BoardState.cs 规则引擎从Swift精确移植(614行→C#，含FEN/走法生成/合法性/将军/旋转/时序共识)
- [x] ChineseNotation.cs 中文记谱移植(炮二平五等GB/T 14085标准)
- [x] PikafishEngine.cs 本地Pikafish(子进程UCI) + CloudEngineClient(多节点轮询+故障转移) + EngineCoordinator(本地优先云兜底)
- [x] BoardRecognizer.cs ONNX识别(pose定位+layout整盘，Microsoft.ML.OnnxRuntime，Marshal.Copy处理位图)
- [x] ScreenCapture.cs GDI截图 + BoardRegionSelector拖拽选择区域
- [x] AutoPlayManager.cs SendInput鼠标模拟自动下棋(开关默认关闭，坐标换算x=w*col/8 y=h*row/9)
- [x] MainWindow.xaml WPF Fluent风格UI(暗色主题、卡片布局、开关、棋盘预览、推荐着法、日志)
- [x] 18项单元测试全部通过：FEN转换/走法/中文记谱/合法性/旋转/走法推断等
- [x] 下载官方Pikafish 2026-09-06 Windows二进制，本地引擎实测bestmove a3a4(兵七进一)正确
- [x] dotnet publish -c Release -r win-x64 成功，dist目录含exe+onnxruntime+pikafish.exe+nnue+模型

**下一步**
- 阶段3 Android版(Kotlin + Material 3)
- 阶段4 iOS版(SwiftUI + GitHub Actions云编译)

---
