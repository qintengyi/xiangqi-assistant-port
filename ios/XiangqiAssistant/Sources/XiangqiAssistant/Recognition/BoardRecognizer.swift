import Foundation
import CoreGraphics
import CoreImage
import OnnxRuntimeBindings

/// pose.onnx + layout_recognition.onnx 棋盘识别器（iOS 版）。
/// 从上游 TheOnePoseRecognizer.swift / TheOneLayoutRecognizer.swift 移植，
/// 改用 onnxruntime-objc（ORT）替代 OnnxRuntimeBindings。
final class BoardRecognizer {

    // MARK: - Recognition Result

    struct Result {
        let boardState: BoardState
        let boardRect: CGRect       // 归一化 0-1
        let confidence: Double
        let isValid: Bool
        let wasReversed: Bool
    }

    // MARK: - State

    private let poseSession: ORTSession
    private let layoutSession: ORTSession
    private let env: ORTEnv
    private var calibratedRect: CGRect?

    private static let labels = [".", "x", "K", "A", "B", "N", "R", "C", "P",
                                  "k", "a", "b", "n", "r", "c", "p"]
    private static let mean: [Float] = [123.675, 116.28, 103.53]
    private static let std: [Float] = [58.395, 57.12, 57.375]

    // MARK: - Init

    init?(poseModelURL: URL, layoutModelURL: URL) {
        do {
            env = try ORTEnv(loggingLevel: ORTLoggingLevel.warning)
            let opts = try ORTSessionOptions()
            try opts.setIntraOpNumThreads(2)
            poseSession = try ORTSession(env: env, modelPath: poseModelURL.path, sessionOptions: opts)
            layoutSession = try ORTSession(env: env, modelPath: layoutModelURL.path, sessionOptions: opts)
        } catch {
            NSLog("[BoardRecognizer] init failed: \(error)")
            return nil
        }
    }

    // MARK: - Recognize

    /// 识别整张截图
    func recognize(image: CGImage, fixedRect: CGRect? = nil) -> Result? {
        let boardRect: CGRect
        if let fixed = fixedRect { boardRect = fixed }
        else if let calibrated = calibratedRect { boardRect = calibrated }
        else {
            guard let detected = detectBoardRect(in: image) else { return nil }
            boardRect = detected
        }

        guard let boardImage = crop(image: image, to: boardRect) else { return nil }
        guard let (state, conf, reversed) = recognizeLayout(boardImage: boardImage) else { return nil }

        if state.isValid && fixedRect == nil {
            calibratedRect = boardRect
        }

        return Result(boardState: state, boardRect: boardRect,
                      confidence: conf, isValid: state.isValid, wasReversed: reversed)
    }

    func resetCalibration() { calibratedRect = nil }

    // MARK: - Pose (Board Detection)

    /// pose 模型定位棋盘四角
    private func detectBoardRect(in image: CGImage) -> CGRect? {
        let width = 256, height = 256
        guard let pixels = renderImage(image, width: width, height: height) else { return nil }
        let values = preprocess(pixels: pixels, width: width, height: height)

        do {
            let data = NSMutableData(bytes: values, length: values.count * MemoryLayout<Float>.size)
            let input = try ORTValue(tensorData: data,
                                     elementType: ORTTensorElementDataType.float,
                                     shape: [1, 3, height, width] as [NSNumber])
            let outputs = try poseSession.run(withInputs: ["input": input],
                                               outputNames: ["simcc_x", "simcc_y"],
                                               runOptions: nil)
            guard let xValue = outputs["simcc_x"], let yValue = outputs["simcc_y"] else { return nil }
            let xData = try xValue.tensorData() as Data
            let yData = try yValue.tensorData() as Data
            let x = xData.withUnsafeBytes { Array($0.bindMemory(to: Float.self)) }
            let y = yData.withUnsafeBytes { Array($0.bindMemory(to: Float.self)) }
            guard x.count >= 4 * 512, y.count >= 4 * 512 else { return nil }

            var points: [CGPoint] = []
            var confidence = 0.0
            for i in 0..<4 {
                let xs = x[(i * 512)..<(i * 512 + 512)]
                let ys = y[(i * 512)..<(i * 512 + 512)]
                guard let xBest = xs.enumerated().max(by: { $0.element < $1.element }),
                      let yBest = ys.enumerated().max(by: { $0.element < $1.element }) else { return nil }
                points.append(CGPoint(x: CGFloat(xBest.offset) / 2, y: CGFloat(yBest.offset) / 2))
                confidence += Double(sqrt(max(0, xBest.element * yBest.element)))
            }
            guard confidence / 4.0 > 0.15 else { return nil }

            let imageWidth = CGFloat(image.width)
            let imageHeight = CGFloat(image.height)
            let minX = points.map(\.x).min()! / 256 * imageWidth
            let maxX = points.map(\.x).max()! / 256 * imageWidth
            let minY = points.map(\.y).min()! / 256 * imageHeight
            let maxY = points.map(\.y).max()! / 256 * imageHeight
            let padX = (maxX - minX) * 0.06
            let padY = (maxY - minY) * 0.06
            let rectX = max(0, minX - padX)
            let rectY = max(0, minY - padY)
            let w = min(imageWidth, maxX + padX) - rectX
            let h = min(imageHeight, maxY + padY) - rectY
            let aspect = w / max(h, 0.001)
            guard aspect > 0.65, aspect < 1.15 else { return nil }
            return CGRect(x: rectX / imageWidth, y: rectY / imageHeight,
                          width: w / imageWidth, height: h / imageHeight)
        } catch {
            NSLog("[BoardRecognizer] pose failed: \(error)")
            return nil
        }
    }

    // MARK: - Layout (Piece Recognition)

    private func recognizeLayout(boardImage: CGImage) -> (BoardState, Double, Bool)? {
        let width = 315, height = 280
        guard let pixels = renderImage(boardImage, width: width, height: height) else { return nil }
        let values = preprocess(pixels: pixels, width: width, height: height)

        do {
            let data = NSMutableData(bytes: values, length: values.count * MemoryLayout<Float>.size)
            let input = try ORTValue(tensorData: data,
                                     elementType: ORTTensorElementDataType.float,
                                     shape: [1, 3, height, width] as [NSNumber])
            let outputs = try layoutSession.run(withInputs: ["input": input],
                                                outputNames: ["output"],
                                                runOptions: nil)
            guard let output = outputs["output"] else { return nil }
            let tensor = try output.tensorData() as Data
            let values = tensor.withUnsafeBytes { Array($0.bindMemory(to: Float.self)) }
            guard values.count >= 90 * 16 else { return nil }

            var state = BoardState()
            var totalConf = 0.0
            for index in 0..<90 {
                let start = index * 16
                var best = 0
                var bestScore: Float = -.greatestFiniteMagnitude
                for k in 0..<16 {
                    let s = values[start + k]
                    if s > bestScore { bestScore = s; best = k }
                }
                totalConf += Double(bestScore)
                apply(label: Self.labels[best], to: &state, col: index % 9, row: index / 9)
            }
            let canonical = state.canonicalOrientation()
            return (canonical.state, totalConf / 90.0, canonical.wasReversed)
        } catch {
            NSLog("[BoardRecognizer] layout failed: \(error)")
            return nil
        }
    }

    private func apply(label: String, to state: inout BoardState, col: Int, row: Int) {
        state[col, row] = piece(for: label)
    }

    private func piece(for label: String) -> Piece? {
        switch label {
        case "K": return Piece(kind: .king, side: .red)
        case "A": return Piece(kind: .advisor, side: .red)
        case "B": return Piece(kind: .bishop, side: .red)
        case "N": return Piece(kind: .knight, side: .red)
        case "R": return Piece(kind: .rook, side: .red)
        case "C": return Piece(kind: .cannon, side: .red)
        case "P": return Piece(kind: .pawn, side: .red)
        case "k": return Piece(kind: .king, side: .black)
        case "a": return Piece(kind: .advisor, side: .black)
        case "b": return Piece(kind: .bishop, side: .black)
        case "n": return Piece(kind: .knight, side: .black)
        case "r": return Piece(kind: .rook, side: .black)
        case "c": return Piece(kind: .cannon, side: .black)
        case "p": return Piece(kind: .pawn, side: .black)
        default: return nil
        }
    }

    // MARK: - Image Helpers

    /// 渲染 CGImage 到指定尺寸，返回 RGBA 像素数组
    private func renderImage(_ image: CGImage, width: Int, height: Int) -> [UInt8]? {
        let colorSpace = CGColorSpaceCreateDeviceRGB()
        var pixels = [UInt8](repeating: 0, count: width * height * 4)
        guard let context = CGContext(data: &pixels, width: width, height: height,
                                      bitsPerComponent: 8, bytesPerRow: width * 4,
                                      space: colorSpace,
                                      bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)
        else { return nil }
        context.interpolationQuality = .high
        context.draw(image, in: CGRect(x: 0, y: 0, width: width, height: height))
        return pixels
    }

    /// 预处理：CHW, RGB, (px - mean) / std
    private func preprocess(pixels: [UInt8], width: Int, height: Int) -> [Float] {
        var values = [Float](repeating: 0, count: 3 * width * height)
        for y in 0..<height {
            for x in 0..<width {
                let p = (y * width + x) * 4
                let dst = y * width + x
                values[dst] = (Float(pixels[p]) - Self.mean[0]) / Self.std[0]
                values[width * height + dst] = (Float(pixels[p + 1]) - Self.mean[1]) / Self.std[1]
                values[2 * width * height + dst] = (Float(pixels[p + 2]) - Self.mean[2]) / Self.std[2]
            }
        }
        return values
    }

    private func crop(image: CGImage, to normalized: CGRect) -> CGImage? {
        let w = CGFloat(image.width)
        let h = CGFloat(image.height)
        let pixel = CGRect(
            x: normalized.minX * w,
            y: normalized.minY * h,
            width: normalized.width * w,
            height: normalized.height * h
        )
        return image.cropping(to: pixel)
    }
}
