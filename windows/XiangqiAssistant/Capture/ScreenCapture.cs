using System;
using System.Drawing;
using System.Drawing.Imaging;
using System.Runtime.InteropServices;
using System.Windows.Forms;

namespace XiangqiAssistant.Capture
{
    /// <summary>
    /// 屏幕截图器（Windows GDI BitBlt）。
    /// 支持全屏截图和指定区域截图。
    /// </summary>
    public static class ScreenCapture
    {
        [DllImport("user32.dll")] private static extern IntPtr GetDesktopWindow();
        [DllImport("user32.dll")] private static extern IntPtr GetWindowDC(IntPtr hWnd);
        [DllImport("gdi32.dll")] private static extern bool BitBlt(IntPtr hdcDest, int nXDest, int nYDest, int nWidth, int nHeight, IntPtr hdcSrc, int nXSrc, int nYSrc, CopyPixelOperation dwRop);
        [DllImport("user32.dll")] private static extern int ReleaseDC(IntPtr hWnd, IntPtr hDC);
        [DllImport("user32.dll")] private static extern bool GetWindowRect(IntPtr hWnd, out RECT lpRect);
        [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();

        [StructLayout(LayoutKind.Sequential)]
        public struct RECT { public int Left, Top, Right, Bottom; }

        /// <summary>截取整个虚拟屏幕（多显示器）</summary>
        public static Bitmap CaptureFullScreen()
        {
            SetProcessDPIAware();
            int w = SystemInformation.VirtualScreen.Width;
            int h = SystemInformation.VirtualScreen.Height;
            int x = SystemInformation.VirtualScreen.X;
            int y = SystemInformation.VirtualScreen.Y;
            var bmp = new Bitmap(w, h, PixelFormat.Format24bppRgb);
            using (var g = Graphics.FromImage(bmp))
            {
                g.CopyFromScreen(x, y, 0, 0, new Size(w, h), CopyPixelOperation.SourceCopy);
            }
            return bmp;
        }

        /// <summary>截取指定区域（屏幕坐标）</summary>
        public static Bitmap CaptureRegion(Rectangle region)
        {
            SetProcessDPIAware();
            var bmp = new Bitmap(region.Width, region.Height, PixelFormat.Format24bppRgb);
            using (var g = Graphics.FromImage(bmp))
            {
                g.CopyFromScreen(region.X, region.Y, 0, 0, region.Size, CopyPixelOperation.SourceCopy);
            }
            return bmp;
        }

        /// <summary>截取主屏幕</summary>
        public static Bitmap CapturePrimaryScreen()
        {
            var screen = Screen.PrimaryScreen;
            if (screen == null) return CaptureFullScreen();
            var bounds = screen.Bounds;
            return CaptureRegion(bounds);
        }
    }

    /// <summary>
    /// 棋盘屏幕区域选择器（可拖拽选择）。
    /// 提供半透明覆盖层，用户框选棋盘区域。
    /// </summary>
    public class BoardRegionSelector : Form
    {
        public Rectangle SelectedRegion { get; private set; }
        private Point _start;
        private Point _current;
        private bool _selecting;
        private readonly Bitmap _screenshot;

        public BoardRegionSelector(Bitmap screenshot)
        {
            _screenshot = screenshot;
            FormBorderStyle = FormBorderStyle.None;
            StartPosition = FormStartPosition.Manual;
            Bounds = Screen.PrimaryScreen!.Bounds;
            TopMost = true;
            ShowInTaskbar = false;
            Cursor = Cursors.Cross;
            DoubleBuffered = true;
            KeyPreview = true;
        }

        protected override void OnLoad(EventArgs e)
        {
            base.OnLoad(e);
            _start = Point.Empty;
            _current = Point.Empty;
            _selecting = false;
        }

        protected override void OnMouseDown(MouseEventArgs e)
        {
            if (e.Button == MouseButtons.Left)
            {
                _start = e.Location;
                _current = e.Location;
                _selecting = true;
            }
            base.OnMouseDown(e);
        }

        protected override void OnMouseMove(MouseEventArgs e)
        {
            if (_selecting)
            {
                _current = e.Location;
                Invalidate();
            }
            base.OnMouseMove(e);
        }

        protected override void OnMouseUp(MouseEventArgs e)
        {
            if (_selecting && e.Button == MouseButtons.Left)
            {
                _selecting = false;
                SelectedRegion = new Rectangle(
                    Math.Min(_start.X, _current.X),
                    Math.Min(_start.Y, _current.Y),
                    Math.Abs(_current.X - _start.X),
                    Math.Abs(_current.Y - _start.Y));
                if (SelectedRegion.Width > 20 && SelectedRegion.Height > 20)
                {
                    DialogResult = DialogResult.OK;
                    Close();
                }
            }
            base.OnMouseUp(e);
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            var g = e.Graphics;
            // 画截图
            g.DrawImage(_screenshot, 0, 0);
            // 半透明覆盖
            using var brush = new SolidBrush(Color.FromArgb(80, 0, 0, 0));
            g.FillRectangle(brush, ClientRectangle);

            // 选区高亮
            if (_selecting)
            {
                var rect = new Rectangle(
                    Math.Min(_start.X, _current.X),
                    Math.Min(_start.Y, _current.Y),
                    Math.Abs(_current.X - _start.X),
                    Math.Abs(_current.Y - _start.Y));
                g.DrawImage(_screenshot, rect, rect, GraphicsUnit.Pixel);
                using var pen = new Pen(Color.Red, 2);
                g.DrawRectangle(pen, rect);
                // 显示尺寸
                g.DrawString($"{rect.Width}×{rect.Height}", Font, Brushes.White, rect.X, rect.Y - 20);
            }

            // 提示文字
            if (!_selecting)
            {
                var hint = "拖拽选择棋盘区域，按 Esc 取消";
                var font = new Font("微软雅黑", 16);
                var sz = g.MeasureString(hint, font);
                g.DrawString(hint, font, Brushes.White,
                    (ClientSize.Width - sz.Width) / 2,
                    (ClientSize.Height - sz.Height) / 2);
            }
        }

        protected override void OnKeyDown(KeyEventArgs e)
        {
            if (e.KeyCode == Keys.Escape)
            {
                DialogResult = DialogResult.Cancel;
                Close();
            }
            base.OnKeyDown(e);
        }
    }
}
