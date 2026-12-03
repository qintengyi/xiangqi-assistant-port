import Foundation

/// Broadcast Upload Extension 与主 App 共用的共享容器读写器。
///
/// 该文件被同时加入 BroadcastExtension 与 XiangqiAssistant 两个 target，
/// 因此不能 import UIKit 等主 App 专属框架，只依赖 Foundation。
///
/// 共享目录由 App Group entitlement 提供，标识见 `groupId`。
/// 未签名 IPA 被第三方证书重签但未携带 App Group 能力时，
/// `containerURL` 返回 nil，所有读写静默失败——主 App 会据此降级。
enum BroadcastWriter {

    static let groupId = "group.com.xiangqi.assistant"
    static let frameFileName = "latest_frame.jpg"
    static let stateFileName = "broadcast_state.txt"

    static var containerURL: URL? {
        FileManager.default.containerURL(forSecurityApplicationGroupIdentifier: groupId)
    }

    static var frameURL: URL? {
        containerURL?.appendingPathComponent(frameFileName)
    }

    static var stateURL: URL? {
        containerURL?.appendingPathComponent(stateFileName)
    }

    // MARK: - 写（由 Extension 调用）

    /// 原子写入一帧 JPEG
    static func writeFrame(_ data: Data) {
        guard let url = frameURL else { return }
        do {
            try data.write(to: url, options: .atomic)
        } catch {
            // 共享容器不可用或磁盘满，忽略
        }
    }

    /// 写入录制状态
    static func writeState(_ state: String) {
        guard let url = stateURL else { return }
        try? state.data(using: .utf8)?.write(to: url, options: .atomic)
    }

    /// 清除帧文件
    static func clearFrame() {
        if let url = frameURL { try? FileManager.default.removeItem(at: url) }
    }

    // MARK: - 读（由主 App 调用）

    static func readFrame() -> Data? {
        guard let url = frameURL,
              FileManager.default.fileExists(atPath: url.path) else { return nil }
        return try? Data(contentsOf: url)
    }

    static func readState() -> String? {
        guard let url = stateURL else { return nil }
        return try? String(contentsOf: url, encoding: .utf8)
    }

    /// 帧文件最近一次写入距今的秒数
    static func frameAge() -> TimeInterval? {
        guard let url = frameURL,
              let attrs = try? FileManager.default.attributesOfItem(atPath: url.path),
              let date = attrs[.modificationDate] as? Date else { return nil }
        return Date().timeIntervalSince(date)
    }

    /// 共享容器是否可用
    static func isAvailable() -> Bool {
        guard let dir = containerURL else { return false }
        let probe = dir.appendingPathComponent(".probe")
        do {
            try Data([0x01]).write(to: probe)
            try? FileManager.default.removeItem(at: probe)
            return true
        } catch {
            return false
        }
    }
}
