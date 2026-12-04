package com.xiangqi.assistant.pipeline

import android.content.Context
import android.graphics.Bitmap
import android.graphics.PointF
import android.graphics.Rect
import android.os.SystemClock
import android.util.Log
import com.xiangqi.assistant.accessibility.AutoPlayAccessibilityService
import com.xiangqi.assistant.capture.ScreenCaptureService
import com.xiangqi.assistant.engine.ChineseNotation
import com.xiangqi.assistant.engine.EngineMove
import com.xiangqi.assistant.engine.CloudEngineClient
import com.xiangqi.assistant.model.BoardState
import com.xiangqi.assistant.model.PieceSide
import com.xiangqi.assistant.model.UciMove
import com.xiangqi.assistant.overlay.ArrowOverlay
import com.xiangqi.assistant.recognition.BoardRecognizer
import com.xiangqi.assistant.recognition.RecognitionResult
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import java.util.LinkedList

/**
 * 后台识别管线：抓帧 → 识别 → 云引擎 → 箭头悬浮窗 → 自动落子。
 *
 * 为什么放在单例对象里而不是 Activity：
 * 旧实现把循环挂在 Activity 的协程域，用户切到象棋游戏时 Activity 销毁、
 * 协程域取消，识别和自动下棋全部停止。
 * 现在管线拥有独立的 CoroutineScope，生命周期与 MediaProjection 前台服务对齐，
 * Activity 只是它的一个"遥控器 + 仪表盘"。
 */
object AssistantPipeline {

    private const val TAG = "AssistantPipeline"

    /** 循环间隔（识别 + 引理耗时的自然间隔之外的基础间隔） */
    private const val LOOP_INTERVAL_MS = 1200L

    /** 自动落子后的冷却：等待棋子动画/落子生效，期间不再点击 */
    private const val AUTO_PLAY_COOLDOWN_MS = 3000L

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
    private var job: Job? = null

    private val cloudEngine = CloudEngineClient()

    @Volatile
    private var recognizer: BoardRecognizer? = null

    // ---- 自动落子状态 ----
    /** 上一次识别到的布局，用于推断"该谁走" */
    private var prevLayout: BoardState? = null

    /** 前后布局差异推断出的"轮到我方"标记 */
    @Volatile
    private var myTurn: Boolean = true

    /** 上次自动点击时间（冷却用） */
    private var lastClickAt: Long = 0

    /** 局面 FEN → 引擎结果缓存（局面不变时不重复请求云端） */
    private val engineCache = HashMap<String, EngineMove>()

    // ---------------------------------------------------------------- 初始化

    /** 加载 ONNX 模型（幂等），供 Activity 与管线共用同一个识别器 */
    fun ensureRecognizer(context: Context) {
        if (recognizer != null) return
        try {
            val pose = context.assets.open("pose.onnx").use { it.readBytes() }
            val layout = context.assets.open("layout_recognition.onnx").use { it.readBytes() }
            recognizer = BoardRecognizer(pose, layout)
            AssistantState.appendLog("ONNX 模型已加载")
        } catch (e: Throwable) {
            AssistantState.appendLog("模型加载失败: ${e.message}")
        }
    }

    // ---------------------------------------------------------------- 监控循环

    fun startMonitoring(context: Context) {
        if (job?.isActive == true) return
        AssistantState.monitoring = true
        AssistantState.appendLog("连续监控启动")
        job = scope.launch {
            while (AssistantState.monitoring) {
                try {
                    loopOnce(context)
                } catch (e: Throwable) {
                    Log.w(TAG, "监控循环异常: ${e.message}")
                    AssistantState.appendLog("循环异常: ${e.message}")
                }
                delay(LOOP_INTERVAL_MS)
            }
        }
    }

    fun stopMonitoring() {
        AssistantState.monitoring = false
        job?.cancel()
        job = null
        ArrowOverlay.hide()
        AssistantState.appendLog("监控停止")
    }

    /** 单次识别（「识别一次」按钮） */
    suspend fun recognizeOnce(context: Context): RecognitionResult? {
        ensureRecognizer(context)
        val rec = recognizer ?: run {
            AssistantState.appendLog("识别器未初始化")
            return null
        }
        if (!ScreenCaptureService.isRunning) {
            AssistantState.appendLog("请先点「开始屏幕录制」")
            return null
        }
        var out: RecognitionResult? = null
        withFrame { bmp ->
            val result = rec.recognize(bmp)
            onRecognized(context, bmp, result, updateEngine = true)
            out = result
        }
        return out
    }

    /** 识别 + 引擎分析（「分析当前局面」按钮） */
    suspend fun analyzeOnce(context: Context) {
        val result = recognizeOnce(context) ?: return
        if (!result.isValid) {
            AssistantState.appendLog("棋盘无效")
            return
        }
        AssistantState.appendLog("分析中...")
        try {
            val move = queryEngineCached(result.boardState.toFen())
            applyEngineResult(move, result.boardState)
            AssistantState.appendLog("分析完成: ${move.uci} [${move.source}]")
        } catch (e: Throwable) {
            AssistantState.appendLog("分析失败: ${e.message}")
        }
    }

    // ---------------------------------------------------------------- 内部

    private suspend fun loopOnce(context: Context) {
        val rec = recognizer ?: return
        if (!ScreenCaptureService.isRunning) {
            AssistantState.status = "屏幕录制未运行"
            return
        }
        withFrame { bmp ->
            val result = rec.recognize(bmp)
            onRecognized(context, bmp, result, updateEngine = AssistantState.autoPlayOn || AssistantState.arrowOn)
            if (result != null && result.isValid) {
                maybeAutoPlay(context, result)
            }
        }
    }

    private suspend fun withFrame(block: suspend (Bitmap) -> Unit): Unit {
        val bmp = ScreenCaptureService.grabFrame()
        if (bmp == null) {
            AssistantState.status = "无帧（刚启动时需等待 1~2 秒）"
            return
        }
        block(bmp)
    }

    /** 更新识别结果到状态，并按需查询引擎/画箭头 */
    private suspend fun onRecognized(
        context: Context,
        bmp: Bitmap,
        result: RecognitionResult?,
        updateEngine: Boolean
    ) {
        AssistantState.preview = bmp
        if (result == null) {
            AssistantState.status = "未检测到棋盘"
            return
        }
        AssistantState.status = if (result.isValid) "识别成功" else "识别结果无效"
        AssistantState.confidence = result.confidence
        if (!result.isValid) return

        // ---- 轮次推断：前后布局差异 → 是谁走子 ----
        val cur = result.boardState
        val prev = prevLayout
        if (prev != null && !prev.sameLayout(cur)) {
            val mv = prev.inferredMove(cur)
            if (mv != null) {
                val mover = prev[mv.from]
                myTurn = mover != null && mover.side == AssistantState.mySide
            } else {
                // 无法推断（摆棋/多步间隔），保守认为轮到我方
                myTurn = true
            }
        }
        AssistantState.myTurn = myTurn
        prevLayout = cur.clone()

        if (!updateEngine) return

        // ---- 引擎查询（局面不变时命中缓存） ----
        try {
            val move = queryEngineCached(cur.toFen())
            applyEngineResult(move, cur)
            if (AssistantState.arrowOn) {
                showArrow(context, result, move, cur)
            }
        } catch (e: Throwable) {
            AssistantState.appendLog("引擎查询失败: ${e.message}")
        }
    }

    /** 把引擎结果写入状态面板 */
    private fun applyEngineResult(move: EngineMove, state: BoardState) {
        AssistantState.bestMoveUci = move.uci
        AssistantState.bestMoveCn = ChineseNotation.convert(move.uci, state)
        AssistantState.score = if (move.scoreMate != null) "杀${move.scoreMate}" else "${move.scoreCp}cp"
        AssistantState.depth = "${move.depth}"
        AssistantState.pv = move.pv.joinToString(" ")
        AssistantState.engineSource = move.source
    }

    /** 局面缓存查询：同 FEN 不重复请求云端 */
    private suspend fun queryEngineCached(fen: String): EngineMove {
        engineCache[fen]?.let { return it }
        val move = cloudEngine.bestMove(fen, 1000)
        if (engineCache.size > 64) engineCache.clear()
        engineCache[fen] = move
        return move
    }

    /** 在屏幕坐标上画推荐着法箭头 */
    private fun showArrow(context: Context, result: RecognitionResult, move: EngineMove, state: BoardState) {
        if (!ArrowOverlay.canDraw(context)) return
        val uciMove = UciMove.parse(move.uci) ?: return
        val bmp = AssistantState.preview ?: return
        val screenW = bmp.width
        val screenH = bmp.height
        val r = result.boardRect
        val boardLeft = r.left * screenW
        val boardTop = r.top * screenH
        val boardW = (r.right - r.left) * screenW
        val boardH = (r.bottom - r.top) * screenH
        val from = PointF(
            (boardLeft + boardW * uciMove.from.col / 8).toFloat(),
            (boardTop + boardH * uciMove.from.row / 9).toFloat()
        )
        val to = PointF(
            (boardLeft + boardW * uciMove.to.col / 8).toFloat(),
            (boardTop + boardH * uciMove.to.row / 9).toFloat()
        )
        ArrowOverlay.show(context, from, to, ChineseNotation.convert(move.uci, state))
    }

    /** 自动落子：轮到己方时点击 from → to */
    private suspend fun maybeAutoPlay(context: Context, result: RecognitionResult) {
        if (!AssistantState.autoPlayOn) return
        if (!myTurn) return

        val now = SystemClock.elapsedRealtime()
        if (now - lastClickAt < AUTO_PLAY_COOLDOWN_MS) return

        val a11y = AutoPlayAccessibilityService.get()
        if (a11y == null) {
            // 没有无障碍服务时给出明确提示，而不是静默失败
            AssistantState.status = "自动下棋未生效：无障碍服务未开启"
            return
        }
        if (!a11y.enabled) return

        try {
            val move = queryEngineCached(result.boardState.toFen())
            val uciMove = UciMove.parse(move.uci) ?: return
            val r = result.boardRect
            val bmp = AssistantState.preview ?: return
            val rect = Rect(
                (r.left * bmp.width).toInt(),
                (r.top * bmp.height).toInt(),
                (r.right * bmp.width).toInt(),
                (r.bottom * bmp.height).toInt()
            )
            a11y.boardScreenRect = rect
            lastClickAt = now
            myTurn = false
            AssistantState.myTurn = false
            val ok = a11y.executeMove(uciMove)
            AssistantState.appendLog(
                if (ok) "自动落子: ${move.uci}（${ChineseNotation.convert(move.uci, result.boardState)}）"
                else "自动落子手势派发失败"
            )
        } catch (e: Throwable) {
            AssistantState.appendLog("自动落子异常: ${e.message}")
        }
    }

    /** 供外部观察：我方执子 */
    fun mySideName(): String =
        if (AssistantState.mySide == PieceSide.RED) "红方" else "黑方"
}
