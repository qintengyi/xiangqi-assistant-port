package com.xiangqi.assistant.accessibility

import android.accessibilityservice.AccessibilityService
import android.accessibilityservice.GestureDescription
import android.graphics.Path
import android.graphics.Rect
import android.os.Build
import android.util.Log
import android.view.accessibility.AccessibilityEvent
import com.xiangqi.assistant.model.UciMove

/**
 * 无障碍自动下棋服务：用 AccessibilityService 的手势 API 模拟点击棋盘交点。
 * 坐标换算（照搬上游 AutoPlayManager）：
 *   交点 x = boardRect.x + boardRect.w * col / 8
 *   交点 y = boardRect.y + boardRect.h * row / 9
 * 点两下（from、to），间隔约 0.25s。
 *
 * 需在系统设置 → 无障碍中开启本服务。
 */
class AutoPlayAccessibilityService : AccessibilityService() {

    /** 屏幕棋盘区域（像素坐标） */
    var boardScreenRect: Rect = Rect()

    /** 自动下棋总开关 */
    @Volatile
    var enabled: Boolean = false

    companion object {
        private const val TAG = "AutoPlayA11y"
        @Volatile
        private var instance: AutoPlayAccessibilityService? = null

        fun get(): AutoPlayAccessibilityService? = instance
    }

    override fun onServiceConnected() {
        super.onServiceConnected()
        instance = this
        Log.i(TAG, "无障碍自动下棋服务已连接")
    }

    override fun onAccessibilityEvent(event: AccessibilityEvent?) {}

    override fun onInterrupt() {}

    override fun onDestroy() {
        instance = null
        super.onDestroy()
    }

    /** 执行一步着法：点击 from 交点 → 点击 to 交点 */
    fun executeMove(move: UciMove) {
        if (!enabled) return
        if (boardScreenRect.width() <= 0 || boardScreenRect.height() <= 0) return
        val fromPt = intersection(move.from.col, move.from.row)
        val toPt = intersection(move.to.col, move.to.row)
        click(fromPt)
        try { Thread.sleep(250) } catch (_: InterruptedException) {}
        click(toPt)
    }

    private fun intersection(col: Int, row: Int): android.graphics.Point {
        val x = boardScreenRect.left + boardScreenRect.width() * col / 8
        val y = boardScreenRect.top + boardScreenRect.height() * row / 9
        return android.graphics.Point(x, y)
    }

    private fun click(point: android.graphics.Point) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.N) {
            Log.w(TAG, "需要 Android 7.0+ 才能用手势 API")
            return
        }
        val path = Path().apply { moveTo(point.x.toFloat(), point.y.toFloat()) }
        val stroke = GestureDescription.StrokeDescription(path, 0, 80)
        val gesture = GestureDescription.Builder().addStroke(stroke).build()
        val ok = dispatchGesture(gesture, object : GestureResultCallback() {
            override fun onCompleted(g: GestureDescription?) {
                Log.d(TAG, "点击完成 (${point.x},${point.y})")
            }
            override fun onCancelled(g: GestureDescription?) {
                Log.w(TAG, "点击取消 (${point.x},${point.y})")
            }
        }, null)
        if (!ok) Log.w(TAG, "手势派发失败")
    }
}
