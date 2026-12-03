package com.xiangqi.assistant.recognition

import ai.onnxruntime.OnnxTensor
import ai.onnxruntime.OrtEnvironment
import ai.onnxruntime.OrtSession
import android.graphics.Bitmap
import android.graphics.RectF
import com.xiangqi.assistant.model.*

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
 */
class BoardRecognizer(poseModelBytes: ByteArray, layoutModelBytes: ByteArray) : AutoCloseable {
    private val env = OrtEnvironment.getEnvironment()
    private val poseSession: OrtSession
    private val layoutSession: OrtSession

    private val mean = floatArrayOf(123.675f, 116.28f, 103.53f)
    private val std = floatArrayOf(58.395f, 57.12f, 57.375f)
    private val labels = arrayOf(".", "x", "K", "A", "B", "N", "R", "C", "P", "k", "a", "b", "n", "r", "c", "p")

    private var calibratedRect: RectF? = null

    init {
        val opts = OrtSession.SessionOptions().apply { setOptimizationLevel(OrtSession.SessionOptions.OptLevel.ALL_OPT) }
        opts.setIntraOpNumThreads(2)
        poseSession = OrtSession(env, poseModelBytes, opts)
        layoutSession = OrtSession(env, layoutModelBytes, opts)
    }

    /** 识别整张截图 */
    fun recognize(fullImage: Bitmap, fixedRect: RectF? = null): RecognitionResult? {
        val rect = fixedRect ?: calibratedRect ?: run {
            val detected = detectBoardRect(fullImage) ?: return null
            detected
        }
        val boardBmp = crop(fullImage, rect) ?: return null
        val result = recognizeLayout(boardBmp) ?: return null
        val (state, conf, reversed) = result
        if (state.isValid && fixedRect == null) calibratedRect = rect
        return RecognitionResult(state, rect, conf, state.isValid, reversed)
    }

    fun resetCalibration() { calibratedRect = null }

    /** pose 模型定位棋盘四角 */
    private fun detectBoardRect(image: Bitmap): RectF? {
        val w = 256; val h = 256
        val resized = Bitmap.createScaledBitmap(image, w, h, true)
        val input = preprocess(resized, w, h)
        val inputTensor = OnnxTensor.createTensor(env, input)
        val outputs = poseSession.run(mapOf("input" to inputTensor))
        try {
            @Suppress("UNCHECKED_CAST")
            val xOut = (outputs["simcc_x"]?.value as Array<FloatArray>) // [4][512]
            @Suppress("UNCHECKED_CAST")
            val yOut = (outputs["simcc_y"]?.value as Array<FloatArray>)
            val points = Array(4) { i ->
                var xBest = 0; var xMax = Float.MIN_VALUE
                var yBest = 0; var yMax = Float.MIN_VALUE
                for (j in 0 until 512) {
                    if (xOut[i][j] > xMax) { xMax = xOut[i][j]; xBest = j }
                    if (yOut[i][j] > yMax) { yMax = yOut[i][j]; yBest = j }
                }
                floatArrayOf(xBest / 2f, yBest / 2f)
            }
            var totalConf = 0.0
            for (i in 0 until 4) {
                totalConf += kotlin.math.sqrt(kotlin.math.max(0f, points[i][0] * points[i][1]).toDouble())
            }
            if (totalConf / 4.0 <= 0.15) return null
            val xs = points.map { it[0] }
            val ys = points.map { it[1] }
            val minX = (xs.min() / 256f) * image.width
            val maxX = (xs.max() / 256f) * image.width
            val minY = (ys.min() / 256f) * image.height
            val maxY = (ys.max() / 256f) * image.height
            val padX = (maxX - minX) * 0.06f
            val padY = (maxY - minY) * 0.06f
            val x = kotlin.math.max(0f, minX - padX)
            val y = kotlin.math.max(0f, minY - padY)
            val rw = kotlin.math.min(image.width.toFloat(), maxX + padX) - x
            val rh = kotlin.math.min(image.height.toFloat(), maxY + padY) - y
            val aspect = rw / kotlin.math.max(rh, 0.001f)
            if (aspect <= 0.65f || aspect >= 1.15f) return null
            return RectF(x / image.width, y / image.height, (x + rw) / image.width, (y + rh) / image.height)
        } finally {
            inputTensor.close()
            outputs.close()
        }
    }

    /** layout 模型整盘识别 */
    private fun recognizeLayout(boardImage: Bitmap): Triple<BoardState, Double, Boolean>? {
        val w = 315; val h = 280
        val resized = Bitmap.createScaledBitmap(boardImage, w, h, true)
        val input = preprocess(resized, w, h)
        val inputTensor = OnnxTensor.createTensor(env, input)
        val outputs = layoutSession.run(mapOf("input" to inputTensor))
        try {
            @Suppress("UNCHECKED_CAST")
            val output = (outputs["output"]?.value as Array<Array<FloatArray>>) // [1][90][16]
            val state = BoardState()
            var totalConf = 0.0
            for (idx in 0 until 90) {
                var best = 0; var bestScore = Float.MIN_VALUE
                for (k in 0 until 16) {
                    val s = output[0][idx][k]
                    if (s > bestScore) { bestScore = s; best = k }
                }
                totalConf += bestScore
                val col = idx % 9; val row = idx / 9
                pieceForLabel(labels[best])?.let { state[col, row] = it }
            }
            val (canonical, reversed) = state.canonicalOrientation()
            return Triple(canonical, totalConf / 90.0, reversed)
        } finally {
            inputTensor.close()
            outputs.close()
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

    /** 预处理：CHW, RGB, (px-mean)/std。返回 shape [1][3][h][w] */
    private fun preprocess(bmp: Bitmap, w: Int, h: Int): Array<Array<FloatArray>> {
        val tensor = Array(1) { Array(3) { Array(h) { FloatArray(w) } } }
        for (y in 0 until h) {
            for (x in 0 until w) {
                val px = bmp.getPixel(x, y)
                val r = ((px shr 16) and 0xFF).toFloat()
                val g = ((px shr 8) and 0xFF).toFloat()
                val b = (px and 0xFF).toFloat()
                tensor[0][0][y][x] = (r - mean[0]) / std[0]
                tensor[0][1][y][x] = (g - mean[1]) / std[1]
                tensor[0][2][y][x] = (b - mean[2]) / std[2]
            }
        }
        return tensor
    }

    private fun crop(src: Bitmap, normalized: RectF): Bitmap? {
        val x = (normalized.left * src.width).toInt()
        val y = (normalized.top * src.height).toInt()
        val w = (normalized.width() * src.width).toInt()
        val h = (normalized.height() * src.height).toInt()
        if (w <= 0 || h <= 0) return null
        val rw = kotlin.math.min(w, src.width - x)
        val rh = kotlin.math.min(h, src.height - y)
        return Bitmap.createBitmap(src, x, y, rw, rh)
    }

    override fun close() {
        poseSession.close()
        layoutSession.close()
    }
}
