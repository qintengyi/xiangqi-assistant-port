import Foundation
import CoreGraphics
import CoreML
import Vision

/// 智囊同款 YOLO 两阶段识别器（Ultralytics CoreML 640×640，模型内建 NMS）。
/// - 阶段1 BoardDetector：定位棋盘（优先 'bd' 类；否则取棋子框并集 + 6% padding）
/// - 阶段2 PieceDetector：棋子框 + 类别 → 9×10 交叉点网格 → BoardState
///
/// 类名约定（b*/r* = 黑/红）：
/// c=车 h=马 e=象 g=士 k=将 p=炮 s=兵；'dk'/'dt' 忽略，'bd' 为棋盘类。
///
/// 与原 App 一致通过 Vision 框架调用（VNCoreMLModel + NMS pipeline 输出
/// confidence/coordinates），检测结果为 VNRecognizedObjectObservation。
/// 预处理按 Ultralytics letterbox（等比缩放居中、114 灰填充），
/// 避免非方形截图被拉伸变形。
final class YoloRecognizer {

    // MARK: - 中间检测结果（原图像素坐标，top-down）

    private struct Det {
        let label: String
        let conf: Float
        let rect: CGRect
    }

    private let boardRequest: VNCoreMLRequest
    private let pieceRequest: VNCoreMLRequest

    // MARK: - Init

    init?(boardModelURL: URL, pieceModelURL: URL) {
        do {
            let boardModel = try MLModel(contentsOf: boardModelURL)
            let pieceModel = try MLModel(contentsOf: pieceModelURL)
            boardRequest = VNCoreMLRequest(model: try VNCoreMLModel(for: boardModel))
            pieceRequest = VNCoreMLRequest(model: try VNCoreMLModel(for: pieceModel))
        } catch {
            NSLog("[YoloRecognizer] init failed: \(error)")
            return nil
        }
    }

    // MARK: - Recognize

    func recognize(image: CGImage) -> BoardRecognizer.Result? {
        // 阶段1：棋盘定位
        guard let boardDets = detect(request: boardRequest, on: image) else { return nil }
        guard let boardRect = boardRect(from: boardDets, in: image) else { return nil }

        // 阶段2：裁剪棋盘 → 棋子识别
        guard let crop = image.cropping(to: boardRect) else { return nil }
        guard let pieceDets = detect(request: pieceRequest, on: crop) else { return nil }

        var state = BoardState()
        var confSum = 0.0
        var n = 0
        for d in pieceDets {
            guard let piece = piece(forLabel: d.label) else { continue }
            let col = Int((d.rect.midX / CGFloat(crop.width) * 8).rounded())
            let row = Int((d.rect.midY / CGFloat(crop.height) * 9).rounded())
            guard (0...8).contains(col), (0...9).contains(row) else { continue }
            state[col, row] = piece
            confSum += Double(d.conf)
            n += 1
        }

        let canonical = state.canonicalOrientation()
        let normalized = CGRect(
            x: CGFloat(boardRect.minX) / CGFloat(image.width),
            y: CGFloat(boardRect.minY) / CGFloat(image.height),
            width: CGFloat(boardRect.width) / CGFloat(image.width),
            height: CGFloat(boardRect.height) / CGFloat(image.height))
        return BoardRecognizer.Result(
            boardState: canonical.state,
            boardRect: normalized,
            confidence: n > 0 ? confSum / Double(n) : 0,
            isValid: canonical.state.isValid,
            wasReversed: canonical.wasReversed)
    }

    // MARK: - 棋盘框

    private func boardRect(from dets: [Det], in image: CGImage) -> CGRect? {
        let w = CGFloat(image.width), h = CGFloat(image.height)

        // 优先使用 'bd'（棋盘）检测框
        if let bd = dets.first(where: { $0.label == "bd" }) {
            let r = bd.rect.insetBy(dx: -bd.rect.width * 0.03, dy: -bd.rect.height * 0.03)
            let clamped = r.intersection(CGRect(x: 0, y: 0, width: w, height: h))
            if clamped.width > w * 0.05, clamped.height > h * 0.05 { return clamped }
        }

        // 否则取棋子框并集 + 6% padding（与 ONNX 路径同规则）
        let pieceDets = dets.filter { piece(forLabel: $0.label) != nil }
        guard !pieceDets.isEmpty else { return nil }
        let minX = pieceDets.map { $0.rect.minX }.min()!
        let maxX = pieceDets.map { $0.rect.maxX }.max()!
        let minY = pieceDets.map { $0.rect.minY }.min()!
        let maxY = pieceDets.map { $0.rect.maxY }.max()!
        let padX = (maxX - minX) * 0.06, padY = (maxY - minY) * 0.06
        let x = max(0, minX - padX), y = max(0, minY - padY)
        let rw = min(w, maxX + padX) - x, rh = min(h, maxY + padY) - y
        let aspect = rw / max(rh, 0.001)
        guard aspect > 0.55, aspect < 1.45 else { return nil }
        return CGRect(x: x, y: y, width: rw, height: rh)
    }

    // MARK: - 类名 → 棋子

    private func piece(forLabel label: String) -> Piece? {
        guard label.count >= 2 else { return nil }
        let sideChar = label.first!
        let kindChar = String(label.dropFirst())
        let side: Side?
        switch sideChar {
        case "r": side = .red
        case "b": side = .black
        default: side = nil
        }
        guard let side = side else { return nil }
        switch kindChar {
        case "c": return Piece(kind: .rook, side: side)
        case "h": return Piece(kind: .knight, side: side)
        case "e": return Piece(kind: .bishop, side: side)
        case "g": return Piece(kind: .advisor, side: side)
        case "k": return Piece(kind: .king, side: side)
        case "p": return Piece(kind: .cannon, side: side)
        case "s": return Piece(kind: .pawn, side: side)
        default: return nil
        }
    }

    // MARK: - 检测（letterbox 预处理 + Vision 同步执行）

    private func detect(request: VNCoreMLRequest, on image: CGImage) -> [Det]? {
        let side = 640
        guard let square = letterbox(image, size: side) else { return nil }

        var squareDets: [Det] = []
        let done = DispatchSemaphore(value: 0)
        request.completionHandler = { req, _ in
            if let observations = req.results as? [VNRecognizedObjectObservation] {
                for obs in observations {
                    guard let top = obs.labels.first else { continue }
                    // Vision 坐标原点在左下：翻转为 top-down
                    let bb = obs.boundingBox
                    let topDown = CGRect(x: bb.origin.x, y: 1 - bb.maxY,
                                         width: bb.width, height: bb.height)
                    squareDets.append(Det(label: top.identifier,
                                          conf: Float(top.confidence),
                                          rect: topDown))
                }
            }
            done.signal()
        }
        let handler = VNImageRequestHandler(cgImage: square, options: [:])
        do { try handler.perform([request]) } catch { return nil }
        _ = done.wait(timeout: .now() + 10)
        guard !squareDets.isEmpty else { return nil }

        // 方形画布坐标 → 原图像素坐标（撤销 letterbox）
        let sideF = CGFloat(side)
        let scale = sideF / CGFloat(max(image.width, image.height))
        let padX = (sideF - CGFloat(image.width) * scale) / 2
        let padY = (sideF - CGFloat(image.height) * scale) / 2
        return squareDets.map { d in
            let px = d.rect.origin.x * sideF, py = d.rect.origin.y * sideF
            let ox = (px - padX) / scale, oy = (py - padY) / scale
            let ow = d.rect.width * sideF / scale, oh = d.rect.height * sideF / scale
            return Det(label: d.label, conf: d.conf,
                      rect: CGRect(x: ox, y: oy, width: ow, height: oh))
        }
    }

    // MARK: - Letterbox

    /// Ultralytics letterbox：等比缩放居中到 size×size，114 灰填充。
    private func letterbox(_ image: CGImage, size: Int) -> CGImage? {
        let side = CGFloat(size)
        let scale = side / CGFloat(max(image.width, image.height))
        let w = CGFloat(image.width) * scale
        let h = CGFloat(image.height) * scale
        let space = CGColorSpaceCreateDeviceRGB()
        guard let ctx = CGContext(data: nil, width: size, height: size,
                                  bitsPerComponent: 8, bytesPerRow: size * 4,
                                  space: space,
                                  bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)
        else { return nil }
        ctx.setFillColor(CGColor(red: 114.0 / 255.0, green: 114.0 / 255.0, blue: 114.0 / 255.0, alpha: 1))
        ctx.fill(CGRect(x: 0, y: 0, width: side, height: side))
        // CGContext 原点在左下：翻转变换保证输出方向与原图一致
        ctx.translateBy(x: 0, y: side)
        ctx.scaleBy(x: 1, y: -1)
        ctx.interpolationQuality = .high
        ctx.draw(image, in: CGRect(x: (side - w) / 2, y: (side - h) / 2, width: w, height: h))
        return ctx.makeImage()
    }
}
