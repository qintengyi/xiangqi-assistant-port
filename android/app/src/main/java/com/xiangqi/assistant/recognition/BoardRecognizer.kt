package com.xiangqi.assistant.recognition

import ai.onnxruntime.OnnxTensor
import ai.onnxruntime.OrtEnvironment
import ai.onnxruntime.OrtSession
import android.graphics.Bitmap
import android.graphics.RectF
import com.xiangqi.assistant.model.*
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sqrt

/** 识别结果 */
data class RecognitionResult(
    val boardState: BoardState,
    val boardRect: RectF,       // 归一化 0-1
    val confidence: Double,
    val isValid: Boolean,
    val wasReversed: Boolean = false
)

/**
 * pose.onnx + layout_recognition.onnx 棋盘识别器。
 * 从上游 TheOnePoseRecognizer.swift / TheOneLayoutRecognizer.swift 移植。
 *
 * pose.onnx    : 1×3×256×256 输入，输出 simcc_x / simcc_y 各 [4][512]
 * layout.onnx  : 1×3×280×315 输入，输出 [1][90][16]
 */
class BoardRecognizer(poseModelBytes: ByteArray, layoutModelBytes: ByteArray) : AutoCloseable {

    private val env: OrtEnvironment = OrtEnvironment.getEnvironment()
    private val poseSession: OrtSession
    private val layoutSession: OrtSession

    private val mean = floatArrayOf(123.675f, 116.28f, 103.53f)
    private val std = floatArrayOf(58.395f, 57.12f, 57.375f)
    private val labels = arrayOf(
        ".", "x", "K", "A", "B", "N", "R", "C", "P",
        "k", "a", "b", "n", "r", "c", "p"
    )

    private var calibratedRect: RectF? = null

    init {
        val opts = OrtSession.SessionOptions()
        opts.setOptimizationLevel(OrtSession.SessionOptions.OptLevel.ALL_OPT)
        opts.setIntraOpNumThreads(2)
        poseSession = env.createSession(poseModelBytes, opts)
        layoutSession = env.createSession(layoutModelBytes, opts)
    }

    /** 识别整张截图 */
    fun recognize(fullImage: Bitmap, fixedRect: RectF? = null): RecognitionResult? {
        val rect = fixedRect ?: calibratedRect ?: run {
            detectBoardRect(fullImage) ?: return null
        }
        val boardBmp = crop(fullImage, rect) ?: return null
        val (state, conf, reversed) = recognizeLayout(boardBmp) ?: return null
        if (state.isValid && fixedRect == null) calibratedRect = rect
        return RecognitionResult(state, rect, conf, state.isValid, reversed)
    }

    fun resetCalibration() { calibratedRect = null }

    // ---------------------------------------------------------------- pose

    /** pose 模型定位棋盘四角，返回归一化 RectF */
    private fun detectBoardRect(image: Bitmap): RectF? {
        val w = 256
        val h = 256
        val resized = Bitmap.createScaledBitmap(image, w, h, true)
        val input = preprocess(resized, w, h)
        val inputTensor = OnnxTensor.createTensor(env, input)
        try {
            val outputs = poseSession.run(mapOf(poseSession.inputNames.first() to inputTensor))
            try {
                val tensors = outputsToMap(outputs)
                val xTensor = tensors["simcc_x"] ?: return null
                val yTensor = tensors["simcc_y"] ?: return null
                val xArr = toFloatArray2D(xTensor)
                val yArr = toFloatArray2D(yTensor)
                if (xArr.size < 4 || yArr.size < 4) return null

                val xs = FloatArray(4)
                val ys = FloatArray(4)
                var confidence = 0.0
                for (i in 0 until 4) {
                    var xBest = 0
                    var xMax = -Float.MAX_VALUE
                    var yBest = 0
                    var yMax = -Float.MAX_VALUE
                    for (j in xArr[i].indices) {
                        if (xArr[i][j] > xMax) { xMax = xArr[i][j]; xBest = j }
                    }
                    for (j in yArr[i].indices) {
                        if (yArr[i][j] > yMax) { yMax = yArr[i][j]; yBest = j }
                    }
                    xs[i] = xBest / 2f
                    ys[i] = yBest / 2f
                    confidence += sqrt(max(0f, xMax * yMax).toDouble())
                }
                if (confidence / 4.0 <= 0.15) return null

                val minX = (xs.min() / 256f) * image.width
                val maxX = (xs.max() / 256f) * image.width
                val minY = (ys.min() / 256f) * image.height
                val maxY = (ys.max() / 256f) * image.height
                val padX = (maxX - minX) * 0.06f
                val padY = (maxY - minY) * 0.06f
                val x = max(0f, minX - padX)
                val y = max(0f, minY - padY)
                val rw = min(image.width.toFloat(), maxX + padX) - x
                val rh = min(image.height.toFloat(), maxY + padY) - y
                if (rw <= 0f || rh <= 0f) return null
                val aspect = rw / max(rh, 0.001f)
                if (aspect <= 0.65f || aspect >= 1.15f) return null
                return RectF(
                    x / image.width, y / image.height,
                    (x + rw) / image.width, (y + rh) / image.height
                )
            } finally {
                outputs.close()
            }
        } catch (e: Exception) {
            return null
        } finally {
            inputTensor.close()
        }
    }

    // -------------------------------------------------------------- layout

    /** layout 模型整盘识别，返回 (棋盘, 置信度, 是否旋转过) */
    private fun recognizeLayout(boardImage: Bitmap): Triple<BoardState, Double, Boolean>? {
        val w = 315
        val h = 280
        val resized = Bitmap.createScaledBitmap(boardImage, w, h, true)
        val input = preprocess(resized, w, h)
        val inputTensor = OnnxTensor.createTensor(env, input)
        try {
            val outputs = layoutSession.run(mapOf(layoutSession.inputNames.first() to inputTensor))
            try {
                val tensors = outputsToMap(outputs)
                val outTensor = tensors.values.firstOrNull() ?: return null
                val out = toFloatArray3D(outTensor) ?: return null
                // out 形如 [1][90][16]
                val batch = out[0]
                if (batch.size < 90) return null

                val state = BoardState()
                var totalConf = 0.0
                for (idx in 0 until 90) {
                    val row = batch[idx]
                    var best = 0
                    var bestScore = -Float.MAX_VALUE
                    for (k in row.indices) {
                        if (row[k] > bestScore) { bestScore = row[k]; best = k }
                    }
                    totalConf += bestScore.toDouble()
                    val col = idx % 9
                    val r = idx / 9
                    pieceForLabel(labels.getOrElse(best) { "." })?.let { state[col, r] = it }
                }
                val (canonical, reversed) = state.canonicalOrientation()
                return Triple(canonical, totalConf / 90.0, reversed)
            } finally {
                outputs.close()
            }
        } catch (e: Exception) {
            return null
        } finally {
            inputTensor.close()
        }
    }

    private fun pieceForLabel(label: String): Piece? = when (label) {
        "K" -> Piece(PieceKind.KING, PieceSide.RED)
        "A" -> Piece(PieceKind.ADVISOR, PieceSide.RED)
        "B" -> Piece(PieceKind.BISHOP, PieceSide.RED)
        "N" -> Piece(PieceKind.KNIGHT, PieceSide.RED)
        "R" -> Piece(PieceKind.ROOK, PieceSide.RED)
        "C" -> Piece(PieceKind.CANNON, PieceSide.RED)
        "P" -> Piece(PieceKind.PAWN, PieceSide.RED)
        "k" -> Piece(PieceKind.KING, PieceSide.BLACK)
        "a" -> Piece(PieceKind.ADVISOR, PieceSide.BLACK)
        "b" -> Piece(PieceKind.BISHOP, PieceSide.BLACK)
        "n" -> Piece(PieceKind.KNIGHT, PieceSide.BLACK)
        "r" -> Piece(PieceKind.ROOK, PieceSide.BLACK)
        "c" -> Piece(PieceKind.CANNON, PieceSide.BLACK)
        "p" -> Piece(PieceKind.PAWN, PieceSide.BLACK)
        else -> null
    }

    // ---------------------------------------------------------- tensor 辅助

    /** 把 OrtSession.Result 转成 name -> OnnxTensor */
    private fun outputsToMap(result: OrtSession.Result): Map<String, OnnxTensor> {
        val map = HashMap<String, OnnxTensor>()
        for (entry in result) {
            val v = entry.value
            if (v is OnnxTensor) map[entry.key] = v
        }
        return map
    }

    @Suppress("UNCHECKED_CAST")
    private fun toFloatArray2D(t: OnnxTensor): Array<FloatArray> {
        val v = t.value
        if (v is Array<*>) {
            val first = v.firstOrNull()
            if (first is FloatArray) return v as Array<FloatArray>
            if (first is Array<*>) return (v as Array<Array<FloatArray>>)[0]
        }
        return emptyArray()
    }

    @Suppress("UNCHECKED_CAST")
    private fun toFloatArray3D(t: OnnxTensor): Array<Array<FloatArray>>? {
        val v = t.value
        if (v is Array<*>) {
            val first = v.firstOrNull()
            if (first is Array<*>) {
                val second = first.firstOrNull()
                if (second is FloatArray) return v as Array<Array<FloatArray>>
                if (second is Array<*>) return (v as Array<Array<Array<FloatArray>>>)[0]
            }
        }
        return null
    }

    // ---------------------------------------------------------- 图像预处理

    /** 预处理：CHW, RGB, (px-mean)/std。返回 [1][3][h][w] */
    private fun preprocess(bmp: Bitmap, w: Int, h: Int): Array<Array<Array<FloatArray>>> {
        val tensor = Array(1) { Array(3) { Array(h) { FloatArray(w) } } }
        val pixels = IntArray(w * h)
        bmp.getPixels(pixels, 0, w, 0, 0, w, h)
        for (i in pixels.indices) {
            val px = pixels[i]
            val y = i / w
            val x = i % w
            val r = ((px shr 16) and 0xFF).toFloat()
            val g = ((px shr 8) and 0xFF).toFloat()
            val b = (px and 0xFF).toFloat()
            tensor[0][0][y][x] = (r - mean[0]) / std[0]
            tensor[0][1][y][x] = (g - mean[1]) / std[1]
            tensor[0][2][y][x] = (b - mean[2]) / std[2]
        }
        return tensor
    }

    private fun crop(src: Bitmap, normalized: RectF): Bitmap? {
        val x = (normalized.left * src.width).toInt().coerceIn(0, src.width - 1)
        val y = (normalized.top * src.height).toInt().coerceIn(0, src.height - 1)
        val w = (normalized.width() * src.width).toInt()
        val h = (normalized.height() * src.height).toInt()
        if (w <= 0 || h <= 0) return null
        val rw = min(w, src.width - x)
        val rh = min(h, src.height - y)
        if (rw <= 0 || rh <= 0) return null
        return Bitmap.createBitmap(src, x, y, rw, rh)
    }

    override fun close() {
        poseSession.close()
        layoutSession.close()
    }
}
