package com.xiangqi.assistant.pipeline

import android.graphics.Bitmap
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import com.xiangqi.assistant.model.PieceSide

/**
 * 跨组件共享的界面状态（MainActivity + 后台监控管线共用）。
 *
 * 为什么用全局单例而不是 Activity 内部 state：
 * 旧实现把监控循环放在 Activity 的 rememberCoroutineScope 里，
 * 用户切到象棋游戏时 Activity 走 onStop/onDestroy，协程域被取消，
 * 监控/自动下棋全部停止——这是"自动下棋没法工作"的根因。
 * Compose snapshot state 可跨线程读写，Activity 销毁重建不影响后台管线。
 */
object AssistantState {

    // ---- 运行状态 ----
    /** 屏幕采集（MediaProjection 前台服务）是否运行 */
    var capturing: Boolean by mutableStateOf(false)

    /** 连续监控是否运行 */
    var monitoring: Boolean by mutableStateOf(false)

    /** 无障碍服务是否已连接（自动下棋的前提） */
    var a11yConnected: Boolean by mutableStateOf(false)

    /** 悬浮窗权限是否已授予（箭头提示的前提） */
    var overlayGranted: Boolean by mutableStateOf(false)

    // ---- 识别结果 ----
    var preview: Bitmap? by mutableStateOf(null)
    var status: String by mutableStateOf("就绪")
    var confidence: Double by mutableStateOf(0.0)

    // ---- 引擎结果 ----
    var bestMoveUci: String by mutableStateOf("--")
    var bestMoveCn: String by mutableStateOf("--")
    var score: String by mutableStateOf("--")
    var depth: String by mutableStateOf("--")
    var pv: String by mutableStateOf("--")
    var engineSource: String by mutableStateOf("--")

    // ---- 设置 ----
    /** 自动下棋总开关：默认关闭，手动开启才自动落子 */
    var autoPlayOn: Boolean by mutableStateOf(false)

    /** 悬浮窗箭头开关 */
    var arrowOn: Boolean by mutableStateOf(true)

    /** 我执红 / 我执黑：只有轮到己方才自动落子 */
    var mySide: PieceSide by mutableStateOf(PieceSide.RED)

    /** 是否轮到我方（由管线通过前后布局差异推断） */
    var myTurn: Boolean by mutableStateOf(true)

    // ---- 日志 ----
    private val logBuf = StringBuilder()

    var log: String by mutableStateOf("")
        private set

    fun appendLog(msg: String) {
        val ts = java.text.SimpleDateFormat("HH:mm:ss", java.util.Locale.getDefault())
            .format(java.util.Date())
        val line = "[$ts] $msg\n"
        synchronized(logBuf) {
            logBuf.append(line)
            if (logBuf.length > 9000) logBuf.delete(0, logBuf.length - 9000)
            log = logBuf.toString()
        }
    }

    fun clearLog() {
        synchronized(logBuf) {
            logBuf.clear()
            log = ""
        }
    }
}
