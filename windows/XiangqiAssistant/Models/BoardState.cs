using System;
using System.Collections.Generic;
using System.Text;

namespace XiangqiAssistant.Models
{
    /// <summary>棋子方</summary>
    public enum PieceSide { Red, Black }

    /// <summary>棋子种类（KABNRCP对应帅仕相马车炮兵）</summary>
    public enum PieceKind { King, Advisor, Bishop, Knight, Rook, Cannon, Pawn }

    /// <summary>单个棋子</summary>
    public readonly struct Piece : IEquatable<Piece>
    {
        public readonly PieceKind Kind;
        public readonly PieceSide Side;

        public Piece(PieceKind kind, PieceSide side) { Kind = kind; Side = side; }

        public char Letter
        {
            get
            {
                return Kind switch
                {
                    PieceKind.King => 'K',
                    PieceKind.Advisor => 'A',
                    PieceKind.Bishop => 'B',
                    PieceKind.Knight => 'N',
                    PieceKind.Rook => 'R',
                    PieceKind.Cannon => 'C',
                    PieceKind.Pawn => 'P',
                    _ => '?'
                };
            }
        }

        /// <summary>中文显示名</summary>
        public string DisplayName =>
            (Kind, Side) switch
            {
                (PieceKind.King, PieceSide.Red) => "帅",
                (PieceKind.King, PieceSide.Black) => "将",
                (PieceKind.Advisor, PieceSide.Red) => "仕",
                (PieceKind.Advisor, PieceSide.Black) => "士",
                (PieceKind.Bishop, PieceSide.Red) => "相",
                (PieceKind.Bishop, PieceSide.Black) => "象",
                (PieceKind.Knight, _) => "马",
                (PieceKind.Rook, _) => "车",
                (PieceKind.Cannon, _) => "炮",
                (PieceKind.Pawn, PieceSide.Red) => "兵",
                (PieceKind.Pawn, PieceSide.Black) => "卒",
                _ => "?"
            };

        public bool Equals(Piece other) => Kind == other.Kind && Side == other.Side;
        public override bool Equals(object? obj) => obj is Piece p && Equals(p);
        public override int GetHashCode() => HashCode.Combine(Kind, Side);
        public static bool operator ==(Piece a, Piece b) => a.Equals(b);
        public static bool operator !=(Piece a, Piece b) => !a.Equals(b);
    }

    /// <summary>棋盘坐标：col 0-8 左→右，row 0-9 黑方底(top)→红方底(bottom)</summary>
    public readonly struct BoardPosition : IEquatable<BoardPosition>
    {
        public readonly int Col;
        public readonly int Row;

        public BoardPosition(int col, int row) { Col = col; Row = row; }

        public bool IsValid => Col >= 0 && Col <= 8 && Row >= 0 && Row <= 9;

        public bool Equals(BoardPosition other) => Col == other.Col && Row == other.Row;
        public override bool Equals(object? obj) => obj is BoardPosition p && Equals(p);
        public override int GetHashCode() => HashCode.Combine(Col, Row);
        public static bool operator ==(BoardPosition a, BoardPosition b) => a.Equals(b);
        public static bool operator !=(BoardPosition a, BoardPosition b) => !a.Equals(b);
        public override string ToString() => $"({Col},{Row})";
    }

    /// <summary>UCI 着法，如 h2e2</summary>
    public readonly struct UciMove : IEquatable<UciMove>
    {
        public readonly BoardPosition From;
        public readonly BoardPosition To;

        public UciMove(BoardPosition from, BoardPosition to) { From = from; To = to; }

        private static readonly char[] Files = "abcdefghi".ToCharArray();

        /// <summary>从 UCI 字符串解析（如 "h2e2"）</summary>
        public static UciMove? Parse(string uci)
        {
            if (string.IsNullOrWhiteSpace(uci)) return null;
            var t = uci.Trim().ToLowerInvariant();
            if (t.Length < 4) return null;
            int fc = t[0] - 'a', fr = t[1] - '0';
            int tc = t[2] - 'a', tr = t[3] - '0';
            if (fc < 0 || fc > 8 || tc < 0 || tc > 8 || fr < 0 || fr > 9 || tr < 0 || tr > 9)
                return null;
            // UCI rank 0 = 红方底线 = BoardState row 9
            return new UciMove(
                new BoardPosition(fc, 9 - fr),
                new BoardPosition(tc, 9 - tr));
        }

        public string Uci
        {
            get
            {
                if (!From.IsValid || !To.IsValid) return "";
                return $"{Files[From.Col]}{9 - From.Row}{Files[To.Col]}{9 - To.Row}";
            }
        }

        public bool Equals(UciMove other) => From == other.From && To == other.To;
        public override bool Equals(object? obj) => obj is UciMove m && Equals(m);
        public override int GetHashCode() => HashCode.Combine(From, To);
        public static bool operator ==(UciMove a, UciMove b) => a.Equals(b);
        public static bool operator !=(UciMove a, UciMove b) => !a.Equals(b);
        public override string ToString() => Uci;
    }

    /// <summary>
    /// 完整 9×10 棋盘状态。从上游 BoardState.swift 精确移植。
    /// row 0 = 黑方底线（屏显上方），row 9 = 红方底线（屏显下方）。
    /// </summary>
    public class BoardState : IEquatable<BoardState>
    {
        // grid[row][col]
        public Piece?[][] Grid { get; private set; }
        public bool RedToMove { get; set; }

        public BoardState()
        {
            Grid = new Piece?[10][];
            for (int r = 0; r < 10; r++) Grid[r] = new Piece?[9];
            RedToMove = true;
        }

        public Piece? this[int col, int row]
        {
            get => Grid[row][col];
            set => Grid[row][col] = value;
        }

        public Piece? this[BoardPosition pos]
        {
            get => Grid[pos.Row][pos.Col];
            set => Grid[pos.Row][pos.Col] = value;
        }

        public BoardState Clone()
        {
            var s = new BoardState { RedToMove = RedToMove };
            for (int r = 0; r < 10; r++)
                for (int c = 0; c < 9; c++)
                    s.Grid[r][c] = Grid[r][c];
            return s;
        }

        // ---- FEN ----

        /// <summary>转 FEN（chessdb/Pikafish 通用，行0黑底在前，走子方 w/b）</summary>
        public string ToFen()
        {
            var rows = new string[10];
            for (int r = 0; r < 10; r++)
            {
                var sb = new StringBuilder();
                int empty = 0;
                for (int c = 0; c < 9; c++)
                {
                    var p = Grid[r][c];
                    if (p.HasValue)
                    {
                        if (empty > 0) { sb.Append(empty); empty = 0; }
                        char letter = p.Value.Letter;
                        sb.Append(p.Value.Side == PieceSide.Red ? letter : char.ToLowerInvariant(letter));
                    }
                    else empty++;
                }
                if (empty > 0) sb.Append(empty);
                rows[r] = sb.ToString();
            }
            return string.Join("/", rows) + " " + (RedToMove ? "w" : "b") + " - - 0 1";
        }

        /// <summary>从 FEN 解析棋盘（只取布局+走子方）</summary>
        public static BoardState? FromFen(string fen)
        {
            if (string.IsNullOrWhiteSpace(fen)) return null;
            var parts = fen.Trim().Split(' ');
            if (parts.Length < 2) return null;
            var ranks = parts[0].Split('/');
            if (ranks.Length != 10) return null;
            var s = new BoardState();
            for (int r = 0; r < 10; r++)
            {
                int c = 0;
                foreach (var ch in ranks[r])
                {
                    if (char.IsDigit(ch))
                    {
                        c += ch - '0';
                    }
                    else
                    {
                        if (c > 8) return null;
                        var piece = PieceFromChar(ch);
                        if (piece == null) return null;
                        s.Grid[r][c] = piece;
                        c++;
                    }
                }
                if (c != 9) return null;
            }
            s.RedToMove = parts[1].Equals("w", StringComparison.OrdinalIgnoreCase);
            return s;
        }

        public static Piece? PieceFromChar(char ch)
        {
            bool red = char.IsUpper(ch);
            char u = char.ToUpperInvariant(ch);
            PieceKind kind = u switch
            {
                'K' => PieceKind.King,
                'A' => PieceKind.Advisor,
                'B' => PieceKind.Bishop,
                'N' => PieceKind.Knight,
                'R' => PieceKind.Rook,
                'C' => PieceKind.Cannon,
                'P' => PieceKind.Pawn,
                _ => throw new ArgumentException($"unknown piece '{ch}'")
            };
            return new Piece(kind, red ? PieceSide.Red : PieceSide.Black);
        }

        // ---- 初始局面 ----

        public static BoardState InitialPosition()
        {
            var s = new BoardState();
            var backRank = new (int col, PieceKind kind)[] {
                (0, PieceKind.Rook), (1, PieceKind.Knight), (2, PieceKind.Bishop),
                (3, PieceKind.Advisor), (4, PieceKind.King),
                (5, PieceKind.Advisor), (6, PieceKind.Bishop),
                (7, PieceKind.Knight), (8, PieceKind.Rook)
            };
            foreach (var (col, kind) in backRank)
            {
                s[col, 0] = new Piece(kind, PieceSide.Black);
                s[col, 9] = new Piece(kind, PieceSide.Red);
            }
            s[1, 2] = new Piece(PieceKind.Cannon, PieceSide.Black);
            s[7, 2] = new Piece(PieceKind.Cannon, PieceSide.Black);
            s[1, 7] = new Piece(PieceKind.Cannon, PieceSide.Red);
            s[7, 7] = new Piece(PieceKind.Cannon, PieceSide.Red);
            foreach (var col in new[] { 0, 2, 4, 6, 8 })
            {
                s[col, 3] = new Piece(PieceKind.Pawn, PieceSide.Black);
                s[col, 6] = new Piece(PieceKind.Pawn, PieceSide.Red);
            }
            return s;
        }

        // ---- helpers ----

        public int PieceCount
        {
            get
            {
                int n = 0;
                for (int r = 0; r < 10; r++)
                    for (int c = 0; c < 9; c++)
                        if (Grid[r][c].HasValue) n++;
                return n;
            }
        }

        /// <summary>仅比较棋盘布局（不含走子方）</summary>
        public bool SameLayout(BoardState other)
        {
            for (int r = 0; r < 10; r++)
                for (int c = 0; c < 9; c++)
                    if (!PieceEquals(Grid[r][c], other.Grid[r][c])) return false;
            return true;
        }

        private static bool PieceEquals(Piece? a, Piece? b)
        {
            if (a.HasValue != b.HasValue) return false;
            if (!a.HasValue) return true;
            return a.Value.Equals(b.Value);
        }

        public bool Equals(BoardState? other)
        {
            if (other is null) return false;
            if (!SameLayout(other)) return false;
            return RedToMove == other.RedToMove;
        }
        public override bool Equals(object? obj) => obj is BoardState s && Equals(s);
        public override int GetHashCode()
        {
            int h = RedToMove.GetHashCode();
            for (int r = 0; r < 10; r++)
                for (int c = 0; c < 9; c++)
                    if (Grid[r][c].HasValue) h = HashCode.Combine(h, Grid[r][c]);
            return h;
        }

        /// <summary>整体旋转180°（屏显方向矫正）</summary>
        public BoardState Rotated180()
        {
            var r = new BoardState { RedToMove = RedToMove };
            for (int row = 0; row < 10; row++)
                for (int col = 0; col < 9; col++)
                    r[8 - col, 9 - row] = Grid[row][col];
            return r;
        }

        /// <summary>方向规范化：若自身非法，尝试180°旋转后是否合法</summary>
        public (BoardState state, bool wasReversed) CanonicalOrientation()
        {
            if (IsValid) return (this, false);
            var rotated = Rotated180();
            if (rotated.IsValid) return (rotated, true);
            return (this, false);
        }

        // ---- 合法性校验 ----

        /// <summary>
        /// 完整合法性：双方各1将、将帅在九宫、各兵种不超上限。
        /// </summary>
        public bool IsValid
        {
            get
            {
                int redKings = 0, blackKings = 0;
                var counts = new Dictionary<PieceSide, Dictionary<PieceKind, int>>();
                for (int r = 0; r < 10; r++)
                    for (int c = 0; c < 9; c++)
                    {
                        var p = Grid[r][c];
                        if (!p.HasValue) continue;
                        var side = p.Value.Side;
                        var kind = p.Value.Kind;
                        if (!counts.TryGetValue(side, out var m))
                        { m = new(); counts[side] = m; }
                        m.TryGetValue(kind, out int cnt); m[kind] = cnt + 1;

                        if (kind == PieceKind.King)
                        {
                            if (side == PieceSide.Red)
                            {
                                redKings++;
                                if (r < 7 || r > 9 || c < 3 || c > 5) return false;
                            }
                            else
                            {
                                blackKings++;
                                if (r < 0 || r > 2 || c < 3 || c > 5) return false;
                            }
                        }
                    }
                if (redKings != 1 || blackKings != 1) return false;

                var limits = new Dictionary<PieceKind, int>
                {
                    [PieceKind.King] = 1, [PieceKind.Advisor] = 2,
                    [PieceKind.Bishop] = 2, [PieceKind.Knight] = 2,
                    [PieceKind.Rook] = 2, [PieceKind.Cannon] = 2, [PieceKind.Pawn] = 5
                };
                foreach (PieceSide side in new[] { PieceSide.Red, PieceSide.Black })
                {
                    if (!counts.TryGetValue(side, out var m)) continue;
                    foreach (var (kind, limit) in limits)
                        if (m.TryGetValue(kind, out int n) && n > limit) return false;
                }
                return true;
            }
        }

        // ---- 走法推断 ----

        /// <summary>推断从 self 到 next 的单步走法（结构层面，不含合法性）</summary>
        public UciMove? InferredMove(BoardState next)
        {
            var removed = new List<(BoardPosition pos, Piece piece)>();
            var added = new List<(BoardPosition pos, Piece piece)>();
            for (int r = 0; r < 10; r++)
                for (int c = 0; c < 9; c++)
                {
                    var pos = new BoardPosition(c, r);
                    var before = Grid[r][c];
                    var after = next.Grid[r][c];
                    if (PieceEquals(before, after)) continue;
                    if (before.HasValue) removed.Add((pos, before.Value));
                    if (after.HasValue) added.Add((pos, after.Value));
                }
            if (added.Count != 1) return null;
            var arrival = added[0];
            var matching = removed.FindAll(x => x.piece == arrival.piece && x.pos != arrival.pos);
            if (matching.Count != 1) return null;
            var departure = matching[0];
            if (!PieceEquals(Grid[departure.pos.Row][departure.pos.Col], arrival.piece)) return null;
            if (next.Grid[departure.pos.Row][departure.pos.Col].HasValue) return null;
            if (!PieceEquals(next.Grid[arrival.pos.Row][arrival.pos.Col], arrival.piece)) return null;

            var captured = Grid[arrival.pos.Row][arrival.pos.Col];
            if (captured.HasValue)
            {
                if (captured.Value.Side == arrival.piece.Side) return null;
                if (removed.Count != 2) return null;
                bool foundCap = removed.Exists(x => x.pos == arrival.pos && x.piece == captured.Value);
                if (!foundCap) return null;
            }
            else if (removed.Count != 1) return null;

            return new UciMove(departure.pos, arrival.pos);
        }

        public bool IsPlausibleSingleMove(BoardState next) => InferredMove(next).HasValue;

        public bool IsPlausibleSingleMove(BoardState next, PieceSide movingSide)
        {
            var mv = InferredMove(next);
            if (!mv.HasValue) return false;
            var piece = this[mv.Value.From];
            return piece.HasValue && piece.Value.Side == movingSide;
        }

        public bool IsLegalTransition(BoardState next, PieceSide movingSide)
        {
            var mv = InferredMove(next);
            if (!mv.HasValue) return false;
            return IsLegalMove(mv.Value, movingSide);
        }

        // ---- 走法生成 ----

        public BoardState Applying(UciMove move)
        {
            var next = Clone();
            next[move.To] = next[move.From];
            next[move.From] = null;
            return next;
        }

        public List<UciMove> LegalMoves(PieceSide side)
        {
            var moves = new List<UciMove>();
            for (int fr = 0; fr < 10; fr++)
                for (int fc = 0; fc < 9; fc++)
                {
                    var from = new BoardPosition(fc, fr);
                    var p = Grid[fr][fc];
                    if (!p.HasValue || p.Value.Side != side) continue;
                    for (int tr = 0; tr < 10; tr++)
                        for (int tc = 0; tc < 9; tc++)
                        {
                            var mv = new UciMove(from, new BoardPosition(tc, tr));
                            if (IsLegalMove(mv, side)) moves.Add(mv);
                        }
                }
            return moves;
        }

        /// <summary>完整合法走法校验（含将军/自杀将）</summary>
        public bool IsLegalMove(UciMove move, PieceSide side)
        {
            if (!move.From.IsValid || !move.To.IsValid || move.From == move.To) return false;
            var p = this[move.From];
            if (!p.HasValue || p.Value.Side != side) return false;
            var dest = this[move.To];
            if (dest.HasValue && dest.Value.Side == side) return false;
            if (!CanPieceMove(p.Value, move.From, move.To)) return false;
            var after = Clone();
            after[move.To] = p;
            after[move.From] = null;
            return !after.IsKingInCheck(side);
        }

        private bool CanPieceMove(Piece piece, BoardPosition from, BoardPosition to)
        {
            int dc = to.Col - from.Col, dr = to.Row - from.Row;
            int ac = Math.Abs(dc), ar = Math.Abs(dr);
            switch (piece.Kind)
            {
                case PieceKind.King:
                    if (ac + ar == 1) return IsInsidePalace(to, piece.Side);
                    // 飞将
                    return from.Col == to.Col
                        && this[to].HasValue && this[to]!.Value.Kind == PieceKind.King
                        && this[to]!.Value.Side != piece.Side
                        && ClearPath(from, to);
                case PieceKind.Advisor:
                    return ac == 1 && ar == 1 && IsInsidePalace(to, piece.Side);
                case PieceKind.Bishop:
                    if (ac != 2 || ar != 2 || !StaysOnOwnSide(to, piece.Side)) return false;
                    var eye = new BoardPosition(from.Col + dc / 2, from.Row + dr / 2);
                    return !this[eye].HasValue;
                case PieceKind.Knight:
                    if (!((ac == 1 && ar == 2) || (ac == 2 && ar == 1))) return false;
                    BoardPosition leg = ar == 2
                        ? new BoardPosition(from.Col, from.Row + dr / 2)
                        : new BoardPosition(from.Col + dc / 2, from.Row);
                    return !this[leg].HasValue;
                case PieceKind.Rook:
                    return (from.Col == to.Col || from.Row == to.Row) && ClearPath(from, to);
                case PieceKind.Cannon:
                    if (from.Col != to.Col && from.Row != to.Row) return false;
                    int blockers = BlockingPieceCount(from, to);
                    return !this[to].HasValue ? blockers == 0 : blockers == 1;
                case PieceKind.Pawn:
                    int forward = piece.Side == PieceSide.Red ? -1 : 1;
                    if (dr == forward && dc == 0) return true;
                    return HasCrossedRiver(from, piece.Side) && dr == 0 && ac == 1;
                default: return false;
            }
        }

        private bool IsKingInCheck(PieceSide side)
        {
            var kp = KingPosition(side);
            if (!kp.HasValue) return true;
            var opp = side == PieceSide.Red ? PieceSide.Black : PieceSide.Red;
            for (int r = 0; r < 10; r++)
                for (int c = 0; c < 9; c++)
                {
                    var p = Grid[r][c];
                    if (!p.HasValue || p.Value.Side != opp) continue;
                    if (CanPieceMove(p.Value, new BoardPosition(c, r), kp.Value)) return true;
                }
            return false;
        }

        public BoardPosition? KingPosition(PieceSide side)
        {
            var target = new Piece(PieceKind.King, side);
            for (int r = 0; r < 10; r++)
                for (int c = 0; c < 9; c++)
                    if (Grid[r][c].HasValue && Grid[r][c]!.Value == target)
                        return new BoardPosition(c, r);
            return null;
        }

        private static bool IsInsidePalace(BoardPosition pos, PieceSide side)
        {
            if (pos.Col < 3 || pos.Col > 5) return false;
            return side == PieceSide.Red ? (pos.Row >= 7 && pos.Row <= 9) : (pos.Row >= 0 && pos.Row <= 2);
        }

        private static bool StaysOnOwnSide(BoardPosition pos, PieceSide side)
            => side == PieceSide.Red ? pos.Row >= 5 : pos.Row <= 4;

        private static bool HasCrossedRiver(BoardPosition pos, PieceSide side)
            => side == PieceSide.Red ? pos.Row <= 4 : pos.Row >= 5;

        private bool ClearPath(BoardPosition from, BoardPosition to)
            => BlockingPieceCount(from, to) == 0;

        private int BlockingPieceCount(BoardPosition from, BoardPosition to)
        {
            int cs = Math.Sign(to.Col - from.Col);
            int rs = Math.Sign(to.Row - from.Row);
            int c = from.Col + cs, r = from.Row + rs;
            int count = 0;
            while (c != to.Col || r != to.Row)
            {
                if (Grid[r][c].HasValue) count++;
                c += cs; r += rs;
            }
            return count;
        }

        /// <summary>根据上一局面推断当前该谁走</summary>
        public PieceSide? InferredSideToMove(BoardState previous)
        {
            var mv = previous.InferredMove(this);
            if (!mv.HasValue) return null;
            var moved = previous[mv.Value.From];
            if (!moved.HasValue) return null;
            return moved.Value.Side == PieceSide.Red ? PieceSide.Black : PieceSide.Red;
        }

        /// <summary>时序共识：从多次观测投票出最稳的棋盘</summary>
        public static BoardState? TemporalConsensus(IList<BoardState> observations, double minimumAgreement = 0.67)
        {
            if (observations.Count == 0) return null;
            int required = Math.Max(1, (int)Math.Ceiling(observations.Count * minimumAgreement));
            var consensus = new BoardState { RedToMove = observations[^1].RedToMove };
            for (int r = 0; r < 10; r++)
                for (int c = 0; c < 9; c++)
                {
                    var votes = new Dictionary<string, int>();
                    foreach (var obs in observations)
                    {
                        var p = obs.Grid[r][c];
                        string key = p.HasValue ? $"{p.Value.Side}:{p.Value.Kind}" : ".";
                        votes.TryGetValue(key, out int n); votes[key] = n + 1;
                    }
                    string? winner = null; int max = 0;
                    foreach (var kv in votes) if (kv.Value > max) { max = kv.Value; winner = kv.Key; }
                    if (winner == null || max < required) return null;
                    if (winner != ".")
                    {
                        var parts = winner.Split(':');
                        var side = Enum.Parse<PieceSide>(parts[0]);
                        var kind = Enum.Parse<PieceKind>(parts[1]);
                        consensus[c, r] = new Piece(kind, side);
                    }
                }
            return consensus.IsValid ? consensus : null;
        }

        /// <summary>统计与 other 的棋子差异格数</summary>
        public int LayoutMismatchCount(BoardState other)
        {
            int count = 0;
            for (int r = 0; r < 10; r++)
                for (int c = 0; c < 9; c++)
                    if (!PieceEquals(Grid[r][c], other.Grid[r][c])) count++;
            return count;
        }
    }
}
