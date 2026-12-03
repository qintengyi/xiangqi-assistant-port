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

                    // 预览区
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
                            Button("从相册导入棋局") { showPhotoPicker = true }
                                .buttonStyle(.bordered)
                            Toggle("连续监控", isOn: $vm.monitoring)
                                .onChange(of: vm.monitoring) { on in
                                    if on { vm.startMonitorLoop() } else { vm.stopMonitorLoop() }
                                }
                            if !vm.appGroupAvailable {
                                Text("App Group 不可用：录屏无法跨 App 取帧，请用「从相册导入」")
                                    .font(.caption2)
                                    .foregroundColor(.orange)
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
                        }

                        // 提示
                        card("使用提示") {
                            Text("A. 系统录屏（推荐）：点「开始系统录屏」→ 选择「象棋助手录屏」扩展 → 切到象棋游戏 → 回本 App 看推荐")
                                .font(.caption)
                            Text("B. 相册导入：在象棋游戏截图 → 回本 App 点「从相册导入棋局」")
                                .font(.caption)
                            Text("C. iOS 版只接云引擎，无需本地 Pikafish")
                                .font(.caption)
                            Text("D. 云端: 47.106.203.46:8018 (公网)")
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
