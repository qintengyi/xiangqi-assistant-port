package com.xiangqi.assistant.ui

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Bitmap
import android.graphics.Rect
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.core.content.ContextCompat
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.Stop
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.xiangqi.assistant.accessibility.AutoPlayAccessibilityService
import com.xiangqi.assistant.capture.ScreenCaptureService
import com.xiangqi.assistant.engine.ChineseNotation
import com.xiangqi.assistant.engine.CloudEngineClient
import com.xiangqi.assistant.model.*
import com.xiangqi.assistant.recognition.BoardRecognizer
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

class MainActivity : ComponentActivity() {
    private var recognizer: BoardRecognizer? = null
    private val cloudEngine = CloudEngineClient()

    // 可观察状态
    private val uiState = mutableStateOf(UiState())

    data class UiState(
        val preview: Bitmap? = null,
        val status: String = "就绪",
        val bestMoveUci: String = "--",
        val bestMoveCn: String = "--",
        val score: String = "--",
        val depth: String = "--",
        val pv: String = "--",
        val log: String = "",
        val autoPlay: Boolean = false,
        val monitoring: Boolean = false,
        val capturing: Boolean = false,
        val confidence: Double = 0.0
    )

    /** Android 13+ 通知权限：前台服务通知不显示会导致部分机型直接拒绝启动前台服务 */
    private val notificationPermissionLauncher = registerForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { granted ->
        appendLog(if (granted) "通知权限已授予" else "通知权限被拒绝（录屏通知可能不显示）")
    }

    /** 系统录屏授权回调 → 转交前台服务启动采集 */
    private val captureLauncher = registerForActivityResult(
        ActivityResultContracts.StartActivityForResult()
    ) { result ->
        if (result.resultCode == RESULT_OK && result.data != null) {
            try {
                // Android 14 起 MediaProjection 必须由前台服务持有，
                // 直接在 Activity 里 createVirtualDisplay 会抛 SecurityException 闪退。
                val svc = ScreenCaptureService.start(this, result.resultCode, result.data!!)
                ContextCompat.startForegroundService(this, svc)
                uiState.value = uiState.value.copy(status = "屏幕录制已启动", capturing = true)
                appendLog("屏幕录制已启动（前台服务）")
            } catch (t: Throwable) {
                uiState.value = uiState.value.copy(status = "启动录屏失败")
                appendLog("启动录屏失败: ${t.javaClass.simpleName}: ${t.message}")
            }
        } else {
            uiState.value = uiState.value.copy(status = "屏幕录制被拒绝", capturing = false)
            appendLog("屏幕录制被拒绝")
        }
    }

    private fun requestStartCapture() {
        // 先要通知权限（Android 13+），再弹系统录屏授权
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU &&
            ContextCompat.checkSelfPermission(this, Manifest.permission.POST_NOTIFICATIONS)
            != PackageManager.PERMISSION_GRANTED
        ) {
            notificationPermissionLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
        }
        val mgr = getSystemService(android.content.Context.MEDIA_PROJECTION_SERVICE)
                as android.media.projection.MediaProjectionManager
        captureLauncher.launch(mgr.createScreenCaptureIntent())
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        loadModels()
        setContent {
            MaterialTheme(
                colorScheme = darkColorScheme(
                    primary = Color(0xFF007ACC),
                    background = Color(0xFF1F1F1F),
                    surface = Color(0xFF2D2D30)
                )
            ) {
                Surface(modifier = Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) {
                    MainScreen()
                }
            }
        }
    }

    private fun loadModels() {
        try {
            val poseBytes = assets.open("pose.onnx").use { it.readBytes() }
            val layoutBytes = assets.open("layout_recognition.onnx").use { it.readBytes() }
            recognizer = BoardRecognizer(poseBytes, layoutBytes)
            appendLog("ONNX 模型已加载")
        } catch (e: Exception) {
            appendLog("模型加载失败: ${e.message}")
        }
    }

    private fun appendLog(msg: String) {
        val ts = java.text.SimpleDateFormat("HH:mm:ss", java.util.Locale.getDefault()).format(java.util.Date())
        uiState.value = uiState.value.copy(log = uiState.value.log + "[$ts] $msg\n")
    }

    @Composable
    private fun MainScreen() {
        val state by uiState
        val scope = rememberCoroutineScope()

        Row(modifier = Modifier.fillMaxSize().padding(16.dp)) {
            // 左侧：预览
            Column(modifier = Modifier.weight(1f).padding(end = 12.dp)) {
                Text("象棋助手", fontSize = 22.sp, fontWeight = FontWeight.SemiBold, color = Color.White)
                Text("Android 版", fontSize = 12.sp, color = Color.Gray)
                Spacer(modifier = Modifier.height(12.dp))
                // 预览区
                Box(
                    modifier = Modifier
                        .weight(1f)
                        .fillMaxWidth()
                        .background(Color(0xFF1A1A1A), RoundedCornerShape(8.dp))
                ) {
                    state.preview?.let {
                        Image(
                            bitmap = it.asImageBitmap(),
                            contentDescription = "屏幕预览",
                            modifier = Modifier.fillMaxSize()
                        )
                    } ?: Text(
                        "点击「开始屏幕录制」",
                        color = Color.Gray,
                        modifier = Modifier.align(Alignment.Center)
                    )
                }
                Spacer(modifier = Modifier.height(8.dp))
                Text(state.status, color = Color.Gray)
            }

            // 右侧：控制面板
            Column(
                modifier = Modifier.width(340.dp).verticalScroll(rememberScrollState())
            ) {
                // 屏幕录制
                Card(
                    modifier = Modifier.fillMaxWidth().padding(bottom = 8.dp),
                    colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface)
                ) {
                    Column(modifier = Modifier.padding(12.dp)) {
                        Text("屏幕识别", fontWeight = FontWeight.SemiBold, color = Color.White)
                        Spacer(modifier = Modifier.height(8.dp))
                        Row {
                            Button(onClick = {
                                if (!state.capturing) requestStartCapture()
                                else {
                                    ScreenCaptureService.stop(this@MainActivity)
                                    uiState.value = uiState.value.copy(capturing = false, status = "屏幕录制已停止")
                                    appendLog("屏幕录制已停止")
                                }
                            }) { Text(if (state.capturing) "停止屏幕录制" else "开始屏幕录制") }
                            Spacer(modifier = Modifier.width(8.dp))
                            Button(onClick = {
                                scope.launch { captureAndRecognize() }
                            }, colors = ButtonDefaults.buttonColors(containerColor = MaterialTheme.colorScheme.surface)) {
                                Text("识别一次")
                            }
                        }
                        Spacer(modifier = Modifier.height(8.dp))
                        Button(onClick = {
                            if (state.monitoring) {
                                uiState.value = uiState.value.copy(monitoring = false)
                                appendLog("监控停止")
                            } else {
                                uiState.value = uiState.value.copy(monitoring = true)
                                appendLog("连续监控启动")
                                scope.launch { monitorLoop() }
                            }
                        }) {
                            Icon(if (state.monitoring) Icons.Default.Stop else Icons.Default.PlayArrow, contentDescription = null)
                            Spacer(Modifier.width(4.dp))
                            Text(if (state.monitoring) "停止监控" else "开始监控")
                        }
                    }
                }

                // 引擎分析
                Card(
                    modifier = Modifier.fillMaxWidth().padding(bottom = 8.dp),
                    colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface)
                ) {
                    Column(modifier = Modifier.padding(12.dp)) {
                        Text("引擎分析", fontWeight = FontWeight.SemiBold, color = Color.White)
                        Spacer(modifier = Modifier.height(8.dp))
                        Button(onClick = {
                            scope.launch { analyzeCurrent() }
                        }) { Text("分析当前局面") }
                        Spacer(modifier = Modifier.height(8.dp))
                        InfoRow("UCI:", state.bestMoveUci)
                        InfoRow("中文:", state.bestMoveCn)
                        InfoRow("评分:", state.score)
                        InfoRow("深度:", state.depth)
                        InfoRow("主要变化:", state.pv)
                    }
                }

                // 自动下棋
                Card(
                    modifier = Modifier.fillMaxWidth().padding(bottom = 8.dp),
                    colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface)
                ) {
                    Column(modifier = Modifier.padding(12.dp)) {
                        Text("自动下棋", fontWeight = FontWeight.SemiBold, color = Color.White)
                        Spacer(modifier = Modifier.height(8.dp))
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Switch(checked = state.autoPlay, onCheckedChange = {
                                uiState.value = uiState.value.copy(autoPlay = it)
                                AutoPlayAccessibilityService.get()?.enabled = it
                                appendLog("自动下棋: ${if (it) "开" else "关"}")
                            })
                            Spacer(Modifier.width(8.dp))
                            Text("启用自动下棋", color = Color.White)
                        }
                        Text("启用后识别到轮到己方时自动点击落子", fontSize = 11.sp, color = Color.Gray)
                        Spacer(modifier = Modifier.height(8.dp))
                        Button(onClick = {
                            startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS))
                        }, colors = ButtonDefaults.buttonColors(containerColor = MaterialTheme.colorScheme.surface)) {
                            Text("开启无障碍权限")
                        }
                    }
                }

                // 日志
                Card(
                    modifier = Modifier.fillMaxWidth(),
                    colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface)
                ) {
                    Column(modifier = Modifier.padding(12.dp)) {
                        Text("运行日志", fontWeight = FontWeight.SemiBold, color = Color.White)
                        Spacer(modifier = Modifier.height(8.dp))
                        Text(state.log, fontSize = 11.sp, color = Color(0xFFAAAAAA))
                    }
                }
            }
        }
    }

    @Composable
    private fun InfoRow(label: String, value: String) {
        Row(modifier = Modifier.padding(vertical = 2.dp)) {
            Text(label, color = Color.Gray, modifier = Modifier.width(60.dp))
            Text(value, color = Color.White)
        }
    }

    private suspend fun monitorLoop() {
        while (uiState.value.monitoring) {
            captureAndRecognize()
            kotlinx.coroutines.delay(500)
        }
    }

    private suspend fun captureAndRecognize(): com.xiangqi.assistant.recognition.RecognitionResult? {
        val rec = recognizer ?: run {
            appendLog("识别器未初始化"); return null
        }
        if (!ScreenCaptureService.isRunning) {
            appendLog("请先点「开始屏幕录制」")
            return null
        }
        return withContext(Dispatchers.Default) {
            try {
                val bmp = ScreenCaptureService.grabFrame()
                if (bmp == null) { appendLog("无帧（刚启动时需等待 1~2 秒）"); return@withContext null }
                val result = rec.recognize(bmp)
                if (result == null) {
                    uiState.value = uiState.value.copy(preview = bmp, status = "未检测到棋盘")
                    return@withContext null
                }
                uiState.value = uiState.value.copy(
                    preview = bmp,
                    status = if (result.isValid) "识别成功" else "识别结果无效",
                    confidence = result.confidence
                )
                if (result.isValid) {
                    appendLog("识别: ${result.boardState.pieceCount}子, 置信度${"%.2f".format(result.confidence)}")
                    // 把归一化棋盘区域转成屏幕像素坐标，写入无障碍服务供自动下棋使用
                    val a11y = AutoPlayAccessibilityService.get()
                    if (a11y != null) {
                        val screenW = bmp.width
                        val screenH = bmp.height
                        val rect = android.graphics.Rect(
                            (result.boardRect.left * screenW).toInt(),
                            (result.boardRect.top * screenH).toInt(),
                            (result.boardRect.right * screenW).toInt(),
                            (result.boardRect.bottom * screenH).toInt()
                        )
                        a11y.boardScreenRect = rect
                    }
                    // 自动下棋
                    if (uiState.value.autoPlay) {
                        val move = cloudEngine.bestMove(result.boardState.toFen(), 1000)
                        uiState.value = uiState.value.copy(
                            bestMoveUci = move.uci,
                            bestMoveCn = ChineseNotation.convert(move.uci, result.boardState),
                            score = if (move.scoreMate != null) "杀${move.scoreMate}" else "${move.scoreCp}cp",
                            depth = "${move.depth}"
                        )
                        val a11y2 = AutoPlayAccessibilityService.get()
                        a11y2?.executeMove(UciMove.parse(move.uci) ?: return@withContext result)
                    }
                }
                result
            } catch (e: Exception) {
                appendLog("识别异常: ${e.message}")
                null
            }
        }
    }

    private suspend fun analyzeCurrent() {
        val result = captureAndRecognize() ?: return
        if (!result.isValid) { appendLog("棋盘无效"); return }
        try {
            appendLog("分析中...")
            val move = cloudEngine.bestMove(result.boardState.toFen(), 1000)
            uiState.value = uiState.value.copy(
                bestMoveUci = move.uci,
                bestMoveCn = ChineseNotation.convert(move.uci, result.boardState),
                score = if (move.scoreMate != null) "杀${move.scoreMate}" else "${move.scoreCp}cp",
                depth = "${move.depth}",
                pv = move.pv.joinToString(" "),
                status = "来源: ${move.source}"
            )
            appendLog("分析完成: ${move.uci} [${move.source}]")
        } catch (e: Exception) {
            appendLog("分析失败: ${e.message}")
        }
    }

    override fun onDestroy() {
        super.onDestroy()
        // 注意：不停止采集服务——用户切到象棋游戏时 Activity 会 onDestroy，
        // 若在这里 stop 会把录屏杀掉。采集服务由用户手动停止或系统回收。
        recognizer?.close()
    }
}
