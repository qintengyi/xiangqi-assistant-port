package com.xiangqi.assistant.model

/** 棋子方 */
enum class PieceSide { RED, BLACK }

/** 棋子种类 */
enum class PieceKind {
    KING, ADVISOR, BISHOP, KNIGHT, ROOK, CANNON, PAWN;

    val letter: Char get() = when (this) {
        KING -> 'K'; ADVISOR -> 'A'; BISHOP -> 'B'; KNIGHT -> 'N'
        ROOK -> 'R'; CANNON -> 'C'; PAWN -> 'P'
    }

    fun displayName(side: PieceSide): String = when (this to side) {
        KING to PieceSide.RED -> "帅"; KING to PieceSide.BLACK -> "将"
        ADVISOR to PieceSide.RED -> "仕"; ADVISOR to PieceSide.BLACK -> "士"
        BISHOP to PieceSide.RED -> "相"; BISHOP to PieceSide.BLACK -> "象"
        KNIGHT to PieceSide.RED, KNIGHT to PieceSide.BLACK -> "马"
        ROOK to PieceSide.RED, ROOK to PieceSide.BLACK -> "车"
        CANNON to PieceSide.RED, CANNON to PieceSide.BLACK -> "炮"
        PAWN to PieceSide.RED -> "兵"; PAWN to PieceSide.BLACK -> "卒"
        else -> "?"
    }
}

/** 棋子 */
data class Piece(val kind: PieceKind, val side: PieceSide) {
    val letter: Char
        get() = if (side == PieceSide.RED) kind.letter else kind.letter.lowercaseChar()
}

/** 棋盘坐标：col 0-8，row 0-9(黑方底=top) */
data class BoardPosition(val col: Int, val row: Int) {
    val isValid: Boolean get() = col in 0..8 && row in 0..9
}

/** UCI 着法 */
data class UciMove(val from: BoardPosition, val to: BoardPosition) {
    val uci: String
        get() {
            if (!from.isValid || !to.isValid) return ""
            val files = "abcdefghi"
            return "${files[from.col]}${9 - from.row}${files[to.col]}${9 - to.row}"
        }

    companion object {
        fun parse(uci: String): UciMove? {
            val t = uci.trim().lowercase()
            if (t.length < 4) return null
            val fc = t[0] - 'a'
            val fr = t[1] - '0'
            val tc = t[2] - 'a'
            val tr = t[3] - '0'
            if (fc !in 0..8 || tc !in 0..8 || fr !in 0..9 || tr !in 0..9) return null
            return UciMove(BoardPosition(fc, 9 - fr), BoardPosition(tc, 9 - tr))
        }
    }
}

/**
 * 完整 9×10 棋盘状态。从上游 BoardState.swift 移植。
 * row 0 = 黑方底线（屏显上方），row 9 = 红方底线（屏显下方）。
 */
class BoardState(
    val grid: Array<Array<Piece?>> = Array(10) { Array(9) { null } },
    var redToMove: Boolean = true
) {
    operator fun get(col: Int, row: Int): Piece? = grid[row][col]
    operator fun set(col: Int, row: Int, value: Piece?) { grid[row][col] = value }
    operator fun get(pos: BoardPosition): Piece? = grid[pos.row][pos.col]
    operator fun set(pos: BoardPosition, value: Piece?) { grid[pos.row][pos.col] = value }

    fun clone(): BoardState {
        val g = Array(10) { r -> Array(9) { c -> grid[r][c] } }
        return BoardState(g, redToMove)
    }

    // ---- FEN ----
    fun toFen(): String {
        val rows = (0 until 10).joinToString("/") { r ->
            buildString {
                var empty = 0
                for (c in 0 until 9) {
                    val p = grid[r][c]
                    if (p != null) {
                        if (empty > 0) { append(empty); empty = 0 }
                        append(p.letter)
                    } else empty++
                }
                if (empty > 0) append(empty)
            }
        }
        return "$rows ${if (redToMove) "w" else "b"} - - 0 1"
    }

    companion object {
        fun fromFen(fen: String): BoardState? {
            val parts = fen.trim().split(" ")
            if (parts.size < 2) return null
            val ranks = parts[0].split("/")
            if (ranks.size != 10) return null
            val s = BoardState()
            for (r in 0 until 10) {
                var c = 0
                for (ch in ranks[r]) {
                    if (ch.isDigit()) c += ch.digitToInt()
                    else {
                        if (c > 8) return null
                        val p = pieceFromChar(ch) ?: return null
                        s[c, r] = p
                        c++
                    }
                }
                if (c != 9) return null
            }
            s.redToMove = parts[1].equals("w", ignoreCase = true)
            return s
        }

        fun pieceFromChar(ch: Char): Piece? {
            val red = ch.isUpperCase()
            val u = ch.uppercaseChar()
            val kind = when (u) {
                'K' -> PieceKind.KING; 'A' -> PieceKind.ADVISOR; 'B' -> PieceKind.BISHOP
                'N' -> PieceKind.KNIGHT; 'R' -> PieceKind.ROOK; 'C' -> PieceKind.CANNON
                'P' -> PieceKind.PAWN; else -> return null
            }
            return Piece(kind, if (red) PieceSide.RED else PieceSide.BLACK)
        }

        fun initialPosition(): BoardState {
            val s = BoardState()
            val back = listOf(
                PieceKind.ROOK, PieceKind.KNIGHT, PieceKind.BISHOP, PieceKind.ADVISOR,
                PieceKind.KING, PieceKind.ADVISOR, PieceKind.BISHOP,
                PieceKind.KNIGHT, PieceKind.ROOK
            )
            for (c in 0 until 9) {
                s[c, 0] = Piece(back[c], PieceSide.BLACK)
                s[c, 9] = Piece(back[c], PieceSide.RED)
            }
            s[1, 2] = Piece(PieceKind.CANNON, PieceSide.BLACK)
            s[7, 2] = Piece(PieceKind.CANNON, PieceSide.BLACK)
            s[1, 7] = Piece(PieceKind.CANNON, PieceSide.RED)
            s[7, 7] = Piece(PieceKind.CANNON, PieceSide.RED)
            for (c in intArrayOf(0, 2, 4, 6, 8)) {
                s[c, 3] = Piece(PieceKind.PAWN, PieceSide.BLACK)
                s[c, 6] = Piece(PieceKind.PAWN, PieceSide.RED)
            }
            return s
        }
    }

    val pieceCount: Int get() = grid.sumOf { row -> row.count { it != null } }

    fun sameLayout(other: BoardState): Boolean {
        for (r in 0 until 10) for (c in 0 until 9)
            if (grid[r][c] != other.grid[r][c]) return false
        return true
    }

    override fun equals(other: Any?): Boolean {
        if (other !is BoardState) return false
        if (!sameLayout(other)) return false
        return redToMove == other.redToMove
    }

    override fun hashCode(): Int {
        var h = redToMove.hashCode()
        for (r in 0 until 10) for (c in 0 until 9)
            h = h * 31 + (grid[r][c]?.hashCode() ?: 0)
        return h
    }

    fun rotated180(): BoardState {
        val r = BoardState(redToMove = redToMove)
        for (row in 0 until 10) for (col in 0 until 9)
            r[8 - col, 9 - row] = grid[row][col]
        return r
    }

    fun canonicalOrientation(): Pair<BoardState, Boolean> {
        if (isValid) return this to false
        val rotated = rotated180()
        if (rotated.isValid) return rotated to true
        return this to false
    }

    val isValid: Boolean
        get() {
            var redKings = 0; var blackKings = 0
            val counts = HashMap<Pair<PieceSide, PieceKind>, Int>()
            for (r in 0 until 10) for (c in 0 until 9) {
                val p = grid[r][c] ?: continue
                val key = p.side to p.kind
                counts[key] = (counts[key] ?: 0) + 1
                if (p.kind == PieceKind.KING) {
                    if (p.side == PieceSide.RED) {
                        redKings++
                        if (r !in 7..9 || c !in 3..5) return false
                    } else {
                        blackKings++
                        if (r !in 0..2 || c !in 3..5) return false
                    }
                }
            }
            if (redKings != 1 || blackKings != 1) return false
            val limits = mapOf(
                PieceKind.KING to 1, PieceKind.ADVISOR to 2, PieceKind.BISHOP to 2,
                PieceKind.KNIGHT to 2, PieceKind.ROOK to 2, PieceKind.CANNON to 2, PieceKind.PAWN to 5
            )
            for (side in listOf(PieceSide.RED, PieceSide.BLACK)) {
                for ((kind, limit) in limits) {
                    val n = counts[side to kind] ?: 0
                    if (n > limit) return false
                }
            }
            return true
        }

    fun inferredMove(next: BoardState): UciMove? {
        val removed = mutableListOf<Pair<BoardPosition, Piece>>()
        val added = mutableListOf<Pair<BoardPosition, Piece>>()
        for (r in 0 until 10) for (c in 0 until 9) {
            val pos = BoardPosition(c, r)
            val before = grid[r][c]
            val after = next.grid[r][c]
            if (before == after) continue
            if (before != null) removed.add(pos to before)
            if (after != null) added.add(pos to after)
        }
        if (added.size != 1) return null
        val arrival = added[0]
        val matching = removed.filter { it.second == arrival.second && it.first != arrival.first }
        if (matching.size != 1) return null
        val departure = matching[0]
        if (grid[departure.first.row][departure.first.col] != arrival.second) return null
        if (next.grid[departure.first.row][departure.first.col] != null) return null
        if (next.grid[arrival.first.row][arrival.first.col] != arrival.second) return null
        val captured = grid[arrival.first.row][arrival.first.col]
        if (captured != null) {
            if (captured.side == arrival.second.side) return null
            if (removed.size != 2) return null
            if (!removed.any { it.first == arrival.first && it.second == captured }) return null
        } else if (removed.size != 1) return null
        return UciMove(departure.first, arrival.first)
    }

    fun applying(move: UciMove): BoardState {
        val next = clone()
        next[move.to] = next[move.from]
        next[move.from] = null
        return next
    }

    fun legalMoves(side: PieceSide): List<UciMove> {
        val moves = mutableListOf<UciMove>()
        for (fr in 0 until 10) for (fc in 0 until 9) {
            val from = BoardPosition(fc, fr)
            val p = grid[fr][fc] ?: continue
            if (p.side != side) continue
            for (tr in 0 until 10) for (tc in 0 until 9) {
                val mv = UciMove(from, BoardPosition(tc, tr))
                if (isLegalMove(mv, side)) moves.add(mv)
            }
        }
        return moves
    }

    fun isLegalMove(move: UciMove, side: PieceSide): Boolean {
        if (!move.from.isValid || !move.to.isValid || move.from == move.to) return false
        val p = this[move.from] ?: return false
        if (p.side != side) return false
        val dest = this[move.to]
        if (dest != null && dest.side == side) return false
        if (!canPieceMove(p, move.from, move.to)) return false
        val after = clone()
        after[move.to] = p
        after[move.from] = null
        return !after.isKingInCheck(side)
    }

    private fun canPieceMove(piece: Piece, from: BoardPosition, to: BoardPosition): Boolean {
        val dc = to.col - from.col; val dr = to.row - from.row
        val ac = kotlin.math.abs(dc); val ar = kotlin.math.abs(dr)
        return when (piece.kind) {
            PieceKind.KING -> {
                if (ac + ar == 1) isInsidePalace(to, piece.side)
                else from.col == to.col && this[to]?.kind == PieceKind.KING
                    && this[to]?.side != piece.side && clearPath(from, to)
            }
            PieceKind.ADVISOR -> ac == 1 && ar == 1 && isInsidePalace(to, piece.side)
            PieceKind.BISHOP -> {
                if (ac != 2 || ar != 2 || !staysOnOwnSide(to, piece.side)) false
                else this[BoardPosition(from.col + dc / 2, from.row + dr / 2)] == null
            }
            PieceKind.KNIGHT -> {
                if (!((ac == 1 && ar == 2) || (ac == 2 && ar == 1))) false
                else {
                    val leg = if (ar == 2) BoardPosition(from.col, from.row + dr / 2)
                    else BoardPosition(from.col + dc / 2, from.row)
                    this[leg] == null
                }
            }
            PieceKind.ROOK -> (from.col == to.col || from.row == to.row) && clearPath(from, to)
            PieceKind.CANNON -> {
                if (from.col != to.col && from.row != to.row) false
                else {
                    val blockers = blockingPieceCount(from, to)
                    if (this[to] == null) blockers == 0 else blockers == 1
                }
            }
            PieceKind.PAWN -> {
                val forward = if (piece.side == PieceSide.RED) -1 else 1
                if (dr == forward && dc == 0) true
                else hasCrossedRiver(from, piece.side) && dr == 0 && ac == 1
            }
        }
    }

    private fun isKingInCheck(side: PieceSide): Boolean {
        val kp = kingPosition(side) ?: return true
        val opp = if (side == PieceSide.RED) PieceSide.BLACK else PieceSide.RED
        for (r in 0 until 10) for (c in 0 until 9) {
            val p = grid[r][c] ?: continue
            if (p.side != opp) continue
            if (canPieceMove(p, BoardPosition(c, r), kp)) return true
        }
        return false
    }

    fun kingPosition(side: PieceSide): BoardPosition? {
        val target = Piece(PieceKind.KING, side)
        for (r in 0 until 10) for (c in 0 until 9)
            if (grid[r][c] == target) return BoardPosition(c, r)
        return null
    }

    private fun isInsidePalace(pos: BoardPosition, side: PieceSide): Boolean =
        pos.col in 3..5 && (if (side == PieceSide.RED) pos.row in 7..9 else pos.row in 0..2)

    private fun staysOnOwnSide(pos: BoardPosition, side: PieceSide): Boolean =
        if (side == PieceSide.RED) pos.row >= 5 else pos.row <= 4

    private fun hasCrossedRiver(pos: BoardPosition, side: PieceSide): Boolean =
        if (side == PieceSide.RED) pos.row <= 4 else pos.row >= 5

    private fun clearPath(from: BoardPosition, to: BoardPosition): Boolean =
        blockingPieceCount(from, to) == 0

    private fun blockingPieceCount(from: BoardPosition, to: BoardPosition): Int {
        val cs = (to.col - from.col).compareTo(0)
        val rs = (to.row - from.row).compareTo(0)
        var c = from.col + cs; var r = from.row + rs
        var count = 0
        while (c != to.col || r != to.row) {
            if (grid[r][c] != null) count++
            c += cs; r += rs
        }
        return count
    }

    fun layoutMismatchCount(other: BoardState): Int {
        var count = 0
        for (r in 0 until 10) for (c in 0 until 9)
            if (grid[r][c] != other.grid[r][c]) count++
        return count
    }
}
