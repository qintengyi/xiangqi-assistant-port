import AVFoundation
import AVKit
import CoreImage
import CoreVideo
import UIKit

/// 画中画（PiP）悬浮窗：把棋局预览画面 + 推荐着法箭头投到系统级 PiP 窗口。
///
/// 为什么用 PiP：iOS 不允许普通 App 在其他 App 上方绘制任意悬浮窗，
/// 但 AVPictureInPictureController 的 PiP 窗口是系统级窗口，可以悬浮在
/// 其他 App（象棋游戏）之上——正好实现"悬浮窗提示行棋"。
///
/// 实现方式：AVSampleBufferDisplayLayer 持续接收 sample buffer
/// （静态截图会周期性重投同一帧以维持 PiP 不超时退出）。
///
/// 限制：
/// - PiP 内容是位图（帧），箭头需要画到帧上再投递
/// - 系统要求持续投递 sample buffer，暂停投递后 PiP 会自动收起（约 10s~数分钟）
/// - PiP 显示的是视频层，不含交互；用户点击 PiP 会跳回本 App
final class PictureInPictureController: NSObject {

    static let shared = PictureInPictureController()

    private var displayLayer: AVSampleBufferDisplayLayer?
    private var pipController: AVPictureInPictureController?
    private var renderTimer: Timer?
    private var lastFrame: UIImage?
    private var lastArrow: (from: CGPoint, to: CGPoint, label: String)?

    /// PiP 是否可用（设备支持 + 后台模式配置正确）
    var isAvailable: Bool {
        AVPictureInPictureController.isPictureInPictureSupported()
    }

    /// 当前 PiP 是否正在显示
    var isActive: Bool {
        pipController?.isPictureInPictureActive ?? false
    }

    private override init() {
        super.init()
    }

    /// 启动 PiP（在主线程调用）。
    /// - Parameters:
    ///   - frame: 要显示的画面（截图或共享帧）
    ///   - arrow: 可选箭头（归一化坐标 + 标签），会被绘制到帧上
    ///   - viewAnchor: 用于 PiP 启动授权的锚点 view（任意可见 view 均可）
    func start(frame: UIImage,
               arrow: (from: CGPoint, to: CGPoint, label: String)? = nil,
               in viewAnchor: UIView,
               completion: ((Bool) -> Void)? = nil) {
        guard isAvailable else {
            completion?(false)
            return
        }
        lastFrame = frame
        lastArrow = arrow

        DispatchQueue.main.async { [weak self] in
            guard let self else { return }
            self.setupIfNeeded(anchor: viewAnchor)
            self.pushFrame()
            self.startRenderTimer()
            self.pipController?.startPictureInPicture()
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.8) {
                completion?(self.isActive)
            }
        }
    }

    /// 更新 PiP 内容（识别到新帧/新箭头时）
    func update(frame: UIImage, arrow: (from: CGPoint, to: CGPoint, label: String)? = nil) {
        lastFrame = frame
        lastArrow = arrow
        if isActive || displayLayer != nil {
            DispatchQueue.main.async { [weak self] in
                self?.pushFrame()
            }
        }
    }

    /// 停止 PiP
    func stop() {
        DispatchQueue.main.async { [weak self] in
            guard let self else { return }
            self.renderTimer?.invalidate()
            self.renderTimer = nil
            self.pipController?.stopPictureInPicture()
        }
    }

    // MARK: - 内部

    private func setupIfNeeded(anchor: UIView) {
        if displayLayer == nil {
            let layer = AVSampleBufferDisplayLayer()
            layer.frame = anchor.bounds
            layer.videoGravity = .resizeAspect
            anchor.layer.addSublayer(layer)
            displayLayer = layer
        }
        if pipController == nil {
            guard let layer = displayLayer else { return }
            // sampleBufferDisplayLayer 初始化器要求 playbackDelegate（iOS 15+ API）
            let source = AVPictureInPictureController.ContentSource(
                sampleBufferDisplayLayer: layer,
                playbackDelegate: self)
            let pip = AVPictureInPictureController(contentSource: source)
            pip.delegate = self
            pipController = pip
        }
    }

    /// 把 lastFrame（+箭头）渲染成 CMSampleBuffer 并投递给 displayLayer
    private func pushFrame() {
        guard let layer = displayLayer, let image = lastFrame else { return }

        // 1) 渲染位图（画箭头）
        let rendered = Self.renderArrow(on: image, arrow: lastArrow)

        // 2) UIImage → CVPixelBuffer → CMSampleBuffer
        guard let buffer = Self.pixelBuffer(from: rendered),
              let sample = Self.sampleBuffer(from: buffer) else { return }

        layer.flush()
        layer.enqueue(sample)
    }

    /// 维持 PiP 存活的周期性重投：静态帧若长时间不投递，PiP 会收起。
    /// 重投同一帧即可刷新计时器（对静态棋盘画面无损）。
    private func startRenderTimer() {
        renderTimer?.invalidate()
        renderTimer = Timer.scheduledTimer(withTimeInterval: 2.0, repeats: true) { [weak self] _ in
            guard let self, self.isActive else { return }
            self.pushFrame()
        }
    }

    // MARK: - 箭头渲染

    /// 在画面上绘制蓝色箭头（from→to 为相对整张图的归一化坐标）
    static func renderArrow(on image: UIImage, arrow: (from: CGPoint, to: CGPoint, label: String)?) -> UIImage {
        guard let arrow else { return image }
        let size = image.size
        guard size.width > 0, size.height > 0 else { return image }

        let fmt = UIGraphicsImageRendererFormat()
        fmt.scale = 1
        let renderer = UIGraphicsImageRenderer(size: size, format: fmt)
        return renderer.image { ctx in
            image.draw(in: CGRect(origin: .zero, size: size))

            let scale = min(size.width, size.height)
            let from = CGPoint(x: arrow.from.x * size.width, y: arrow.from.y * size.height)
            let to = CGPoint(x: arrow.to.x * size.width, y: arrow.to.y * size.height)
            let headSize = max(14, scale * 0.05)
            let lineWidth = max(5, scale * 0.018)

            // 白色描边（halo）
            let halo = UIBezierPath.arrowPath(from: from, to: to, headSize: headSize, startGap: lineWidth * 2)
            UIColor.white.withAlphaComponent(0.85).setStroke()
            halo.lineWidth = lineWidth + 4
            halo.lineCapStyle = .round
            halo.stroke()

            // 蓝色箭头
            let path = UIBezierPath.arrowPath(from: from, to: to, headSize: headSize, startGap: lineWidth * 2)
            UIColor.systemBlue.withAlphaComponent(0.9).setStroke()
            path.lineWidth = lineWidth
            path.lineCapStyle = .round
            path.stroke()

            // 箭头三角填充
            let head = UIBezierPath.arrowHead(from: from, to: to, headSize: headSize)
            UIColor.systemBlue.withAlphaComponent(0.9).setFill()
            head.fill()

            // 起点圆点
            let dotR = max(7, scale * 0.025)
            UIColor.systemYellow.withAlphaComponent(0.95).setFill()
            UIBezierPath(arcCenter: from, radius: dotR, startAngle: 0, endAngle: .pi * 2, clockwise: true).fill()

            // 标签
            if !arrow.label.isEmpty {
                let attrs: [NSAttributedString.Key: Any] = [
                    .font: UIFont.boldSystemFont(ofSize: max(16, scale * 0.055)),
                    .foregroundColor: UIColor.white
                ]
                let text = arrow.label as NSString
                let ts = text.size(withAttributes: attrs)
                let mid = CGPoint(x: (from.x + to.x) / 2, y: (from.y + to.y) / 2 - scale * 0.05)
                let bgRect = CGRect(x: mid.x - ts.width / 2 - 8, y: mid.y - ts.height / 2 - 4,
                                    width: ts.width + 16, height: ts.height + 8)
                UIColor.black.withAlphaComponent(0.7).setFill()
                UIBezierPath(roundedRect: bgRect, cornerRadius: 6).fill()
                text.draw(at: CGPoint(x: mid.x - ts.width / 2, y: mid.y - ts.height / 2), withAttributes: attrs)
            }
        }
    }

    // MARK: - 帧转换

    private static func pixelBuffer(from image: UIImage) -> CVPixelBuffer? {
        guard let cg = image.cgImage else { return nil }
        let w = cg.width, h = cg.height
        var buffer: CVPixelBuffer?
        let attrs: [CFString: Any] = [
            kCVPixelBufferCGImageCompatibilityKey: true,
            kCVPixelBufferCGBitmapContextCompatibilityKey: true
        ]
        CVPixelBufferCreate(kCFAllocatorDefault, w, h, kCVPixelFormatType_32ARGB, attrs as CFDictionary, &buffer)
        guard let pb = buffer else { return nil }
        CVPixelBufferLockBaseAddress(pb, [])
        defer { CVPixelBufferUnlockBaseAddress(pb, []) }
        guard let ctx = CGContext(
            data: CVPixelBufferGetBaseAddress(pb),
            width: w, height: h,
            bitsPerComponent: 8, bytesPerRow: CVPixelBufferGetBytesPerRow(pb),
            space: CGColorSpaceCreateDeviceRGB(),
            bitmapInfo: CGImageAlphaInfo.noneSkipFirst.rawValue
        ) else { return nil }
        ctx.draw(cg, in: CGRect(x: 0, y: 0, width: w, height: h))
        return pb
    }

    private static func sampleBuffer(from pixelBuffer: CVPixelBuffer) -> CMSampleBuffer? {
        var formatDescription: CMVideoFormatDescription?
        CMVideoFormatDescriptionCreateForImageBuffer(
            allocator: kCFAllocatorDefault, imageBuffer: pixelBuffer, formatDescriptionOut: &formatDescription)
        guard let fmtDesc = formatDescription else { return nil }

        var timing = CMSampleTimingInfo(
            duration: CMTime(value: 1, timescale: 30),
            presentationTimeStamp: CMTime(seconds: CACurrentMediaTime(), preferredTimescale: 600),
            decodeTimeStamp: .invalid)
        var sample: CMSampleBuffer?
        CMSampleBufferCreateForImageBuffer(
            allocator: kCFAllocatorDefault,
            imageBuffer: pixelBuffer,
            dataReady: true,
            makeDataReadyCallback: nil,
            refcon: nil,
            formatDescription: fmtDesc,
            sampleTiming: &timing,
            sampleBufferOut: &sample)
        guard let sb = sample else { return nil }
        // 附件必须带，否则 PiP/显示层拒绝渲染（键值 "DisplayImmediately"）
        CMSetAttachment(sb,
                        key: "DisplayImmediately" as CFString,
                        value: kCFBooleanTrue,
                        attachmentMode: kCMAttachmentMode_ShouldPropagate)
        return sb
    }
}

// MARK: - AVPictureInPictureSampleBufferPlaybackDelegate（PiP ContentSource 必需）

extension PictureInPictureController: AVPictureInPictureSampleBufferPlaybackDelegate {

    // 静态图像场景：实现协议全部必需方法，均不需要复杂时间控制

    func pictureInPictureController(_ pictureInPictureController: AVPictureInPictureController,
                                    setPlaying playing: Bool) {
        // 静态帧无播放概念
    }

    func pictureInPictureControllerTimeRangeForPlayback(_ pictureInPictureController: AVPictureInPictureController) -> CMTimeRange {
        // 返回一个有效的零长度时间范围（静态画面）
        return CMTimeRange(start: .zero, duration: .positiveInfinity)
    }

    func pictureInPictureControllerIsPlaybackPaused(_ pictureInPictureController: AVPictureInPictureController) -> Bool {
        // 返回 false 表示"正在播放"，PiP 保持活动状态
        return false
    }

    func pictureInPictureController(_ pictureInPictureController: AVPictureInPictureController,
                                    didTransitionToRenderSize newRenderSize: CMVideoDimensions) {
        // 静态画面无需响应渲染尺寸变化
    }

    func pictureInPictureController(_ pictureInPictureController: AVPictureInPictureController,
                                    skipByInterval skipInterval: CMTime,
                                    completion completionHandler: @escaping () -> Void) {
        // 静态画面无快进/快退
        completionHandler()
    }
}

// MARK: - AVPictureInPictureControllerDelegate

extension PictureInPictureController: AVPictureInPictureControllerDelegate {

    func pictureInPictureController(_ pictureInPictureController: AVPictureInPictureController,
                                    failedToStartPictureInPictureWithError error: Error) {
        print("[PiP] 启动失败: \(error.localizedDescription)")
    }

    func pictureInPictureControllerDidStopPictureInPicture(_ pictureInPictureController: AVPictureInPictureController) {
        renderTimer?.invalidate()
        renderTimer = nil
    }

    func pictureInPictureControllerDidStartPictureInPicture(_ pictureInPictureController: AVPictureInPictureController) {
        startRenderTimer()
    }
}

// MARK: - 箭头贝塞尔路径

extension UIBezierPath {

    static func arrowPath(from: CGPoint, to: CGPoint, headSize: CGFloat, startGap: CGFloat) -> UIBezierPath {
        let p = UIBezierPath()
        let dx = to.x - from.x, dy = to.y - from.y
        let len = sqrt(dx * dx + dy * dy)
        if len < 1 { return p }
        let ux = dx / len, uy = dy / len
        let sx = from.x + ux * startGap, sy = from.y + uy * startGap
        let ex = to.x - ux * headSize, ey = to.y - uy * headSize
        p.move(to: CGPoint(x: sx, y: sy))
        p.addLine(to: CGPoint(x: ex, y: ey))
        return p
    }

    static func arrowHead(from: CGPoint, to: CGPoint, headSize: CGFloat) -> UIBezierPath {
        let p = UIBezierPath()
        let dx = to.x - from.x, dy = to.y - from.y
        let len = sqrt(dx * dx + dy * dy)
        if len < 1 { return p }
        let ux = dx / len, uy = dy / len
        let ex = to.x - ux * headSize, ey = to.y - uy * headSize
        let wing = headSize * 0.55
        p.move(to: to)
        p.addLine(to: CGPoint(x: ex - uy * wing, y: ey + ux * wing))
        p.addLine(to: CGPoint(x: ex + uy * wing, y: ey - ux * wing))
        p.close()
        return p
    }
}
