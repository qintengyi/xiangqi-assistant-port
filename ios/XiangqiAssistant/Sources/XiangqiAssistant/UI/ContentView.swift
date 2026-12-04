import SwiftUI

/// 象棋助手主界面（iOS 原生 SwiftUI）
struct ContentView: View {
    @StateObject private var vm = ViewModel()
    @State private var showSettings = false
    @State private var showPhotoPicker = false

    var body: some View {
        NavigationView {
            HStack(spacing: 12) {
                // 左侧：预览
                VStack(alignment: .leading, spacing: 8) {
                    HStack {
                        Text("象棋助手").font(.title2.bold())
                        Text("iOS 版").font(.caption).foregroundColor(.secondary)
                        Spacer()
                        if vm.broadcastLive {
                            Label("录屏中", systemImage: "record.circle.fill")
                                .font(.caption)
                                .foregroundColor(.red)
                        }
                    }
                    .padding(.horizontal)

                    // 预览区（叠加推荐着法箭头）
                    ZStack {
                        Rectangle().fill(Color.black.opacity(0.8))
                        if let img = vm.previewImage {
                            Image(uiImage: img).resizable().scaledToFit()
                        } else {
                            VStack(spacing: 8) {
                                Image(systemName: "rectangle.dashed")
                                    .font(.largeTitle)
                                Text("开始系统录屏或从相册导入")
                                    .foregroundColor(.secondary)
                                    .font(.caption)
                            }
                        }
                        // 推荐着法箭头覆盖层
                        if let arrow = vm.arrow, vm.previewImage != nil {
                            MoveArrowOverlay(arrow: arrow)
                        }
                    }
                    .cornerRadius(12)

                    HStack {
                        Text(vm.status).foregroundColor(.secondary)
                        Spacer()
                        if vm.confidence > 0 {
                            Text(String(format: "置信度 %.2f", vm.confidence))
                                .foregroundColor(.secondary)
                        }
                    }
                    .font(.caption)
                    .padding(.horizontal)
                }

                // 右侧：控制面板
                ScrollView {
                    VStack(spacing: 12) {
                    // 屏幕识别
                    card("屏幕识别") {
                        if vm.broadcastLive {
                            Button("停止系统录屏", role: .destructive) { vm.stopBroadcast() }
                                .buttonStyle(.bordered)
                        } else {
                            Button("开始系统录屏") { vm.requestBroadcast() }
                                .buttonStyle(.borderedProminent)
                        }
                        Button("识别一次") { vm.captureOnce() }
                            .buttonStyle(.bordered)
                        Button("从剪贴板识别") { vm.importFromPasteboard() }
                            .buttonStyle(.borderedProminent)
                            .tint(.orange)
                        Button("从相册导入棋局") { showPhotoPicker = true }
                            .buttonStyle(.bordered)
                        Toggle("连续监控", isOn: $vm.monitoring)
                            .onChange(of: vm.monitoring) { on in
                                if on { vm.startMonitorLoop() } else { vm.stopMonitorLoop() }
                            }
                        if !vm.appGroupAvailable {
                            VStack(alignment: .leading, spacing: 3) {
                                Text("当前签名不支持 App Group：系统录屏无法跨 App 取帧")
                                    .font(.caption2)
                                    .foregroundColor(.orange)
                                Text("推荐流程：切到象棋 App → 按电源键+音量上截图 → 切回本 App → 点「从剪贴板识别」")
                                    .font(.caption2)
                                    .foregroundColor(.secondary)
                            }
                        }
                    }

                        // 引擎分析
                        card("引擎分析") {
                            Button("分析当前局面") { vm.analyze() }
                                .buttonStyle(.borderedProminent)
                            infoRow("UCI", vm.bestMoveUci)
                            infoRow("中文", vm.bestMoveCn)
                            infoRow("评分", vm.score)
                            infoRow("深度", vm.depth)
                            infoRow("变化", vm.pv)
                            if vm.arrow != nil {
                                Button("清除箭头") { vm.arrow = nil }
                                    .buttonStyle(.bordered)
                            }
                        }

                        // 提示
                        card("使用提示") {
                            Text("A. 剪贴板识别（推荐，任何签名都可用）：切到象棋 App → 电源键+音量上截图 → 切回 → 点「从剪贴板识别」")
                                .font(.caption)
                            Text("B. 系统录屏：点「开始系统录屏」→ 选「象棋助手录屏」→ 录屏中回本 App 自动识别（需签名支持 App Group）")
                                .font(.caption)
                            Text("C. 相册导入：在象棋游戏截图 → 回本 App 点「从相册导入棋局」")
                                .font(.caption)
                            Text("D. 分析完成后，预览图上会绘制推荐着法箭头（蓝色 from→to）")
                                .font(.caption)
                            Text("E. iOS 平台限制：普通 App 无法在其他 App 上方绘制系统级悬浮窗箭头，只能在预览图内显示")
                                .font(.caption)
                                .foregroundColor(.orange)
                            Text("F. 云端: 47.106.203.46:8018 (公网)")
                                .font(.caption).foregroundColor(.secondary)
                        }

                        // 日志
                        card("运行日志") {
                            ScrollView {
                                Text(vm.log).font(.system(size: 10)).foregroundColor(.secondary)
                            }
                            .frame(maxHeight: 120)
                        }
                    }
                    .padding(.trailing)
                }
                .frame(width: 300)
            }
            .padding()
            .navigationTitle("")
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button { showSettings = true } label: { Image(systemName: "gear") }
                }
            }
        }
        .sheet(isPresented: $showSettings) {
            SettingsView(vm: vm)
        }
        .sheet(isPresented: $showPhotoPicker) {
            PhotoPickerSheet { image in vm.importImage(image) }
        }
    }

    private func card<Content: View>(_ title: String, @ViewBuilder content: () -> Content) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(title).font(.headline)
            content()
        }
        .padding()
        .background(Color.secondary.opacity(0.15))
        .cornerRadius(12)
    }

    private func infoRow(_ label: String, _ value: String) -> some View {
        HStack {
            Text(label).foregroundColor(.secondary).frame(width: 50, alignment: .leading)
            Text(value)
        }
        .font(.callout)
    }
}

/// 推荐着法箭头覆盖层：绘制在预览图上方。
/// arrow 坐标是相对整张截图的归一化值，此处按 aspectFit 的实际显示区域换算。
struct MoveArrowOverlay: View {
    let arrow: ArrowInfo

    var body: some View {
        GeometryReader { geo in
            let layout = fittedRect(container: geo.size, imageSize: arrow.imageSize)
            if let rect = layout {
                let scale = min(rect.width, rect.height)
                let from = CGPoint(
                    x: rect.minX + arrow.fromNorm.x * rect.width,
                    y: rect.minY + arrow.fromNorm.y * rect.height
                )
                let to = CGPoint(
                    x: rect.minX + arrow.toNorm.x * rect.width,
                    y: rect.minY + arrow.toNorm.y * rect.height
                )
                ZStack {
                    ArrowShape(from: from, to: to, headSize: max(10, scale * 0.05))
                        .fill(Color.blue.opacity(0.75))
                    ArrowShape(from: from, to: to, headSize: max(10, scale * 0.05))
                        .stroke(Color.white.opacity(0.9), lineWidth: 2)
                    // 起点圆点
                    Circle()
                        .fill(Color.yellow.opacity(0.9))
                        .frame(width: max(10, scale * 0.05), height: max(10, scale * 0.05))
                        .position(from)
                    // 中点标签
                    Text(arrow.label)
                        .font(.system(size: 13, weight: .bold))
                        .foregroundColor(.white)
                        .padding(.horizontal, 6).padding(.vertical, 2)
                        .background(Color.black.opacity(0.7))
                        .cornerRadius(5)
                        .position(
                            x: (from.x + to.x) / 2,
                            y: (from.y + to.y) / 2 - 14
                        )
                }
                .allowsHitTesting(false)
            }
        }
    }

    /// 计算 scaledToFit 后图片在容器中的实际显示矩形（letterbox 居中）
    private func fittedRect(container: CGSize, imageSize: CGSize) -> CGRect? {
        guard imageSize.width > 0, imageSize.height > 0,
              container.width > 0, container.height > 0 else { return nil }
        let scale = min(container.width / imageSize.width, container.height / imageSize.height)
        let w = imageSize.width * scale
        let h = imageSize.height * scale
        return CGRect(
            x: (container.width - w) / 2,
            y: (container.height - h) / 2,
            width: w,
            height: h
        )
    }
}

/// 箭头形状（含三角头）
struct ArrowShape: Shape {
    let from: CGPoint
    let to: CGPoint
    let headSize: CGFloat

    func path(in rect: CGRect) -> Path {
        var p = Path()
        let dx = to.x - from.x
        let dy = to.y - from.y
        let len = sqrt(dx * dx + dy * dy)
        if len < 1 { return p }
        let ux = dx / len
        let uy = dy / len
        let startGap: CGFloat = min(14, len * 0.15)
        let sx = from.x + ux * startGap
        let sy = from.y + uy * startGap
        let ex = to.x - ux * headSize
        let ey = to.y - uy * headSize
        // 线身
        p.move(to: CGPoint(x: sx, y: sy))
        p.addLine(to: CGPoint(x: ex, y: ey))
        // 三角头
        let wing = headSize * 0.6
        p.move(to: to)
        p.addLine(to: CGPoint(x: ex - uy * wing, y: ey + ux * wing))
        p.addLine(to: CGPoint(x: ex + uy * wing, y: ey - ux * wing))
        p.closeSubpath()
        return p
    }
}
