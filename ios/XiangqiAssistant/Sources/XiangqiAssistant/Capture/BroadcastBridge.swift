import Foundation
import UIKit

/// 主 App 侧的帧桥：把 `BroadcastWriter`（共享底层）转成 UIImage，
/// 并提供"过期帧判定"等主 App 才需要的便利方法。
///
/// `BroadcastWriter` 在 BroadcastExtension 与主 App 两个 target 中编译，
/// 这里的 `BroadcastBridge` 只在主 App 编译（依赖 UIKit）。
enum BroadcastBridge {

    static let appGroupId = BroadcastWriter.groupId

    /// 读取扩展写入的最新一帧（UIImage）
    static func readLatestFrame() -> UIImage? {
        guard let data = BroadcastWriter.readFrame() else { return nil }
        return UIImage(data: data)
    }

    /// 帧文件写入距今的秒数（nil 表示无帧）
    static func frameAge() -> TimeInterval? {
        BroadcastWriter.frameAge()
    }

    /// 共享容器是否可用（不可用时上层降级到本 App 截图/相册导入）
    static func isAvailable() -> Bool {
        BroadcastWriter.isAvailable()
    }
}
