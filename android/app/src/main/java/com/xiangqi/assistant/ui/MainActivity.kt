package com.xiangqi.assistant.ui

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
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
import com.xiangqi.assistant.capture.ScreenCaptureService
import com.xiangqi.assistant.model.PieceSide
import com.xiangqi.assistant.overlay.ArrowOverlay
import com.xiangqi.assistant.pipeline.AssistantPipeline
import com.xiangqi.assistant.pipeline.AssistantState
import kotlinx.coroutines.launch

/**
 * 主界面：只是后台管线的"遥控器 + 仪表盘"。
 *
 * 识别/引擎/自动落子逻辑全部在 [AssistantPipeline]（进程级单例），
 * 切到象棋游戏导致本 Activity 销毁时管线照常运行。
 */
class MainActivity : ComponentActivity() {

    /** Android 13+ 通知权限：前台服务通知不显示会导致部分机型直接拒绝启动前台服务 */
    private val notificationPermissionLauncher = registerForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { granted ->
        AssistantState.appendLog(if (granted) "通知权限已授予" else "通知权限被拒绝（录屏通知可能不显示）")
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
                AssistantState.capturing = true
                AssistantState.status = "屏幕录制已启动"
                AssistantState.appendLog("屏幕录制已启动（前台服务）")
            } catch (t: Throwable) {
                AssistantState.status = "启动录屏失败"
                AssistantState.appendLog("启动录屏失败: ${t.javaClass.simpleName}: ${t.message}")
            }
        } else {
            AssistantState.capturing = false
            AssistantState.status = "屏幕录制被拒绝"
            AssistantState.appendLog("屏幕录制被拒绝")
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        AssistantPipeline.ensureRecognizer(this)
        AssistantState.overlayGranted = ArrowOverlay.canDraw(this)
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

    override fun onResume() {
        super.onResume()
        // 从系统设置页返回时刷新两个权限状态
        AssistantState.overlayGranted = ArrowOverlay.canDraw(this)
        AssistantState.a11yConnected = com.xiangqi.assistant.accessibility.AutoPlayAccessibilityService.get() != null
        AssistantState.capturing = ScreenCaptureService.isRunning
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

    @Composable
    private fun MainScreen() {
        val scope = rememberCoroutineScope()

        Row(modifier = Modifier.fillMaxSize().padding(16.dp)) {
            // 左侧：预览 + 状态
            Column(modifier = Modifier.weight(1f).padding(end = 12.dp)) {
                Text("象棋助手", fontSize = 22.sp, fontWeight = FontWeight.SemiBold, color = Color.White)
                Text("Android 版", fontSize = 12.sp, color = Color.Gray)
                Spacer(modifier = Modifier.height(12.dp))
                Box(
                    modifier = Modifier
                        .weight(1f)
                        .fillMaxWidth()
                        .background(Color(0xFF1A1A1A), RoundedCornerShape(8.dp))
                ) {
                    AssistantState.preview?.let {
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
                Text(AssistantState.status, color = Color.Gray)
                Spacer(modifier = Modifier.height(4.dp))
                Row {
                    PermissionChip("无障碍", AssistantState.a11yConnected) {
                        startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS))
                    }
                    Spacer(Modifier.width(8.dp))
                    PermissionChip("悬浮窗", AssistantState.overlayGranted) {
                        // 请求悬浮窗权限
                        if (!ArrowOverlay.canDraw(this@MainActivity)) {
                            startActivity(
                                Intent(
                                    Settings.ACTION_MANAGE_OVERLAY_PERMISSION,
                                    Uri.parse("package:$packageName")
                                )
                            )
                        }
                    }
                }
            }

            // 右侧：控制面板
            Column(
                modifier = Modifier.width(340.dp).verticalScroll(rememberScrollState())
            ) {
                // ---- 屏幕识别 ----
                Card(
                    modifier = Modifier.fillMaxWidth().padding(bottom = 8.dp),
                    colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface)
                ) {
                    Column(modifier = Modifier.padding(12.dp)) {
                        Text("屏幕识别", fontWeight = FontWeight.SemiBold, color = Color.White)
                        Spacer(modifier = Modifier.height(8.dp))
                        Row {
                            Button(onClick = {
                                if (!AssistantState.capturing) requestStartCapture()
                                else {
                                    ScreenCaptureService.stop(this@MainActivity)
                                    AssistantState.capturing = false
                                    AssistantState.status = "屏幕录制已停止"
                                    AssistantState.appendLog("屏幕录制已停止")
                                }
                            }) { Text(if (AssistantState.capturing) "停止屏幕录制" else "开始屏幕录制") }
                            Spacer(modifier = Modifier.width(8.dp))
                            Button(onClick = {
                                scope.launch { AssistantPipeline.recognizeOnce(this@MainActivity) }
                            }, colors = ButtonDefaults.buttonColors(containerColor = MaterialTheme.colorScheme.surface)) {
                                Text("识别一次")
                            }
                        }
                        Spacer(modifier = Modifier.height(8.dp))
                        Button(onClick = {
                            if (AssistantState.monitoring) AssistantPipeline.stopMonitoring()
                            else AssistantPipeline.startMonitoring(this@MainActivity)
                        }) {
                            Icon(
                                if (AssistantState.monitoring) Icons.Default.Stop else Icons.Default.PlayArrow,
                                contentDescription = null
                            )
                            Spacer(Modifier.width(4.dp))
                            Text(if (AssistantState.monitoring) "停止监控" else "开始监控")
                        }
                        Text(
                            "监控在后台运行：切到象棋游戏后依然持续识别",
                            fontSize = 10.sp, color = Color.Gray
                        )
                    }
                }

                // ---- 引擎分析 ----
                Card(
                    modifier = Modifier.fillMaxWidth().padding(bottom = 8.dp),
                    colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface)
                ) {
                    Column(modifier = Modifier.padding(12.dp)) {
                        Text("引擎分析", fontWeight = FontWeight.SemiBold, color = Color.White)
                        Spacer(modifier = Modifier.height(8.dp))
                        Button(onClick = {
                            scope.launch { AssistantPipeline.analyzeOnce(this@MainActivity) }
                        }) { Text("分析当前局面") }
                        Spacer(modifier = Modifier.height(8.dp))
                        InfoRow("UCI:", AssistantState.bestMoveUci)
                        InfoRow("中文:", AssistantState.bestMoveCn)
                        InfoRow("评分:", AssistantState.score)
                        InfoRow("深度:", AssistantState.depth)
                        InfoRow("来源:", AssistantState.engineSource)
                        InfoRow("主要变化:", AssistantState.pv)
                    }
                }

                // ---- 自动下棋 ----
                Card(
                    modifier = Modifier.fillMaxWidth().padding(bottom = 8.dp),
                    colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface)
                ) {
                    Column(modifier = Modifier.padding(12.dp)) {
                        Text("自动下棋", fontWeight = FontWeight.SemiBold, color = Color.White)
                        Spacer(modifier = Modifier.height(8.dp))
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Switch(checked = AssistantState.autoPlayOn, onCheckedChange = {
                                AssistantState.autoPlayOn = it
                                if (it && !AssistantState.a11yConnected) {
                                    AssistantState.appendLog("⚠️ 无障碍服务未开启，自动落子不会生效——请点下方按钮开启")
                                    AssistantState.status = "请先开启无障碍权限"
                                }
                                AssistantState.appendLog("自动下棋: ${if (it) "开" else "关"}")
                            })
                            Spacer(Modifier.width(8.dp))
                            Text("启用自动下棋", color = Color.White)
                        }
                        Text(
                            "开启后：识别到轮到${if (AssistantState.mySide == PieceSide.RED) "红" else "黑"}方时自动点击落子",
                            fontSize = 11.sp, color = Color.Gray
                        )
                        Spacer(modifier = Modifier.height(8.dp))
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Text("我执:", color = Color.Gray)
                            Spacer(Modifier.width(8.dp))
                            FilterChip(
                                selected = AssistantState.mySide == PieceSide.RED,
                                onClick = { AssistantState.mySide = PieceSide.RED },
                                label = { Text("红") }
                            )
                            Spacer(Modifier.width(4.dp))
                            FilterChip(
                                selected = AssistantState.mySide == PieceSide.BLACK,
                                onClick = { AssistantState.mySide = PieceSide.BLACK },
                                label = { Text("黑") }
                            )
                            Spacer(Modifier.width(12.dp))
                            Text(
                                if (AssistantState.myTurn) "轮到我方" else "等待对方",
                                fontSize = 11.sp,
                                color = if (AssistantState.myTurn) Color(0xFF4CAF50) else Color.Gray
                            )
                        }
                        Spacer(modifier = Modifier.height(8.dp))
                        Button(onClick = {
                            startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS))
                        }, colors = ButtonDefaults.buttonColors(containerColor = MaterialTheme.colorScheme.surface)) {
                            Text("开启无障碍权限")
                        }
                        Text(
                            "路径：设置 → 无障碍 → 已下载的服务 → 象棋助手",
                            fontSize = 10.sp, color = Color.Gray
                        )
                    }
                }

                // ---- 箭头悬浮窗 ----
                Card(
                    modifier = Modifier.fillMaxWidth().padding(bottom = 8.dp),
                    colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface)
                ) {
                    Column(modifier = Modifier.padding(12.dp)) {
                        Text("箭头提示", fontWeight = FontWeight.SemiBold, color = Color.White)
                        Spacer(modifier = Modifier.height(8.dp))
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Switch(checked = AssistantState.arrowOn, onCheckedChange = {
                                AssistantState.arrowOn = it
                                if (!it) com.xiangqi.assistant.overlay.ArrowOverlay.hide()
                            })
                            Spacer(Modifier.width(8.dp))
                            Text("悬浮窗显示推荐箭头", color = Color.White)
                        }
                        if (!AssistantState.overlayGranted) {
                            Text(
                                "⚠️ 需要悬浮窗权限：点左下角「悬浮窗」按钮授予权限后生效",
                                fontSize = 11.sp, color = Color(0xFFFFA726)
                            )
                        }
                    }
                }

                // ---- 日志 ----
                Card(
                    modifier = Modifier.fillMaxWidth(),
                    colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface)
                ) {
                    Column(modifier = Modifier.padding(12.dp)) {
                        Text("运行日志", fontWeight = FontWeight.SemiBold, color = Color.White)
                        Spacer(modifier = Modifier.height(8.dp))
                        Text(AssistantState.log, fontSize = 11.sp, color = Color(0xFFAAAAAA))
                    }
                }
            }
        }
    }

    @Composable
    private fun PermissionChip(label: String, granted: Boolean, onClick: () -> Unit) {
        Surface(
            onClick = onClick,
            shape = RoundedCornerShape(50),
            color = if (granted) Color(0xFF2E7D32) else Color(0xFF616161)
        ) {
            Text(
                "$label ${if (granted) "✓" else "✗"}",
                fontSize = 11.sp,
                color = Color.White,
                modifier = Modifier.padding(horizontal = 10.dp, vertical = 4.dp)
            )
        }
    }

    @Composable
    private fun InfoRow(label: String, value: String) {
        Row(modifier = Modifier.padding(vertical = 2.dp)) {
            Text(label, color = Color.Gray, modifier = Modifier.width(60.dp))
            Text(value, color = Color.White)
        }
    }
}
