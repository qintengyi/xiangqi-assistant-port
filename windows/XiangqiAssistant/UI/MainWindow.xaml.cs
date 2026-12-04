using System;
using System.Drawing;
using System.IO;
using System.Threading;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;
using XiangqiAssistant.AutoPlay;
using XiangqiAssistant.Capture;
using XiangqiAssistant.Engine;
using XiangqiAssistant.Models;
using XiangqiAssistant.Recognition;

namespace XiangqiAssistant.UI
{
    public partial class MainWindow : Window
    {
        private BoardRecognizer? _recognizer;
        private EngineCoordinator? _engine;
        private AutoPlayManager _autoPlay;
        private System.Threading.Timer? _monitorTimer;
        private CancellationTokenSource? _monitorCts;
        private Rectangle? _fixedBoardRegion;
        private Bitmap? _lastScreenshot;
        private DateTime _lastFrameTime = DateTime.Now;
        private int _frameCount;
        private int _fps;
        /// <summary>识别防重入门：ONNX 推理可能超过监控 tick 间隔（500ms），
        /// 并发的 CaptureAndRecognize 会让 _recognizer 内部状态（calibratedRect）
        /// 与 OrtSession 缓冲产生竞争。</summary>
        private readonly SemaphoreSlim _recognizeGate = new SemaphoreSlim(1, 1);

        private static readonly string AppDir = AppDomain.CurrentDomain.BaseDirectory;
        private static readonly string PoseModel = Path.Combine(AppDir, "Assets", "pose.onnx");
        private static readonly string LayoutModel = Path.Combine(AppDir, "Assets", "layout_recognition.onnx");
        private static readonly string SettingsFile = Path.Combine(AppDir, "settings.json");

        public MainWindow()
        {
            InitializeComponent();
            _autoPlay = new AutoPlayManager();
            LoadSettings();
            InitEngine();
            Log("应用启动完成");
            Log($"模型路径: {PoseModel}");
            Log($"ONNX 模型存在: {File.Exists(PoseModel)} / {File.Exists(LayoutModel)}");
        }

        private void LoadSettings()
        {
            try
            {
                if (File.Exists(SettingsFile))
                {
                    var json = File.ReadAllText(SettingsFile);
                    var doc = System.Text.Json.JsonDocument.Parse(json);
                    var root = doc.RootElement;
                    LocalEnginePath.Text = root.TryGetProperty("localEngine", out var le) ? le.GetString() : "";
                    NnuePath.Text = root.TryGetProperty("nnue", out var n) ? n.GetString() : "";
                    CloudEndpoint.Text = root.TryGetProperty("cloud", out var c) ? c.GetString() : "http://47.106.203.46:8018";
                }
                else
                {
                    CloudEndpoint.Text = "http://47.106.203.46:8018";
                    // 默认查找引擎
                    var candidates = new[] {
                        Path.Combine(AppDir, "pikafish.exe"),
                        Path.Combine(AppDir, "Pikafish", "pikafish.exe"),
                        Path.Combine(AppDir, "Assets", "pikafish.exe"),
                    };
                    foreach (var p in candidates)
                        if (File.Exists(p)) { LocalEnginePath.Text = p; break; }
                    var nnueCandidates = new[] {
                        Path.Combine(AppDir, "pikafish.nnue"),
                        Path.Combine(AppDir, "Pikafish", "pikafish.nnue"),
                    };
                    foreach (var p in nnueCandidates)
                        if (File.Exists(p)) { NnuePath.Text = p; break; }
                }
            }
            catch (Exception ex) { Log($"加载设置失败: {ex.Message}"); }
        }

        private void SaveSettings_Click(object sender, RoutedEventArgs e)
        {
            try
            {
                var settings = new
                {
                    localEngine = LocalEnginePath.Text,
                    nnue = NnuePath.Text,
                    cloud = CloudEndpoint.Text
                };
                var json = System.Text.Json.JsonSerializer.Serialize(settings, new System.Text.Json.JsonSerializerOptions { WriteIndented = true });
                File.WriteAllText(SettingsFile, json);
                Log("设置已保存");
                InitEngine();
            }
            catch (Exception ex) { Log($"保存设置失败: {ex.Message}"); }
        }

        private void InitEngine()
        {
            try
            {
                _recognizer?.Dispose();
                _engine?.Dispose();

                if (File.Exists(PoseModel) && File.Exists(LayoutModel))
                {
                    _recognizer = new BoardRecognizer(PoseModel, LayoutModel);
                    Log("ONNX 识别器已加载");
                }
                else
                {
                    Log("警告：ONNX 模型缺失，识别功能不可用");
                }

                // 引擎：本地（可选）+ 云端
                LocalPikafishEngine? local = null;
                if (!string.IsNullOrWhiteSpace(LocalEnginePath.Text) && File.Exists(LocalEnginePath.Text))
                {
                    try
                    {
                        local = new LocalPikafishEngine(LocalEnginePath.Text,
                            string.IsNullOrWhiteSpace(NnuePath.Text) ? "" : NnuePath.Text);
                        Log($"本地 Pikafish 就绪: {LocalEnginePath.Text}");
                    }
                    catch (Exception ex) { Log($"本地引擎初始化失败: {ex.Message}"); }
                }

                var cloudEp = CloudEndpoint.Text.Trim();
                if (string.IsNullOrEmpty(cloudEp)) cloudEp = "http://47.106.203.46:8018";
                // 云端客户端：用户配置端点 + 默认双端点
                var cloud = new CloudEngineClient(new[] { cloudEp, "http://192.168.1.9:8017" });
                _engine = new EngineCoordinator(local, cloud);
                Log($"云引擎端点: {cloudEp} (+备用 192.168.1.9:8017)");
            }
            catch (Exception ex) { Log($"引擎初始化失败: {ex.Message}"); }
        }

        private void CaptureOnce_Click(object sender, RoutedEventArgs e)
        {
            _ = Task.Run(() => CaptureAndRecognize());
        }

        private void StartMonitor_Click(object sender, RoutedEventArgs e)
        {
            if (_monitorTimer != null)
            {
                _monitorCts?.Cancel();
                _monitorTimer?.Dispose();
                _monitorTimer = null;
                StartMonitorBtn.Content = "开始监控";
                Log("监控已停止");
                return;
            }
            _monitorCts = new CancellationTokenSource();
            var interval = ContinuousChk.IsChecked == true ? 500 : 2000;
            _monitorTimer = new System.Threading.Timer(_ => _ = Task.Run(() => CaptureAndRecognize()), null, 0, interval);
            StartMonitorBtn.Content = "停止监控";
            Log($"连续监控已启动 (间隔 {interval}ms)");
        }

        private void SelectRegion_Click(object sender, RoutedEventArgs e)
        {
            this.Hide();
            var shot = ScreenCapture.CapturePrimaryScreen();
            var selector = new BoardRegionSelector(shot);
            selector.ShowDialog();
            this.Show();
            if (selector.DialogResult == System.Windows.Forms.DialogResult.OK)
            {
                _fixedBoardRegion = selector.SelectedRegion;
                Log($"已手动选择棋盘区域: {selector.SelectedRegion}");
                _recognizer?.ResetCalibration();
            }
            shot.Dispose();
        }

        private void Analyze_Click(object sender, RoutedEventArgs e)
        {
            _ = Task.Run(async () => await AnalyzeCurrentAsync());
        }

        private async Task AnalyzeCurrentAsync()
        {
            if (_lastScreenshot == null || _engine == null)
            {
                Dispatcher.Invoke(() => Log("请先识别棋盘"));
                return;
            }
            // 用最近识别的棋盘
            var result = await CaptureAndRecognize();
            if (result == null || !result.IsValid)
            {
                Dispatcher.Invoke(() => Log("当前棋盘识别无效，无法分析"));
                return;
            }
            try
            {
                int movetime = GetMovetime();
                var fen = result.BoardState.ToFen();
                Dispatcher.Invoke(() => Log($"分析中... FEN: {fen}"));
                var move = await _engine.AnalyzeAsync(fen, movetime);
                Dispatcher.Invoke(() =>
                {
                    BestMoveUci.Text = move.Uci;
                    var cn = ChineseNotation.Convert(move.Uci, result.BoardState);
                    BestMoveCn.Text = cn;
                    ScoreText.Text = move.ScoreMate.HasValue ? $"杀{move.ScoreMate}" : $"{move.ScoreCp}cp";
                    DepthText.Text = $"{move.Depth}";
                    PvText.Text = string.Join(" ", move.Pv);
                    StatusText.Text = $"来源: {move.Source} | 耗时: {move.TimeMs}ms";
                    Log($"分析完成: {move.Uci} ({cn}) [{move.Source}]");
                });
            }
            catch (Exception ex)
            {
                Dispatcher.Invoke(() => Log($"分析失败: {ex.Message}"));
            }
        }

        private void PlayOnce_Click(object sender, RoutedEventArgs e)
        {
            _ = Task.Run(async () =>
            {
                if (_lastScreenshot == null) { Dispatcher.Invoke(() => Log("请先识别棋盘")); return; }
                var result = await CaptureAndRecognize();
                if (result == null || !result.IsValid) { Dispatcher.Invoke(() => Log("棋盘无效")); return; }
                if (_engine == null) return;
                try
                {
                    var move = await _engine.AnalyzeAsync(result.BoardState.ToFen(), GetMovetime());
                    Dispatcher.Invoke(() =>
                    {
                        BestMoveUci.Text = move.Uci;
                        BestMoveCn.Text = ChineseNotation.Convert(move.Uci, result.BoardState);
                        Log($"执行着法: {move.Uci}");
                    });
                    // 临时开启执行一次
                    var wasEnabled = _autoPlay.Enabled;
                    _autoPlay.Enabled = true;
                    try { _autoPlay.ExecuteMove(UciMove.Parse(move.Uci).Value); }
                    finally { _autoPlay.Enabled = wasEnabled; }
                }
                catch (Exception ex) { Dispatcher.Invoke(() => Log($"执行失败: {ex.Message}")); }
            });
        }

        private async Task<RecognitionResult?> CaptureAndRecognize()
        {
            if (_recognizer == null)
            {
                Dispatcher.Invoke(() => Log("识别器未初始化"));
                return null;
            }
            // 防重入：拿不到锁说明上一轮还没识别完，直接跳过本轮
            if (!await _recognizeGate.WaitAsync(0))
                return null;
            try
            {
                // UI 状态快照：必须一次性在 UI 线程读齐，后台线程不得再碰任何控件
                var (autoPlayOn, movetimeIdx) = Dispatcher.Invoke(() =>
                    (AutoPlayChk.IsChecked == true, MovetimeCombo.SelectedIndex));
                int movetime = movetimeIdx switch { 0 => 500, 2 => 2000, 3 => 5000, _ => 1000 };

                var shot = ScreenCapture.CapturePrimaryScreen();
                _lastScreenshot = shot;

                RectangleF? fixedRect = null;
                Rectangle boardScreenRect;
                if (_fixedBoardRegion.HasValue)
                {
                    var region = _fixedBoardRegion.Value;
                    fixedRect = new RectangleF(
                        region.X / (float)shot.Width,
                        region.Y / (float)shot.Height,
                        region.Width / (float)shot.Width,
                        region.Height / (float)shot.Height);
                    boardScreenRect = region;
                }
                else
                {
                    var screen = System.Windows.Forms.Screen.PrimaryScreen.Bounds;
                    boardScreenRect = screen;
                }

                var result = _recognizer.Recognize(shot, fixedRect);
                if (result == null)
                {
                    Dispatcher.Invoke(() => { StatusText.Text = "未检测到棋盘"; });
                    return null;
                }

                // 计算实际屏幕棋盘区域（用于自动落子）
                if (_fixedBoardRegion.HasValue)
                    _autoPlay.BoardScreenRect = _fixedBoardRegion.Value;
                else if (result.IsValid)
                {
                    var r = result.BoardRect;
                    _autoPlay.BoardScreenRect = new Rectangle(
                        (int)(r.X * shot.Width), (int)(r.Y * shot.Height),
                        (int)(r.Width * shot.Width), (int)(r.Height * shot.Height));
                }

                // FPS
                _frameCount++;
                var now = DateTime.Now;
                if ((now - _lastFrameTime).TotalSeconds >= 1)
                {
                    _fps = _frameCount;
                    _frameCount = 0;
                    _lastFrameTime = now;
                }

                Dispatcher.Invoke(() =>
                {
                    PreviewImage.Source = BitmapToImageSource(shot);
                    StatusText.Text = result.IsValid ? "识别成功" : "识别结果无效";
                    FpsText.Text = $"FPS: {_fps} | 置信度: {result.Confidence:F2}";
                    if (result.IsValid)
                        Log($"识别成功: {result.BoardState.PieceCount} 子, 置信度 {result.Confidence:F2}");
                });

                // 自动下棋
                if (autoPlayOn && result.IsValid && _engine != null)
                {
                    try
                    {
                        var move = await _engine.AnalyzeAsync(result.BoardState.ToFen(), movetime);
                        Dispatcher.Invoke(() =>
                        {
                            BestMoveUci.Text = move.Uci;
                            BestMoveCn.Text = ChineseNotation.Convert(move.Uci, result.BoardState);
                            ScoreText.Text = move.ScoreMate.HasValue ? $"杀{move.ScoreMate}" : $"{move.ScoreCp}cp";
                            DepthText.Text = $"{move.Depth}";
                        });
                        _autoPlay.ExecuteMove(UciMove.Parse(move.Uci).Value);
                    }
                    catch (Exception ex) { Dispatcher.Invoke(() => Log($"自动下棋失败: {ex.Message}")); }
                }
                return result;
            }
            catch (Exception ex)
            {
                Dispatcher.Invoke(() => Log($"识别异常: {ex.Message}"));
                return null;
            }
            finally
            {
                _recognizeGate.Release();
            }
        }

        private int GetMovetime()
        {
            // 已在 CaptureAndRecognize 内做 UI 快照；此方法仅供 AnalyzeCurrentAsync 等路径使用
            var idx = Dispatcher.Invoke(() => MovetimeCombo.SelectedIndex);
            return idx switch
            {
                0 => 500,
                2 => 2000,
                3 => 5000,
                _ => 1000,
            };
        }

        private void Log(string msg)
        {
            Dispatcher.Invoke(() =>
            {
                LogBox.AppendText($"[{DateTime.Now:HH:mm:ss}] {msg}\n");
                LogBox.ScrollToEnd();
            });
        }

        private static BitmapSource BitmapToImageSource(Bitmap bmp)
        {
            var hbitmap = bmp.GetHbitmap();
            try
            {
                var src = System.Windows.Interop.Imaging.CreateBitmapSourceFromHBitmap(
                    hbitmap, IntPtr.Zero, Int32Rect.Empty, BitmapSizeOptions.FromEmptyOptions());
                src.Freeze();
                return src;
            }
            finally { DeleteObject(hbitmap); }
        }

        [System.Runtime.InteropServices.DllImport("gdi32.dll")]
        private static extern bool DeleteObject(IntPtr hObject);

        protected override void OnClosed(EventArgs e)
        {
            _monitorCts?.Cancel();
            _monitorTimer?.Dispose();
            _recognizer?.Dispose();
            _engine?.Dispose();
            _autoPlay.Dispose();
            _lastScreenshot?.Dispose();
            _recognizeGate.Dispose();
            base.OnClosed(e);
        }
    }
}
