using System;
using XiangqiAssistant.Models;
using XiangqiAssistant.Engine;

namespace XiangqiAssistant.Tests
{
    /// <summary>
    /// BoardState 规则引擎单元测试（不依赖 GUI，可在 CI 跑）。
    /// 验证从 Swift 移植的正确性。
    /// </summary>
    public static class RuleTests
    {
        public static int RunAll()
        {
            int pass = 0, fail = 0;
            void Check(string name, bool ok)
            {
                if (ok) { pass++; Console.WriteLine($"  ✓ {name}"); }
                else { fail++; Console.WriteLine($"  ✗ {name} FAILED"); }
            }

            Console.WriteLine("=== 规则引擎单元测试 ===");

            // 1. 初始局面 FEN
            var init = BoardState.InitialPosition();
            var fen = init.ToFen();
            Console.WriteLine($"初始 FEN: {fen}");
            Check("初始局面合法", init.IsValid);
            Check("初始 FEN 前缀正确", fen.StartsWith("rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C5C1/9/RNBAKABNR w"));
            Check("红方先行", init.RedToMove);

            // 2. FEN 往返
            var parsed = BoardState.FromFen(fen);
            Check("FEN 往返一致", parsed != null && parsed.Equals(init));

            // 3. UCI 走法解析
            var mv = UciMove.Parse("h2e2");
            Check("h2e2 解析", mv.HasValue && mv.Value.Uci == "h2e2");
            // h2 = 红方右炮起点（col=7,row=7），e2 = 中路（col=4,row=7）
            Check("h2e2 from=(7,7)", mv.HasValue && mv.Value.From.Col == 7 && mv.Value.From.Row == 7);
            Check("h2e2 to=(4,7)", mv.HasValue && mv.Value.To.Col == 4 && mv.Value.To.Row == 7);

            // 4. 合法走法：炮二平五 (h2e2)
            Check("h2e2 合法", init.IsLegalMove(mv.Value, PieceSide.Red));

            // 5. 非法走法：帅直接飞出宫
            var badMv = UciMove.Parse("e0e5");
            Check("帅出宫非法", badMv.HasValue && !init.IsLegalMove(badMv.Value, PieceSide.Red));

            // 6. 马蹩腿
            // 初始局面马在 b9(0,9)/h9，b9的马腿是 c9(1,9)? 实际马在 (1,9) 和 (7,9)
            // (1,9)的马走 (1,9)->(2,7)：日字，但马腿在 (1,8) 是空的 -> 合法
            var knightMv = UciMove.Parse("b0c2"); // b0 = (1,9)? UCI b0: col=1,rank=0 -> row=9-0=9. c2: col=2,rank=2 -> row=7
            // 实际 b0c2: from=(1,9) to=(2,7)
            Check("b0c2 马走日合法", init.IsLegalMove(knightMv.Value, PieceSide.Red));

            // 7. 中文记谱：h2e2 -> 炮二平五
            var cn = ChineseNotation.Convert("h2e2", init);
            Console.WriteLine($"h2e2 中文记谱: {cn}");
            Check("h2e2 = 炮二平五", cn == "炮二平五");

            // 8. 走子后局面
            var after = init.Applying(mv.Value);
            Check("走子后原位空", !after[7, 7].HasValue);
            Check("走子后新位有炮", after[4, 7].HasValue && after[4, 7]!.Value.Kind == PieceKind.Cannon);

            // 9. 走法推断
            var inferred = init.InferredMove(after);
            Check("走法推断正确", inferred.HasValue && inferred.Value.Uci == "h2e2");

            // 10. 合法走法数量（初始局面红方约44种）
            var legalMoves = init.LegalMoves(PieceSide.Red);
            Console.WriteLine($"初始红方合法走法数: {legalMoves.Count}");
            Check("合法走法数>40", legalMoves.Count > 40);
            Check("合法走法数<50", legalMoves.Count < 50);

            // 11. 旋转180°——初始局面是对称的，旋转后红帅到黑方九宫、黑帅到红方九宫，
            //     IsValid 会因将帅位置错误而返回 false（这正是 CanonicalOrientation 矫正的依据）
            var rotated = init.Rotated180();
            Check("旋转后非法(将帅位置互换)", !rotated.IsValid);
            Check("旋转后红将在黑方九宫", rotated.KingPosition(PieceSide.Red)!.Value.Row <= 2);

            Console.WriteLine($"\n结果: {pass} 通过, {fail} 失败");
            return fail == 0 ? 0 : 1;
        }
    }
}
