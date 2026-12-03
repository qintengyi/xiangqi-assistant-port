package com.xiangqi.assistant

import com.xiangqi.assistant.engine.ChineseNotation
import com.xiangqi.assistant.model.*
import org.junit.Assert.*
import org.junit.Test

/** 规则引擎单元测试（纯 JVM，不依赖 Android Framework） */
class RuleTest {

    @Test
    fun testInitialPosition() {
        val s = BoardState.initialPosition()
        assertTrue(s.isValid)
        assertTrue(s.redToMove)
        val fen = s.toFen()
        assertTrue(fen.startsWith("rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C5C1/9/RNBAKABNR w"))
    }

    @Test
    fun testFenRoundtrip() {
        val s = BoardState.initialPosition()
        val fen = s.toFen()
        val parsed = BoardState.fromFen(fen)
        assertNotNull(parsed)
        assertEquals(s, parsed)
    }

    @Test
    fun testUciParse() {
        val mv = UciMove.parse("h2e2")
        assertNotNull(mv)
        assertEquals("h2e2", mv!!.uci)
        assertEquals(7, mv.from.col)
        assertEquals(7, mv.from.row)
        assertEquals(4, mv.to.col)
        assertEquals(7, mv.to.row)
    }

    @Test
    fun testLegalMove() {
        val s = BoardState.initialPosition()
        val mv = UciMove.parse("h2e2")!!
        assertTrue(s.isLegalMove(mv, PieceSide.RED))
    }

    @Test
    fun testIllegalKingMove() {
        val s = BoardState.initialPosition()
        val mv = UciMove.parse("e0e5")!!
        assertFalse(s.isLegalMove(mv, PieceSide.RED))
    }

    @Test
    fun testKnightMove() {
        val s = BoardState.initialPosition()
        val mv = UciMove.parse("b0c2")!!
        assertTrue(s.isLegalMove(mv, PieceSide.RED))
    }

    @Test
    fun testChineseNotation() {
        val s = BoardState.initialPosition()
        val cn = ChineseNotation.convert("h2e2", s)
        assertEquals("炮二平五", cn)
    }

    @Test
    fun testApplyMove() {
        val s = BoardState.initialPosition()
        val mv = UciMove.parse("h2e2")!!
        val after = s.applying(mv)
        assertNull(after[7, 7])
        assertNotNull(after[4, 7])
        assertEquals(PieceKind.CANNON, after[4, 7]!!.kind)
    }

    @Test
    fun testInferredMove() {
        val s = BoardState.initialPosition()
        val mv = UciMove.parse("h2e2")!!
        val after = s.applying(mv)
        val inferred = s.inferredMove(after)
        assertNotNull(inferred)
        assertEquals("h2e2", inferred!!.uci)
    }

    @Test
    fun testLegalMovesCount() {
        val s = BoardState.initialPosition()
        val moves = s.legalMoves(PieceSide.RED)
        assertTrue(moves.size in 41..47)
    }

    @Test
    fun testRotated180() {
        val s = BoardState.initialPosition()
        val r = s.rotated180()
        assertFalse(r.isValid)  // 将帅位置互换 -> 非法
        val redKing = r.kingPosition(PieceSide.RED)!!
        assertTrue(redKing.row <= 2)  // 红帅到黑方九宫
    }
}
