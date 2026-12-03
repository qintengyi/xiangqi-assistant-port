using System;
using System.Text;
using XiangqiAssistant.Models;

namespace XiangqiAssistant.Engine
{
    /// <summary>
    /// UCI 着法 → 中文纵线记谱（炮二平五 等），GB/T 14085 标准。
    /// 从上游 ChineseNotation.swift 精确移植。
    /// </summary>
    public static class ChineseNotation
    {
        private static readonly string[] CnDigits =
            { "一", "二", "三", "四", "五", "六", "七", "八", "九" };

        public static string Convert(string uci, BoardState state)
        {
            var move = UciMove.Parse(uci);
            if (!move.HasValue) return uci;
            var piece = state[move.Value.From];
            if (!piece.HasValue) return uci;

            int fromCol = move.Value.From.Col, fromRow = move.Value.From.Row;
            int toCol = move.Value.To.Col, toRow = move.Value.To.Row;
            bool isRed = piece.Value.Side == PieceSide.Red;

            int fromColCn = isRed ? (9 - fromCol) : (fromCol + 1);
            int toColCn = isRed ? (9 - toCol) : (toCol + 1);

            string? prefix = DisambiguationPrefix(piece.Value, fromCol, fromRow, state, isRed);
            string pieceLabel = piece.Value.DisplayName;
            string subject = prefix ?? (pieceLabel + CnDigit(fromColCn));

            var (direction, dest) = MoveDescription(piece.Value, isRed, fromRow, toRow, toColCn);
            return subject + direction + dest;
        }

        private static (string dir, string dest) MoveDescription(
            Piece piece, bool isRed, int fromRow, int toRow, int toColCn)
        {
            if (fromRow == toRow)
                return ("平", CnDigit(toColCn));

            bool advancing = isRed ? (toRow < fromRow) : (toRow > fromRow);
            string dir = advancing ? "进" : "退";

            switch (piece.Kind)
            {
                case PieceKind.Knight:
                case PieceKind.Bishop:
                case PieceKind.Advisor:
                    return (dir, CnDigit(toColCn));
                default:
                    return (dir, CnDigit(Math.Abs(toRow - fromRow)));
            }
        }

        /// <summary>同列同兵种消歧（前/后/中）</summary>
        private static string? DisambiguationPrefix(
            Piece piece, int col, int row, BoardState state, bool isRed)
        {
            var rows = new System.Collections.Generic.List<int>();
            for (int r = 0; r < 10; r++)
            {
                var p = state[col, r];
                if (p.HasValue && p.Value == piece) rows.Add(r);
            }
            if (rows.Count < 2) return null;
            rows.Sort();
            string name = piece.DisplayName;

            if (rows.Count == 2)
            {
                if (isRed)
                    return row == rows[0] ? $"前{name}" : $"后{name}";
                return row == rows[1] ? $"前{name}" : $"后{name}";
            }
            if (rows.Count == 3)
            {
                if (isRed)
                {
                    if (row == rows[0]) return $"前{name}";
                    if (row == rows[2]) return $"后{name}";
                    return $"中{name}";
                }
                if (row == rows[2]) return $"前{name}";
                if (row == rows[0]) return $"后{name}";
                return $"中{name}";
            }
            return null;
        }

        public static string CnDigit(int n)
        {
            if (n < 1 || n > 9) return n.ToString();
            return CnDigits[n - 1];
        }
    }
}
