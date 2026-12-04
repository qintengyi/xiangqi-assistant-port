package com.xiangqi.assistant.capture

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.graphics.Bitmap
import android.graphics.PixelFormat
import android.hardware.display.DisplayManager
import android.hardware.display.VirtualDisplay
import android.media.Image
import android.media.ImageReader
import android.media.projection.MediaProjection
import android.media.projection.MediaProjectionManager
import android.os.Build
import android.os.Handler
import android.os.HandlerThread
import android.os.IBinder
import android.os.Looper
import android.util.DisplayMetrics
import android.util.Log
import android.view.WindowManager

/**
 * 屏幕采集前台服务。
 *
 * 为什么必须是前台服务：
 * Android 10(Q) 起 MediaProjection 必须绑定前台服务；Android 14(API 34) 起
 * 还强制要求：
 *   1. 前台服务类型声明为 mediaProjection（manifest + startForeground 都要带 type）
 *   2. 必须在 createVirtualDisplay 之前注册 MediaProjection.Callback，
 *      否则底层直接抛 SecurityException("Must register a callback before starting capture")
 *   3. 前台服务必须在 getMediaProjection/createVirtualDisplay 之前启动
 *
 * 旧实现直接在 Activity 里 createVirtualDisplay，在 Android 14 上必然闪退——
 * 这就是"点开始屏幕录制马上闪退"的根因。
 *
 * 帧数据通过 [ScreenCaptureService.latestBitmap] 供 UI 层读取，避免跨进程传输。
 */
class ScreenCaptureService : Service() {

    private var projection: MediaProjection? = null
    private var imageReader: ImageReader? = null
    private var virtualDisplay: VirtualDisplay? = null
    private var handlerThread: HandlerThread? = null
    private var handler: Handler? = null

    private var width = 1080
    private var height = 1920
    private var density = 1

    /** MediaProjection 被系统回收（用户点停止投放/切换任务）时必须释放资源 */
    private val projectionCallback = object : MediaProjection.Callback() {
        override fun onStop() {
            Log.i(TAG, "MediaProjection 被系统停止")
            teardown()
            stopSelf()
        }
    }

    /** 通知共享状态：采集已停止（Activity 被销毁时也能感知） */
    private fun notifyStopped() {
        try {
            com.xiangqi.assistant.pipeline.AssistantState.capturing = false
            com.xiangqi.assistant.pipeline.AssistantState.status = "屏幕录制已停止"
            if (com.xiangqi.assistant.pipeline.AssistantState.monitoring) {
                com.xiangqi.assistant.pipeline.AssistantPipeline.stopMonitoring()
            }
        } catch (_: Throwable) { }
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_STOP) {
            teardown()
            stopSelf()
            return START_NOT_STICKY
        }

        val resultCode = intent?.getIntExtra(EXTRA_RESULT_CODE, 0) ?: 0
        val data: Intent? = if (Build.VERSION.SDK_INT >= 33) {
            intent?.getParcelableExtra(EXTRA_RESULT_DATA, Intent::class.java)
        } else {
            @Suppress("DEPRECATION")
            intent?.getParcelableExtra(EXTRA_RESULT_DATA)
        }
        if (data == null) {
            Log.e(TAG, "缺少 MediaProjection 授权数据")
            stopSelf()
            return START_NOT_STICKY
        }

        // 必须先把服务提升为前台（type=mediaProjection），否则后续 createVirtualDisplay 抛异常
        startAsForeground()

        return try {
            startCapture(resultCode, data)
            START_STICKY
        } catch (t: Throwable) {
            Log.e(TAG, "启动屏幕采集失败", t)
            teardown()
            stopSelf()
            START_NOT_STICKY
        }
    }

    private fun startAsForeground() {
        val nm = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val ch = NotificationChannel(
                CHANNEL_ID,
                "屏幕识别",
                NotificationManager.IMPORTANCE_LOW
            ).apply { description = "棋盘识别运行时保持屏幕采集" }
            nm.createNotificationChannel(ch)
        }

        val builder = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            Notification.Builder(this, CHANNEL_ID)
        } else {
            @Suppress("DEPRECATION")
            Notification.Builder(this)
        }
        val notification = builder
            .setContentTitle("象棋助手")
            .setContentText("正在识别屏幕棋盘")
            .setSmallIcon(android.R.drawable.ic_menu_view)
            .setOngoing(true)
            .build()

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            // Android 14 起 type 必须与 manifest 的 foregroundServiceType 一致
            startForeground(
                NOTIFICATION_ID,
                notification,
                ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION
            )
        } else {
            startForeground(NOTIFICATION_ID, notification)
        }
    }

    private fun startCapture(resultCode: Int, data: Intent) {
        val mgr = getSystemService(Context.MEDIA_PROJECTION_SERVICE) as MediaProjectionManager
        val proj = mgr.getMediaProjection(resultCode, data)
        if (proj == null) {
            Log.e(TAG, "getMediaProjection 返回 null")
            stopSelf()
            return
        }
        projection = proj

        // 关键顺序：先注册 Callback，再 createVirtualDisplay（Android 14 硬性要求）
        proj.registerCallback(projectionCallback, Handler(Looper.getMainLooper()))

        val wm = getSystemService(Context.WINDOW_SERVICE) as WindowManager
        val metrics = DisplayMetrics()
        @Suppress("DEPRECATION")
        wm.defaultDisplay.getRealMetrics(metrics)
        width = metrics.widthPixels
        height = metrics.heightPixels
        density = metrics.densityDpi

        val thread = HandlerThread("xq-capture").also { it.start() }
        handlerThread = thread
        handler = Handler(thread.looper)

        val reader = ImageReader.newInstance(width, height, PixelFormat.RGBA_8888, 3)
        imageReader = reader

        virtualDisplay = proj.createVirtualDisplay(
            "XiangqiScreen",
            width,
            height,
            density,
            DisplayManager.VIRTUAL_DISPLAY_FLAG_AUTO_MIRROR,
            reader.surface,
            null,
            handler
        )

        latestBitmap = null
        isRunning = true
        Log.i(TAG, "屏幕采集已启动 ${width}x${height} @${density}dpi")
    }

    private fun teardown() {
        isRunning = false
        latestBitmap = null
        try { virtualDisplay?.release() } catch (e: Throwable) { Log.w(TAG, "release display: ${e.message}") }
        try { imageReader?.close() } catch (e: Throwable) { Log.w(TAG, "close reader: ${e.message}") }
        try { projection?.unregisterCallback(projectionCallback) } catch (e: Throwable) { }
        try { projection?.stop() } catch (e: Throwable) { Log.w(TAG, "stop projection: ${e.message}") }
        virtualDisplay = null
        imageReader = null
        projection = null
        handlerThread?.quitSafely()
        handlerThread = null
        handler = null
        stopForegroundCompat()
        notifyStopped()
    }

    private fun stopForegroundCompat() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.N) {
            stopForeground(STOP_FOREGROUND_REMOVE)
        } else {
            @Suppress("DEPRECATION")
            stopForeground(true)
        }
    }

    override fun onDestroy() {
        teardown()
        super.onDestroy()
    }

    companion object {
        private const val TAG = "ScreenCaptureService"
        private const val CHANNEL_ID = "xq_screen_capture"
        private const val NOTIFICATION_ID = 10086

        const val ACTION_STOP = "com.xiangqi.assistant.STOP_CAPTURE"
        const val EXTRA_RESULT_CODE = "result_code"
        const val EXTRA_RESULT_DATA = "result_data"

        /** 采集是否在运行（供 UI 判断状态） */
        @Volatile
        var isRunning: Boolean = false
            private set

        /** 最近一次抓取到的帧，由 [grabFrame] 更新 */
        @Volatile
        private var latestBitmap: Bitmap? = null

        /** 启动采集服务（必须在拿到 MediaProjection 授权后调用） */
        fun start(context: Context, resultCode: Int, data: Intent): Intent {
            return Intent(context, ScreenCaptureService::class.java).apply {
                putExtra(EXTRA_RESULT_CODE, resultCode)
                putExtra(EXTRA_RESULT_DATA, data)
            }
        }

        fun stop(context: Context) {
            context.startService(
                Intent(context, ScreenCaptureService::class.java).apply { action = ACTION_STOP }
            )
        }

        /**
         * 主动从 ImageReader 取一帧。
         *
         * 旧实现只在 UI 轮询里 acquireLatestImage，若两次轮询之间没有新帧，
         * ImageReader 的缓冲区会堆积并被系统丢弃，表现为"识别一次"经常拿不到图。
         * 这里统一做 drain：丢弃历史帧只留最新一张。
         */
        fun grabFrame(): Bitmap? {
            val reader = instance?.imageReader ?: return latestBitmap
            var image: Image? = null
            var picked: Image? = null
            try {
                // 清掉积压帧，只保留最新
                while (true) {
                    val img = try { reader.acquireLatestImage() } catch (e: Throwable) { null } ?: break
                    picked?.close()
                    picked = img
                }
                image = picked
                if (image == null) return latestBitmap
                val bmp = imageToBitmap(image, instance!!.width, instance!!.height)
                if (bmp != null) latestBitmap = bmp
                return latestBitmap
            } catch (t: Throwable) {
                Log.w(TAG, "grabFrame 失败: ${t.message}")
                return latestBitmap
            } finally {
                try { image?.close() } catch (e: Throwable) { }
            }
        }

        private fun imageToBitmap(image: Image, width: Int, height: Int): Bitmap? {
            return try {
                val plane = image.planes[0]
                val buffer = plane.buffer
                val pixelStride = plane.pixelStride
                val rowStride = plane.rowStride
                val rowPadding = rowStride - pixelStride * width
                val bmp = Bitmap.createBitmap(
                    width + rowPadding / pixelStride,
                    height,
                    Bitmap.Config.ARGB_8888
                )
                buffer.rewind()
                bmp.copyPixelsFromBuffer(buffer)
                if (rowPadding > 0) {
                    val cropped = Bitmap.createBitmap(bmp, 0, 0, width, height)
                    bmp.recycle()
                    cropped
                } else {
                    bmp
                }
            } catch (t: Throwable) {
                Log.w(TAG, "imageToBitmap 失败: ${t.message}")
                null
            }
        }

        /** 由 Service 在 onStartCommand 里登记，供静态 grabFrame 使用 */
        @Volatile
        var instance: ScreenCaptureService? = null
            private set
    }

    override fun onCreate() {
        super.onCreate()
        instance = this
    }
}
