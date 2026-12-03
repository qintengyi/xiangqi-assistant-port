using System;
using System.Drawing;
using System.Drawing.Imaging;
using System.IO;
using System.Linq;
using Microsoft.ML.OnnxRuntime;
using Microsoft.ML.OnnxRuntime.Tensors;
using XiangqiAssistant.Models;

namespace XiangqiAssistant.Recognition
{
    /// <summary>识别结果</summary>
    public class RecognitionResult
    {
        public BoardState BoardState { get; set; } = new();
        public RectangleF BoardRect { get; set; } // 归一化 0-1
        public double Confidence { get; set; }
        public bool IsValid { get; set; }
        public bool WasReversed { get; set; }
    }

    /// <summary>
    /// pose.onnx 四角定位器（从 TheOnePoseRecognizer.swift 移植）。
    /// 输入 1×3×256×256，mean=[123.675,116.28,103.53] std=[58.395,57.12,57.375]，CHW RGB float32。
    /// 输出 simcc_x / simcc_y 各 4×512，argmax 得4点坐标(/2)，取包围盒+6% padding。
    /// </summary>
    public class PoseRecognizer : IDisposable
    {
        private readonly InferenceSession _session;
        private static readonly float[] Mean = { 123.675f, 116.28f, 103.53f };
        private static readonly float[] Std = { 58.395f, 57.12f, 57.375f };

        public PoseRecognizer(string modelPath)
        {
            var opts = new SessionOptions { GraphOptimizationLevel = GraphOptimizationLevel.ORT_ENABLE_ALL };
            opts.InterOpNumThreads = 2;
            _session = new InferenceSession(modelPath, opts);
        }

        /// <summary>返回归一化的棋盘矩形（0-1），失败返回 null</summary>
        public RectangleF? DetectBoardRect(Bitmap fullImage)
        {
            const int W = 256, H = 256;
            using var resized = new Bitmap(W, H);
            using (var g = Graphics.FromImage(resized))
            {
                g.InterpolationMode = System.Drawing.Drawing2D.InterpolationMode.HighQualityBilinear;
                g.DrawImage(fullImage, 0, 0, W, H);
            }
            var input = Preprocess(resized, W, H);

            var inputs = new[] { NamedOnnxValue.CreateFromTensor("input", input) };
            using var results = _session.Run(inputs);
            var xOut = results.First(r => r.Name == "simcc_x").AsTensor<float>();
            var yOut = results.First(r => r.Name == "simcc_y").AsTensor<float>();

            // xOut shape: [1,4,512], yOut shape: [1,4,512]
            var points = new PointF[4];
            double totalConf = 0;
            for (int i = 0; i < 4; i++)
            {
                int xBest = 0; float xMax = float.MinValue;
                int yBest = 0; float yMax = float.MinValue;
                for (int j = 0; j < 512; j++)
                {
                    float xv = xOut[0, i, j];
                    float yv = yOut[0, i, j];
                    if (xv > xMax) { xMax = xv; xBest = j; }
                    if (yv > yMax) { yMax = yv; yBest = j; }
                }
                points[i] = new PointF(xBest / 2f, yBest / 2f);
                totalConf += Math.Sqrt(Math.Max(0, xMax * yMax));
            }
            if (totalConf / 4.0 <= 0.15) return null;

            float minX = points.Min(p => p.X) / 256f * fullImage.Width;
            float maxX = points.Max(p => p.X) / 256f * fullImage.Width;
            float minY = points.Min(p => p.Y) / 256f * fullImage.Height;
            float maxY = points.Max(p => p.Y) / 256f * fullImage.Height;
            float padX = (maxX - minX) * 0.06f;
            float padY = (maxY - minY) * 0.06f;
            float x = Math.Max(0, minX - padX);
            float y = Math.Max(0, minY - padY);
            float w = Math.Min(fullImage.Width, maxX + padX) - x;
            float h = Math.Min(fullImage.Height, maxY + padY) - y;

            float aspect = w / Math.Max(h, 0.001f);
            if (aspect <= 0.65f || aspect >= 1.15f) return null;

            return new RectangleF(x / fullImage.Width, y / fullImage.Height,
                w / fullImage.Width, h / fullImage.Height);
        }

        private static DenseTensor<float> Preprocess(Bitmap bmp, int w, int h)
        {
            // CHW, RGB, (px - mean) / std
            var tensor = new DenseTensor<float>(new[] { 1, 3, h, w });
            var data = bmp.LockBits(new Rectangle(0, 0, w, h), ImageLockMode.ReadOnly, PixelFormat.Format24bppRgb);
            try
            {
                var rowBytes = new byte[data.Stride];
                for (int y = 0; y < h; y++)
                {
                    System.Runtime.InteropServices.Marshal.Copy(data.Scan0 + y * data.Stride, rowBytes, 0, data.Stride);
                    for (int x = 0; x < w; x++)
                    {
                        // Format24bppRgb: BGR
                        byte b = rowBytes[x * 3], g = rowBytes[x * 3 + 1], r = rowBytes[x * 3 + 2];
                        tensor[0, 0, y, x] = (r - Mean[0]) / Std[0];
                        tensor[0, 1, y, x] = (g - Mean[1]) / Std[1];
                        tensor[0, 2, y, x] = (b - Mean[2]) / Std[2];
                    }
                }
            }
            finally { bmp.UnlockBits(data); }
            return tensor;
        }

        public void Dispose() => _session.Dispose();
    }

    /// <summary>
    /// layout_recognition.onnx 整盘识别器（从 TheOneLayoutRecognizer.swift 移植）。
    /// 输入 1×3×280×315（注意 height=280, width=315），输出 90×16。
    /// 16类: . x K A B N R C P k a b n r c p。90格按行主序(index/9=行, index%9=列)。
    /// </summary>
    public class LayoutRecognizer : IDisposable
    {
        private readonly InferenceSession _session;
        private static readonly string[] Labels =
            { ".", "x", "K", "A", "B", "N", "R", "C", "P", "k", "a", "b", "n", "r", "c", "p" };
        private static readonly float[] Mean = { 123.675f, 116.28f, 103.53f };
        private static readonly float[] Std = { 58.395f, 57.12f, 57.375f };

        public LayoutRecognizer(string modelPath)
        {
            var opts = new SessionOptions { GraphOptimizationLevel = GraphOptimizationLevel.ORT_ENABLE_ALL };
            opts.InterOpNumThreads = 2;
            _session = new InferenceSession(modelPath, opts);
        }

        /// <summary>识别棋盘区域，返回 BoardState + 置信度 + 是否翻转</summary>
        public (BoardState state, double confidence, bool wasReversed)? Recognize(Bitmap boardImage)
        {
            const int W = 315, H = 280;
            using var resized = new Bitmap(W, H);
            using (var g = Graphics.FromImage(resized))
            {
                g.InterpolationMode = System.Drawing.Drawing2D.InterpolationMode.HighQualityBilinear;
                g.DrawImage(boardImage, 0, 0, W, H);
            }
            var input = Preprocess(resized, W, H);

            var inputs = new[] { NamedOnnxValue.CreateFromTensor("input", input) };
            using var results = _session.Run(inputs);
            var output = results.First(r => r.Name == "output").AsTensor<float>();
            // shape: [1, 90, 16]

            var state = new BoardState();
            double totalConf = 0;
            for (int idx = 0; idx < 90; idx++)
            {
                int best = 0; float bestScore = float.MinValue;
                for (int k = 0; k < 16; k++)
                {
                    float s = output[0, idx, k];
                    if (s > bestScore) { bestScore = s; best = k; }
                }
                totalConf += bestScore;
                int col = idx % 9, row = idx / 9;
                var piece = PieceForLabel(Labels[best]);
                if (piece.HasValue) state[col, row] = piece;
            }

            var (canonical, reversed) = state.CanonicalOrientation();
            return (canonical, totalConf / 90.0, reversed);
        }

        private static Piece? PieceForLabel(string label) => label switch
        {
            "K" => new Piece(PieceKind.King, PieceSide.Red),
            "A" => new Piece(PieceKind.Advisor, PieceSide.Red),
            "B" => new Piece(PieceKind.Bishop, PieceSide.Red),
            "N" => new Piece(PieceKind.Knight, PieceSide.Red),
            "R" => new Piece(PieceKind.Rook, PieceSide.Red),
            "C" => new Piece(PieceKind.Cannon, PieceSide.Red),
            "P" => new Piece(PieceKind.Pawn, PieceSide.Red),
            "k" => new Piece(PieceKind.King, PieceSide.Black),
            "a" => new Piece(PieceKind.Advisor, PieceSide.Black),
            "b" => new Piece(PieceKind.Bishop, PieceSide.Black),
            "n" => new Piece(PieceKind.Knight, PieceSide.Black),
            "r" => new Piece(PieceKind.Rook, PieceSide.Black),
            "c" => new Piece(PieceKind.Cannon, PieceSide.Black),
            "p" => new Piece(PieceKind.Pawn, PieceSide.Black),
            _ => null
        };

        private static DenseTensor<float> Preprocess(Bitmap bmp, int w, int h)
        {
            var tensor = new DenseTensor<float>(new[] { 1, 3, h, w });
            var data = bmp.LockBits(new Rectangle(0, 0, w, h), ImageLockMode.ReadOnly, PixelFormat.Format24bppRgb);
            try
            {
                var rowBytes = new byte[data.Stride];
                for (int y = 0; y < h; y++)
                {
                    System.Runtime.InteropServices.Marshal.Copy(data.Scan0 + y * data.Stride, rowBytes, 0, data.Stride);
                    for (int x = 0; x < w; x++)
                    {
                        byte b = rowBytes[x * 3], g = rowBytes[x * 3 + 1], r = rowBytes[x * 3 + 2];
                        tensor[0, 0, y, x] = (r - Mean[0]) / Std[0];
                        tensor[0, 1, y, x] = (g - Mean[1]) / Std[1];
                        tensor[0, 2, y, x] = (b - Mean[2]) / Std[2];
                    }
                }
            }
            finally { bmp.UnlockBits(data); }
            return tensor;
        }

        public void Dispose() => _session.Dispose();
    }

    /// <summary>棋盘识别协调器（pose 定位 → 裁剪 → layout 识别 → 校验）</summary>
    public class BoardRecognizer : IDisposable
    {
        private readonly PoseRecognizer _pose;
        private readonly LayoutRecognizer _layout;
        private RectangleF? _calibratedRect;

        public BoardRecognizer(string poseModelPath, string layoutModelPath)
        {
            _pose = new PoseRecognizer(poseModelPath);
            _layout = new LayoutRecognizer(layoutModelPath);
        }

        /// <summary>识别整张截图</summary>
        public RecognitionResult? Recognize(Bitmap fullImage, RectangleF? fixedRect = null)
        {
            RectangleF rect;
            if (fixedRect.HasValue)
            {
                rect = fixedRect.Value;
            }
            else if (_calibratedRect.HasValue)
            {
                rect = _calibratedRect.Value;
            }
            else
            {
                var detected = _pose.DetectBoardRect(fullImage);
                if (!detected.HasValue) return null;
                rect = detected.Value;
            }

            var boardBmp = Crop(fullImage, rect);
            if (boardBmp == null) return null;

            var result = _layout.Recognize(boardBmp);
            if (result == null) return null;

            var (state, conf, reversed) = result.Value;
            if (state.IsValid && fixedRect == null)
                _calibratedRect = rect;

            return new RecognitionResult
            {
                BoardState = state,
                BoardRect = rect,
                Confidence = conf,
                IsValid = state.IsValid,
                WasReversed = reversed
            };
        }

        public void ResetCalibration() => _calibratedRect = null;

        private static Bitmap? Crop(Bitmap src, RectangleF normalized)
        {
            int x = (int)(normalized.X * src.Width);
            int y = (int)(normalized.Y * src.Height);
            int w = (int)(normalized.Width * src.Width);
            int h = (int)(normalized.Height * src.Height);
            if (w <= 0 || h <= 0) return null;
            var rect = new Rectangle(x, y, w, h);
            if (rect.Right > src.Width) rect.Width = src.Width - rect.X;
            if (rect.Bottom > src.Height) rect.Height = src.Height - rect.Y;
            return src.Clone(rect, src.PixelFormat);
        }

        public void Dispose()
        {
            _pose.Dispose();
            _layout.Dispose();
        }
    }
}
