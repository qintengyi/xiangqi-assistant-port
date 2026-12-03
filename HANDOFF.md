# 象棋助手三端移植项目 — 交接文档 (HANDOFF)

> 最后更新：2026-12-04
> 当前负责：豆包 Agent（主对话）
> 项目根目录：`C:\Users\Administrator\Desktop\象棋移植`

## 一、项目目标（用户原始需求）

将 https://github.com/sunqinji666-dotcom/xiangqi-assistant （macOS 象棋助手：屏幕识别棋盘 + Pikafish 分析）移植到三个平台：

| 平台 | 识别方式 | 引擎 | 自动下棋 | 交付物 |
|---|---|---|---|---|
| iOS | 系统屏幕录制 (ReplayKit Broadcast) | 云计算节点 | 不要求（仅建议） | **未签名 ipa**（GitHub Actions 云编译） |
| Android | 系统屏幕录制 (MediaProjection) | 云计算节点 | **要**（无障碍权限为主） | APK |
| Windows | 屏幕区域截图 (GDI BitBlt) | **本地 Pikafish + 云端** | **要**（SendInput 鼠标模拟） | 可执行程序 |

要求：界面遵循各平台原生设计语言；交付前先测试；每完成一小部分在工作区记录。

## 二、目录结构

```
象棋移植/
├── xiangqi-assistant-upstream/     # 原项目完整源码（只读参考，勿改）
├── shared-assets/                  # 三端共用资产
│   ├── models/pose.onnx             # 棋盘四角定位模型 (10MB, 输入256×256 SIMCC 4关键点)
│   ├── models/layout_recognition.onnx  # 整盘识别模型 (30MB, 输入280×315 输出90×16类)
│   ├── openingbook/opening_book_v1.json # 离线开局库 (69局面, JSON)
│   ├── engine/pikafish.nnue         # NNUE权重 (52MB, 与皮卡鱼二进制配对使用)
│   └── THIRD_PARTY_NOTICES.md       # 第三方许可声明
├── windows/                         # Windows 版 (WPF .NET 8)
├── android/                         # Android 版 (Kotlin)
├── ios/                             # iOS 版 (SwiftUI + Broadcast Upload Extension)
├── cloud-engine/                    # 自建云引擎节点部署包（可选，给用户部署到ECS）
├── shared/                          # 三端共用的跨平台核心逻辑规范文档
├── docs/                            # 用户使用文档
├── HANDOFF.md                       # 本文档
├── PROGRESS.md                      # 进度日志（每完成一小部分更新）
└── README.md                        # 最终交付说明
```

## 三、核心技术事实（已调研验证，接手者必读）

### 3.1 识别管线（来自原项目 Swift 源码，三端照搬）
1. **pose.onnx**：把整帧缩放到 256×256，RGB 归一化 mean=[123.675,116.28,103.53] std=[58.395,57.12,57.375]（CHW、float32、RGB顺序）。输出 simcc_x / simcc_y 各 4×512。每关键点取 argmax 得 (offset/2) 坐标，4 点取包围盒，各方向加 6% padding，比例须 0.65~1.15，置信度 sqrt(xMax*yMax) 均值 > 0.15。
2. **layout_recognition.onnx**：裁剪棋盘区域缩放到 280×315（同样预处理）。输出 90×16。16 类标签 `[".","x","K","A","B","N","R","C","P","k","a","b","n","r","c","p"]`，大写红方小写黑方。90 格按行主序（index/9=行0-9黑上红下, index%9=列0-8左到右）。
3. **方向矫正**：若识别结果不合法，整体旋转180°再验一次（canonicalOrientation）。
4. **合法性校验**（BoardState.isValid）：双方各1将、将帅在九宫、各兵种不超上限。
5. **落子稳定性**：帧间差异≤2格或可推断单步走法 → pending；连续一致 → stable。

### 3.2 坐标与记谱（照搬，勿自创）
- 棋盘 10行×9列，row 0=黑方底线(屏显上), row 9=红方底线(屏显下)。
- **UCI 坐标**：列 a-i 从左到右；rank 数字=9-row（红方底线 rank0，黑方底线 rank9）。如 `h2e2` = 红炮平中路。
- **FEN**（chessdb/Pikafish 通用）：行0(黑底)在前的 10 段斜杠棋盘，KABNRCP 大写红小写黑，走子方红=`w`黑=`b`，如 `rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C5C1/9/RNBAKABNR w`。
- **自动落子坐标换算**：交点像素 x = boardRect.x + boardRect.w*col/8，y = boardRect.y + boardRect.h*row/9。点两下（from交点、to交点），间隔约0.25s。
- 中文纵线记谱（炮二平五等）完整规则见原 `Engine/ChineseNotation.swift`，已移植到各端。

### 3.3 云计算节点（已实测可用）
- **chessdb.cn 公开云库**（默认节点）：`http://www.chessdb.cn/chessdb.php?action=queryall&board=<FEN>`（注意是 chessdb.php 不是 cdb.php；FEN 用上述 N/B 字母约定，只到走子方为止，无需步数计数；HTTP 即可）。返回 `move:b0c2,score:1,rank:2,note:! (43-01),winrate:1.87,drawrate:96.40,lossrate:1.73|...` 竖线分隔多着法。开局/残局覆盖好，中盘冷门局面返回 `unknown`。`querybest` 只回最佳着法。
- **自建 Pikafish 节点**（可选配置项）：用户可把 `cloud-engine/` 部署包跑在自己服务器，HTTP 包装 UCI，任何局面全强度。App 设置里可填自建节点 URL，优先自建、失败回落 chessdb。
- 注意：三端默认都走 chessdb.cn + 可配置自建节点（用户未答复确认问题时的合理默认，见 PROGRESS.md 2026-12-04 条目）。

### 3.4 皮卡鱼 UCI 协议（本地引擎用，Windows 版）
```
uci → uciok
setoption name EvalFile value <nnue路径>
setoption name Threads value 2
setoption name Hash value 256
isready → readyok
position fen <FEN>   (或 position startpos moves ...)
go movetime 1000     → info ... bestmove h2e2
```
bestmove `(none)`=终局。NNUE 权重必须与引擎二进制版本配对，Windows 版用官方 release 自带的 nnue。

### 3.5 开局库格式
JSON：`entries[]`，每条 `{key: "<FEN到走子方>", tags, provenanceIDs, moves:[{uci,weight,line}]}`。加载失败→空库不阻塞。

## 四、当前进度状态

见 `PROGRESS.md`（按时间倒序）。任务清单状态由豆包会话内 TaskList 维护。

## 五、接手后下一步

按 PROGRESS.md 最顶部的「下一步」条目执行。每完成一小部分：
1. 更新 `PROGRESS.md` 顶部新增条目；
2. 保持各端源码可独立构建（构建方式见各端目录内 README）；
3. 构建产物放 `dist/`。

## 六、风险与注意事项

- 原项目 MIT，但 **Pikafish 是 GPLv3**（二进制再分发需随附许可声明），**TheOne1006 模型**再分发条款需下游自行确认（已保留 THIRD_PARTY_NOTICES.md）。
- iOS 无苹果硬件可实测，只能云编译+构建验证+逻辑单元测试；交付时附真机自测指南。
- chessdb.cn 是 HTTP 明文且无鉴权，属公开服务，注意频率限制（建议 ≥300ms 间隔）。
- GitHub Actions 编译 iOS 需要仓库有 workflow 权限（当前用 qintengyi 账号，已验证有 repo+workflow scope）。
