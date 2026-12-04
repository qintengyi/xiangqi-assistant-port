package com.xiangqi.assistant.engine

import com.xiangqi.assistant.model.*

/** UCI → 中文纵线记谱（炮二平五等） */
object ChineseNotation {
    private val cnDigits = arrayOf("一", "二", "三", "四", "五", "六", "七", "八", "九")

    fun convert(uci: String, state: BoardState): String {
        val move = UciMove.parse(uci) ?: return uci
        val piece = state[move.from] ?: return uci
        val isRed = piece.side == PieceSide.RED
        val fromColCn = if (isRed) 9 - move.from.col else move.from.col + 1
        val toColCn = if (isRed) 9 - move.to.col else move.to.col + 1
        val prefix = disambiguationPrefix(piece, move.from.col, move.from.row, state, isRed)
        val label = piece.kind.displayName(piece.side)
        val subject = prefix ?: "$label${cnDigit(fromColCn)}"
        val (dir, dest) = moveDescription(piece, isRed, move.from.row, move.to.row, toColCn)
        return "$subject$dir$dest"
    }

    private fun moveDescription(piece: Piece, isRed: Boolean, fromRow: Int, toRow: Int, toColCn: Int): Pair<String, String> {
        if (fromRow == toRow) return "平" to cnDigit(toColCn)
        val advancing = if (isRed) toRow < fromRow else toRow > fromRow
        val dir = if (advancing) "进" else "退"
        return when (piece.kind) {
            PieceKind.KNIGHT, PieceKind.BISHOP, PieceKind.ADVISOR -> dir to cnDigit(toColCn)
            else -> dir to cnDigit(kotlin.math.abs(toRow - fromRow))
        }
    }

    private fun disambiguationPrefix(piece: Piece, col: Int, row: Int, state: BoardState, isRed: Boolean): String? {
        val rows = (0 until 10).mapNotNull { r ->
            val p = state[col, r]
            if (p == piece) r else null
        }
        if (rows.size < 2) return null
        val name = piece.kind.displayName(piece.side)
        return if (rows.size == 2) {
            if (isRed) if (row == rows[0]) "前$name" else "后$name"
            else if (row == rows[1]) "前$name" else "后$name"
        } else if (rows.size == 3) {
            if (isRed) {
                when (row) { rows[0] -> "前$name"; rows[2] -> "后$name"; else -> "中$name" }
            } else {
                when (row) { rows[2] -> "前$name"; rows[0] -> "后$name"; else -> "中$name" }
            }
        } else null
    }

    fun cnDigit(n: Int): String = if (n in 1..9) cnDigits[n - 1] else n.toString()
}

/** 引擎返回的着法 */
data class EngineMove(
    val uci: String,
    val scoreCp: Int = 0,
    val scoreMate: Int? = null,
    val depth: Int = 0,
    val pv: List<String> = emptyList(),
    val source: String = "cloud",
    val timeMs: Int = 0
)

/**
 * 云引擎 HTTP 客户端：多节点轮询 + 故障转移 + 重试。
 * 安卓/iOS 只用云引擎（按用户要求）。
 */
class CloudEngineClient(
    private val endpoints: List<String> = listOf(
        "http://47.106.203.46:8018",   // A 公网网关
        "http://192.168.1.9:8017"      // B 内网 Pikafish 主力
    ),
    private val timeoutMs: Int = 15000
) {
    private var nextIdx = 0

    suspend fun bestMove(fen: String, movetimeMs: Int = 1000): EngineMove {
        val ordered = synchronized(this) {
            val list = mutableListOf<String>()
            for (i in endpoints.indices) list.add(endpoints[(nextIdx + i) % endpoints.size])
            nextIdx = (nextIdx + 1) % endpoints.size
            list
        }
        var lastErr: Throwable? = null
        for (ep in ordered) {
            try {
                val move = queryEndpoint(ep, fen, movetimeMs)
                if (move != null) return move
            } catch (e: Throwable) { lastErr = e }
        }
        throw IllegalStateException("所有云引擎节点均不可用", lastErr)
    }

    private suspend fun queryEndpoint(endpoint: String, fen: String, movetimeMs: Int): EngineMove? = kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) {
        val body = """{"fen":"${fen.replace("\"","\\\"")}","movetime":$movetimeMs}"""
        val url = java.net.URL(endpoint.trimEnd('/') + "/bestmove")
        val conn = (url.openConnection() as java.net.HttpURLConnection).apply {
            requestMethod = "POST"
            connectTimeout = timeoutMs
            readTimeout = timeoutMs
            doOutput = true
            setRequestProperty("Content-Type", "application/json")
        }
        try {
            conn.outputStream.use { it.write(body.toByteArray()) }
            if (conn.responseCode != 200) return@withContext null
            val resp = conn.inputStream.bufferedReader().readText()
            parseResponse(resp)
        } finally { conn.disconnect() }
    }

    private fun parseResponse(json: String): EngineMove? {
        // 简易 JSON 解析（避免引入 Gson 依赖）
        val okMatch = """"ok"\s*:\s*(true|false)""".toRegex().find(json)
        if (okMatch?.groupValues?.get(1) != "true") return null
        val bmMatch = """"bestmove"\s*:\s*"([^"]+)"""".toRegex().find(json) ?: return null
        val uci = bmMatch.groupValues[1].trim().trimEnd('\u0000')
        if (uci.isEmpty() || uci == "(none)") return null
        val depth = """"depth"\s*:\s*(\d+)""".toRegex().find(json)?.groupValues?.get(1)?.toIntOrNull() ?: 0
        val scoreCp = """"score_cp"\s*:\s*(-?\d+)""".toRegex().find(json)?.groupValues?.get(1)?.toIntOrNull() ?: 0
        val scoreMate = """"score_mate"\s*:\s*(-?\d+)""".toRegex().find(json)?.groupValues?.get(1)?.toIntOrNull()
        // 老版本节点（如局域网主力节点）不返回 source 字段，需按 depth 推断：
        // depth>0 说明经过真实搜索，depth==0 是 chessdb 兜底
        val explicitSource = """"source"\s*:\s*"([^"]+)"""".toRegex().find(json)?.groupValues?.get(1)
        val source = explicitSource ?: if (depth > 0) "pikafish" else "chessdb"
        val timeMs = """"time_ms"\s*:\s*(\d+)""".toRegex().find(json)?.groupValues?.get(1)?.toIntOrNull() ?: 0
        val pvMatch = """"pv"\s*:\s*\[([^\]]*)\]""".toRegex().find(json)
        val pv = pvMatch?.groupValues?.get(1)
            ?.split(",")
            ?.map { it.trim().trim('"') }
            ?.filter { it.isNotEmpty() } ?: emptyList()
        return EngineMove(uci, scoreCp, scoreMate, depth, pv, source, timeMs)
    }
}
