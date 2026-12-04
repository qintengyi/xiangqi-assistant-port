using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Net.Http;
using System.Text;
using System.Text.Json;
using System.Threading;
using System.Threading.Tasks;
using XiangqiAssistant.Models;

namespace XiangqiAssistant.Engine
{
    /// <summary>引擎返回的着法</summary>
    public class EngineMove
    {
        public string Uci { get; set; } = "";
        public int ScoreCp { get; set; }
        public int? ScoreMate { get; set; }
        public int Depth { get; set; }
        public List<string> Pv { get; set; } = new();
        public string Source { get; set; } = ""; // "local" / "cloud-pikafish" / "chessdb"
        public int TimeMs { get; set; }

        public override string ToString() =>
            $"{Uci} (depth={Depth}, score={ScoreMate?.ToString() ?? ScoreCp.ToString()}) [{Source}]";
    }

    /// <summary>
    /// 本地 Pikafish UCI 引擎封装（Windows 版）。
    /// 通过子进程 + stdin/stdout 与 Pikafish 二进制通信。
    /// </summary>
    public class LocalPikafishEngine : IDisposable
    {
        private Process? _proc;
        private readonly string _enginePath;
        private readonly string _nnuePath;
        private readonly int _threads;
        private readonly int _hashMb;
        private readonly SemaphoreSlim _lock = new(1, 1);
        private bool _ready;

        public LocalPikafishEngine(string enginePath, string nnuePath, int threads = 2, int hashMb = 256)
        {
            _enginePath = enginePath;
            _nnuePath = nnuePath;
            _threads = threads;
            _hashMb = hashMb;
        }

        public bool IsAvailable => File.Exists(_enginePath);

        public void Start()
        {
            if (_proc != null && !_proc.HasExited) return;
            if (!IsAvailable)
                throw new FileNotFoundException("Pikafish 引擎不存在", _enginePath);

            var psi = new ProcessStartInfo
            {
                FileName = _enginePath,
                UseShellExecute = false,
                RedirectStandardInput = true,
                RedirectStandardOutput = true,
                RedirectStandardError = true,
                CreateNoWindow = true,
                WorkingDirectory = Path.GetDirectoryName(_nnuePath) ?? "."
            };
            _proc = Process.Start(psi) ?? throw new InvalidOperationException("无法启动 Pikafish");
            _proc.ErrorDataReceived += (_, e) => { /* 忽略 stderr */ };
            _proc.BeginErrorReadLine();

            Send("uci");
            WaitFor("uciok", 10);
            if (File.Exists(_nnuePath))
                Send($"setoption name EvalFile value {_nnuePath}");
            Send($"setoption name Threads value {_threads}");
            Send($"setoption name Hash value {_hashMb}");
            Send("isready");
            WaitFor("readyok", 10);
            _ready = true;
        }

        public EngineMove Analyze(string fen, int movetimeMs = 1000)
        {
            if (!_ready) Start();
            _lock.Wait();
            try
            {
                Send("stop");
                Send($"position fen {fen}");
                Send($"go movetime {movetimeMs}");
                return ReadBestMove(movetimeMs / 1000.0 + 4);
            }
            finally { _lock.Release(); }
        }

        private EngineMove ReadBestMove(double timeoutSec)
        {
            int scoreCp = 0; int? mate = null; int depth = 0;
            var pv = new List<string>();
            var sw = Stopwatch.StartNew();
            while (sw.Elapsed.TotalSeconds < timeoutSec)
            {
                var line = _proc!.StandardOutput.ReadLine();
                if (line == null) break;
                line = line.Trim();
                if (line.StartsWith("info"))
                {
                    ParseInfo(line, ref scoreCp, ref mate, ref depth, pv);
                }
                else if (line.StartsWith("bestmove"))
                {
                    var parts = line.Split(' ', StringSplitOptions.RemoveEmptyEntries);
                    if (parts.Length < 2 || parts[1] == "(none)" || parts[1] == "0000")
                        throw new InvalidOperationException("当前局面没有合法走法");
                    return new EngineMove
                    {
                        Uci = parts[1],
                        ScoreCp = scoreCp,
                        ScoreMate = mate,
                        Depth = depth,
                        Pv = pv,
                        Source = "local",
                        TimeMs = (int)sw.Elapsed.TotalMilliseconds
                    };
                }
            }
            throw new TimeoutException("引擎响应超时");
        }

        private static void ParseInfo(string line, ref int scoreCp, ref int? mate, ref int depth, List<string> pv)
        {
            var parts = line.Split(' ', StringSplitOptions.RemoveEmptyEntries);
            for (int i = 0; i < parts.Length - 1; i++)
            {
                if (parts[i] == "depth" && int.TryParse(parts[i + 1], out int d)) depth = d;
                else if (parts[i] == "score" && i + 2 < parts.Length)
                {
                    if (parts[i + 1] == "cp" && int.TryParse(parts[i + 2], out int cp)) scoreCp = cp;
                    else if (parts[i + 1] == "mate" && int.TryParse(parts[i + 2], out int m)) mate = m;
                }
                else if (parts[i] == "pv")
                {
                    pv.Clear();
                    for (int j = i + 1; j < parts.Length; j++) pv.Add(parts[j]);
                }
            }
        }

        private void Send(string cmd)
        {
            try { _proc?.StandardInput.WriteLine(cmd); _proc?.StandardInput.Flush(); }
            catch { /* 进程可能已退出 */ }
        }

        private void WaitFor(string token, double timeoutSec)
        {
            var sw = Stopwatch.StartNew();
            while (sw.Elapsed.TotalSeconds < timeoutSec)
            {
                var line = _proc?.StandardOutput.ReadLine();
                if (line == null) throw new InvalidOperationException("引擎输出流关闭");
                if (line.Contains(token)) return;
            }
            throw new TimeoutException($"等待 {token} 超时");
        }

        public void Dispose()
        {
            try { Send("quit"); } catch { }
            try { if (_proc != null && !_proc.HasExited) _proc.Kill(); } catch { }
            _proc?.Dispose();
            _lock.Dispose();
        }
    }

    /// <summary>
    /// 云引擎 HTTP 客户端：支持多节点轮询 + 故障转移 + 重试。
    /// 节点列表：A(公网网关,始终可用,chessdb兜底) + B(内网Pikafish主力)。
    /// </summary>
    public class CloudEngineClient : IDisposable
    {
        private readonly HttpClient _http;
        private readonly List<string> _endpoints;
        private int _nextIdx;
        private readonly object _lock = new();

        public CloudEngineClient(IEnumerable<string> endpoints, int timeoutSec = 15)
        {
            _http = new HttpClient { Timeout = TimeSpan.FromSeconds(timeoutSec) };
            _endpoints = new List<string>(endpoints);
        }

        /// <summary>默认节点：A公网网关 + B内网Pikafish</summary>
        public static CloudEngineClient CreateDefault()
        {
            return new CloudEngineClient(new[]
            {
                "http://47.106.203.46:8018",   // A 公网网关（始终可用）
                "http://192.168.1.9:8017",     // B 内网 Pikafish 主力
            });
        }

        public async Task<EngineMove> BestMoveAsync(string fen, int movetimeMs = 1000, CancellationToken ct = default)
        {
            Exception? lastErr = null;
            // 按轮询顺序尝试所有节点
            var ordered = GetOrderedEndpoints();
            foreach (var ep in ordered)
            {
                try
                {
                    var move = await QueryEndpoint(ep, fen, movetimeMs, ct);
                    if (move != null) return move;
                }
                catch (Exception ex)
                {
                    lastErr = ex;
                }
            }
            throw new InvalidOperationException("所有云引擎节点均不可用", lastErr);
        }

        private List<string> GetOrderedEndpoints()
        {
            lock (_lock)
            {
                var list = new List<string>();
                for (int i = 0; i < _endpoints.Count; i++)
                {
                    list.Add(_endpoints[(_nextIdx + i) % _endpoints.Count]);
                }
                _nextIdx = (_nextIdx + 1) % _endpoints.Count;
                return list;
            }
        }

        private async Task<EngineMove?> QueryEndpoint(string endpoint, string fen, int movetimeMs, CancellationToken ct)
        {
            var body = JsonSerializer.Serialize(new { fen, movetime = movetimeMs });
            var resp = await _http.PostAsync(endpoint.TrimEnd('/') + "/bestmove",
                new StringContent(body, Encoding.UTF8, "application/json"), ct);
            resp.EnsureSuccessStatusCode();
            var json = await resp.Content.ReadAsStringAsync(ct);
            using var doc = JsonDocument.Parse(json);
            var root = doc.RootElement;
            if (!root.TryGetProperty("ok", out var okEl) || !okEl.GetBoolean()) return null;
            if (!root.TryGetProperty("bestmove", out var bmEl) || bmEl.ValueKind == JsonValueKind.Null) return null;
            var uci = bmEl.GetString();
            if (string.IsNullOrEmpty(uci)) return null;

            var move = new EngineMove { Uci = uci, Source = "cloud" };
            if (root.TryGetProperty("depth", out var dEl) && dEl.TryGetInt32(out int d)) move.Depth = d;
            if (root.TryGetProperty("score_cp", out var scEl) && scEl.ValueKind == JsonValueKind.Number) move.ScoreCp = scEl.GetInt32();
            if (root.TryGetProperty("score_mate", out var smEl) && smEl.ValueKind == JsonValueKind.Number) move.ScoreMate = smEl.GetInt32();
            if (root.TryGetProperty("source", out var srcEl)) move.Source = srcEl.GetString() ?? "cloud";
            // 老版本节点（如局域网主力节点 v1.3.0）不返回 source 字段，
            // 需按 depth 推断：depth>0 说明经过真实搜索，depth==0 为 chessdb 兜底
            if (!root.TryGetProperty("source", out _))
                move.Source = move.Depth > 0 ? "pikafish" : "chessdb";
            if (root.TryGetProperty("time_ms", out var tmEl) && tmEl.TryGetInt32(out int tm)) move.TimeMs = tm;
            if (root.TryGetProperty("pv", out var pvEl) && pvEl.ValueKind == JsonValueKind.Array)
            {
                foreach (var item in pvEl.EnumerateArray())
                    move.Pv.Add(item.GetString() ?? "");
            }
            return move;
        }

        public void Dispose() => _http.Dispose();
    }

    /// <summary>
    /// 统一引擎调度器：本地 Pikafish 优先 → 云引擎兜底。
    /// Windows 版支持本地引擎，手机版只用云引擎。
    /// </summary>
    public class EngineCoordinator : IDisposable
    {
        private readonly LocalPikafishEngine? _local;
        private readonly CloudEngineClient _cloud;

        public EngineCoordinator(LocalPikafishEngine? local, CloudEngineClient cloud)
        {
            _local = local;
            _cloud = cloud;
        }

        /// <summary>分析局面，返回最佳着法。本地引擎优先，失败转云端。</summary>
        public async Task<EngineMove> AnalyzeAsync(string fen, int movetimeMs = 1000, CancellationToken ct = default)
        {
            // 1) 本地 Pikafish
            if (_local != null && _local.IsAvailable)
            {
                try
                {
                    return await Task.Run(() => _local.Analyze(fen, movetimeMs), ct);
                }
                catch (Exception ex)
                {
                    Debug.WriteLine($"[Engine] 本地引擎失败，转云端: {ex.Message}");
                }
            }
            // 2) 云引擎
            return await _cloud.BestMoveAsync(fen, movetimeMs, ct);
        }

        public void Dispose()
        {
            _local?.Dispose();
            _cloud.Dispose();
        }
    }
}
