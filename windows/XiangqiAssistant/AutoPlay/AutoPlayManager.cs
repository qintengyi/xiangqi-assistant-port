using System;
using System.Drawing;
using System.Runtime.InteropServices;
using System.Threading;
using System.Windows.Forms;
using XiangqiAssistant.Models;

namespace XiangqiAssistant.AutoPlay
{
    /// <summary>
    /// 自动下棋：用 SendInput 模拟鼠标点击，在棋盘交点上点 from→to。
    /// 坐标换算（照搬上游 AutoPlayManager）：
    ///   交点像素 x = boardRect.x + boardRect.w * col / 8
    ///   交点像素 y = boardRect.y + boardRect.h * row / 9
    /// 点两下（from、to），间隔约 0.25s。
    /// 开关默认关闭，用户手动开启才自动。
    /// </summary>
    public class AutoPlayManager : IDisposable
    {
        [StructLayout(LayoutKind.Sequential)]
        struct INPUT
        {
            public int type; // INPUT_MOUSE = 0
            public MOUSEINPUT mi;
        }

        [StructLayout(LayoutKind.Sequential)]
        struct MOUSEINPUT
        {
            public int dx, dy;
            public uint mouseData;
            public uint dwFlags;
            public uint time;
            public IntPtr dwExtraInfo;
        }

        [DllImport("user32.dll", SetLastError = true)]
        static extern uint SendInput(uint nInputs, INPUT[] pInputs, int cbSize);

        [DllImport("user32.dll")]
        static extern bool SetCursorPos(int x, int y);

        const uint MOUSEEVENTF_MOVE = 0x0001;
        const uint MOUSEEVENTF_LEFTDOWN = 0x0002;
        const uint MOUSEEVENTF_LEFTUP = 0x0004;
        const uint MOUSEEVENTF_ABSOLUTE = 0x8000;
        const int INPUT_MOUSE = 0;

        private volatile bool _enabled;
        /// <summary>自动下棋总开关（默认关闭，volatile：后台线程与 UI 线程都会读写）</summary>
        public bool Enabled
        {
            get => _enabled;
            set => _enabled = value;
        }

        private Rectangle _boardScreenRect;
        /// <summary>屏幕棋盘区域（像素坐标，后台识别线程写入）</summary>
        public Rectangle BoardScreenRect
        {
            get => _boardScreenRect;
            set => _boardScreenRect = value;
        }

        /// <summary>执行一步着法：点击 from 交点，再点击 to 交点</summary>
        public void ExecuteMove(UciMove move)
        {
            if (!_enabled) return;
            if (BoardScreenRect.Width <= 0 || BoardScreenRect.Height <= 0) return;

            var fromPt = Intersection(move.From.Col, move.From.Row);
            var toPt = Intersection(move.To.Col, move.To.Row);

            Click(fromPt);
            Thread.Sleep(250);
            Click(toPt);
        }

        /// <summary>把棋盘交点(col,row)换算成屏幕像素坐标</summary>
        public Point Intersection(int col, int row)
        {
            int x = BoardScreenRect.X + BoardScreenRect.Width * col / 8;
            int y = BoardScreenRect.Y + BoardScreenRect.Height * row / 9;
            return new Point(x, y);
        }

        private static void Click(Point pt)
        {
            SetCursorPos(pt.X, pt.Y);
            Thread.Sleep(40);
            // 按下
            SendMouse(MOUSEEVENTF_LEFTDOWN);
            Thread.Sleep(40);
            // 抬起
            SendMouse(MOUSEEVENTF_LEFTUP);
        }

        private static void SendMouse(uint flags)
        {
            var input = new INPUT
            {
                type = INPUT_MOUSE,
                mi = new MOUSEINPUT { dwFlags = flags }
            };
            SendInput(1, new[] { input }, Marshal.SizeOf<INPUT>());
        }

        public void Dispose() { }
    }
}
