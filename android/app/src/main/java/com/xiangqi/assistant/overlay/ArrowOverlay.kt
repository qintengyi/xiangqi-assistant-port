package com.xiangqi.assistant.overlay

import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Path
import android.graphics.PixelFormat
import android.graphics.PointF
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import android.util.TypedValue
import android.view.WindowManager

/**
 * 箭头悬浮窗：在整个屏幕上方绘制推荐着法箭头（from → to），覆盖在象棋游戏之上。
 *
 * 需要「显示在其他应用上层」权限（SYSTEM_ALERT_WINDOW），未授予时静默跳过
 * （识别和自动下棋不受影响）。
 *
 * 注意 FLAG_NOT_TOUCHABLE：悬浮窗绝不拦截触摸，游戏点击穿透。
 */
object ArrowOverlay {

    private const val TAG = "ArrowOverlay"

    /** 箭头显示时长，超时自动隐藏（避免残影遮挡） */
    private const val SHOW_DURATION_MS = 2600L

    private val mainHandler = Handler(Looper.getMainLooper())
    private var view: ArrowView? = null
    private var windowManager: WindowManager? = null
    private val hideRunnable = Runnable { hide() }

    /** 是否已授予悬浮窗权限 */
    fun canDraw(context: Context): Boolean {
        return if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M) {
            Settings.canDrawOverlays(context)
        } else true
    }

    /**
     * 显示/更新箭头。线程安全：任意线程可调用，内部切主线程操作 WindowManager。
     * @param from 起点屏幕像素坐标
     * @param to   终点屏幕像素坐标
     * @param label 着法中文描述（如"炮二平五"）
     */
    fun show(context: Context, from: PointF, to: PointF, label: String) {
        mainHandler.post {
            try {
                val appContext = context.applicationContext
                val wm = appContext.getSystemService(Context.WINDOW_SERVICE) as WindowManager
                windowManager = wm
                var v = view
                if (v == null) {
                    v = ArrowView(appContext)
                    val type = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                        WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY
                    } else {
                        @Suppress("DEPRECATION")
                        WindowManager.LayoutParams.TYPE_PHONE
                    }
                    val params = WindowManager.LayoutParams(
                        WindowManager.LayoutParams.MATCH_PARENT,
                        WindowManager.LayoutParams.MATCH_PARENT,
                        type,
                        WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE
                                or WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE
                                or WindowManager.LayoutParams.FLAG_NOT_TOUCH_MODAL
                                or WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS
                                or WindowManager.LayoutParams.FLAG_HARDWARE_ACCELERATED,
                        PixelFormat.TRANSLUCENT
                    )
                    wm.addView(v, params)
                    view = v
                }
                v.update(from, to, label)
                mainHandler.removeCallbacks(hideRunnable)
                mainHandler.postDelayed(hideRunnable, SHOW_DURATION_MS)
            } catch (e: Throwable) {
                // 通常是未授予悬浮窗权限（BadTokenException）——静默，由管线负责提示
                android.util.Log.w(TAG, "显示箭头失败: ${e.message}")
            }
        }
    }

    fun hide() {
        if (Looper.myLooper() == mainHandler.looper) {
            try {
                view?.let { windowManager?.removeView(it) }
            } catch (e: Throwable) {
                android.util.Log.w(TAG, "隐藏箭头失败: ${e.message}")
            }
            view = null
            mainHandler.removeCallbacks(hideRunnable)
        } else {
            mainHandler.post { hide() }
        }
    }

    // ---------------------------------------------------------------- 视图

    private class ArrowView(context: Context) : android.view.View(context) {

        private var from: PointF? = null
        private var to: PointF? = null
        private var label: String = ""

        private val density = resources.displayMetrics.density

        private val linePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = Color.argb(215, 41, 182, 246)
            style = Paint.Style.STROKE
            strokeCap = Paint.Cap.ROUND
            strokeWidth = 6f * density
        }
        private val fillPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = Color.argb(215, 41, 182, 246)
            style = Paint.Style.FILL
        }
        private val haloPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = Color.argb(90, 255, 255, 255)
            style = Paint.Style.STROKE
            strokeCap = Paint.Cap.ROUND
            strokeWidth = 8f * density
        }
        private val dotPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = Color.argb(235, 255, 193, 7)
            style = Paint.Style.FILL
        }
        private val textBgPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = Color.argb(200, 20, 20, 24)
        }
        private val textPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = Color.WHITE
            textSize = 15f * density
            isFakeBoldText = true
        }

        fun update(from: PointF, to: PointF, label: String) {
            this.from = from
            this.to = to
            this.label = label
            visibility = VISIBLE
            invalidate()
        }

        override fun onDraw(canvas: Canvas) {
            val f = from ?: return
            val t = to ?: return
            val dx = t.x - f.x
            val dy = t.y - f.y
            val len = kotlin.math.sqrt(dx * dx + dy * dy)
            if (len < 1f) return
            val ux = dx / len
            val uy = dy / len

            // 起点留空圆点，终点留箭头长度
            val startGap = 14f * density
            val headLen = 16f * density
            val sx = f.x + ux * startGap
            val sy = f.y + uy * startGap
            val ex = t.x - ux * headLen
            val ey = t.y - uy * headLen

            // 白色描边（halo）提高任何背景下的可见度
            canvas.drawLine(sx, sy, ex, ey, haloPaint)
            canvas.drawLine(sx, sy, ex, ey, linePaint)

            // 箭头三角
            val wing = 9f * density
            val path = Path().apply {
                moveTo(t.x, t.y)
                lineTo(ex - uy * wing, ey + ux * wing)
                lineTo(ex + uy * wing, ey - ux * wing)
                close()
            }
            canvas.drawPath(path, fillPaint)

            // 起点圆点（被选中棋子位置）
            canvas.drawCircle(f.x, f.y, 7f * density, dotPaint)

            // 中点标签
            if (label.isNotEmpty()) {
                val mx = (f.x + t.x) / 2f
                val my = (f.y + t.y) / 2f - 14f * density
                val tw = textPaint.measureText(label)
                val pad = 6f * density
                val rectLeft = mx - tw / 2 - pad
                val rectTop = my - textPaint.textSize
                val rectRight = mx + tw / 2 + pad
                val rectBottom = my + pad
                val r = 6f * density
                canvas.drawRoundRect(rectLeft, rectTop, rectRight, rectBottom, r, r, textBgPaint)
                canvas.drawText(label, mx - tw / 2, my, textPaint)
            }
        }
    }
}
