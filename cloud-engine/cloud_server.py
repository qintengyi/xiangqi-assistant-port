# -*- coding: utf-8 -*-
"""
cloud_server.py — 象棋云运算服务器 (Linux/Windows 通用, 仅 Python 标准库)

为安卓/iOS/PC 客户端提供 Pikafish 云端着法计算:
  GET  /health                 -> 服务健康/负载
  POST /bestmove               -> 计算最佳着法
       body: {"fen": "...", "movetime": 800, "depth": null}
       resp: {"ok":true,"bestmove":"h2e2","ponder":"h9g8","depth":22,
              "score_cp":31,"score_mate":null,"pv":["h2e2",...],"time_ms":812}
  POST /eval                   -> 仅评估(浅层快速)

架构: 引擎池(N 个常驻 Pikafish 进程) + FIFO 队列, 多线程 HTTP。
运行: python3 cloud_server.py [--port 8017] [--workers 4] [--engine PATH]
"""
import argparse
import base64
import json
import os
import queue
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
try:
    from http.server import ThreadingHTTPServer
except ImportError:
    from socketserver import ThreadingMixIn
    class ThreadingHTTPServer(ThreadingMixIn, HTTPServer):
        daemon_threads = True

BASE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_ENGINE = os.path.join(BASE, "Pikafish-Linux-x86-64")
DEFAULT_NNUE = os.path.join(BASE, "pikafish.nnue")
VERSION = "1.3.0"
# core 目录: Docker 部署时与 cloud_server.py 同级(/app/core);
# 本地开发时在项目根(server/../core), 回退支持
CORE_DIR = os.path.join(BASE, "core")
if not os.path.isdir(CORE_DIR):
    CORE_DIR = os.path.join(os.path.dirname(BASE), "core")

# 视觉识别(可选: 提供 /analyze 端点; 依赖 numpy/opencv/pillow)
_VISION_OK = False
try:
    if os.path.isdir(CORE_DIR):
        sys.path.insert(0, CORE_DIR)
        import numpy as np                                    # noqa: E402
        import cv2                                            # noqa: E402
        from boardvision import analyze, TemplateStore        # noqa: E402
        from fen_utils import (move_to_screen, placement_legal,  # noqa: E402
                               sanitize_placement, drop_cells)
        _TPL_STORE = TemplateStore(os.path.join(BASE, "templates"))
        _VISION_LOCK = threading.Lock()
        _VISION_OK = True
except Exception as _e:
    print(f"[!] /analyze 端点不可用: {_e}", file=sys.stderr)


def analyze_image_bytes(raw: bytes, my_color: str = "r"):
    """图片字节 -> 识别结果(含棋盘网格屏幕坐标, 供移动端精确点击)"""
    arr = np.asarray(bytearray(raw), dtype=np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("无法解码图片")
    # 超大图降采样(识别提速); 坐标最后按 1/scale 映射回原图
    h0, w0 = img.shape[:2]
    scale = 1.0
    if max(h0, w0) > 1600:
        scale = 1600.0 / max(h0, w0)
        img = cv2.resize(img, (int(w0 * scale), int(h0 * scale)),
                         interpolation=cv2.INTER_AREA)
    with _VISION_LOCK:
        result = analyze(img, _TPL_STORE, turn=my_color)
    if not result.ok:
        return {"ok": False, "error": result.error}
    n = sum(1 for c in result.fen.split()[0] if c.isalpha())
    grid = None
    if result.grid is not None:
        g = result.grid
        # 10行x9列交点的屏幕像素坐标(原图坐标系, 未旋转截图下 pt(r,c)=(cols_x[c], rows_y[r]))
        grid = {"cols_x": [round(float(v) / scale, 2) for v in g.points[0, :, 0]],
                "rows_y": [round(float(v) / scale, 2) for v in g.points[:, 0, 1]],
                "cell": round(float(g.cell) / scale, 2)}
    return {"ok": True, "fen": result.fen, "orientation": result.orientation,
            "n_pieces": n, "unknown": len(result.unknown),
            "unknown_cells": [[int(p.row), int(p.col)] for p in result.unknown],
            "is_initial": result.is_initial, "grid": grid}


class PoolEngine(object):
    """池中单个 UCI 引擎进程(同步阻塞式使用, 由池串行分配)"""

    def __init__(self, engine_path, nnue_path, threads, hash_mb, name):
        self.name = name
        self.engine_path = engine_path
        self.nnue_path = nnue_path
        self.threads = threads
        self.hash_mb = hash_mb
        self.proc = None
        self._starting = False     # 防止 _start 重入(引擎缺失时无限递归)
        self._start()

    def _start(self):
        if self._starting:
            raise RuntimeError(f"{self.name} 引擎反复启动失败(二进制缺失?)")
        self._starting = True
        try:
            self._kill()
            kwargs = dict(stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, bufsize=1)
            if os.name == "nt":
                kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
            self.proc = subprocess.Popen([self.engine_path], text=True,
                                         encoding="utf-8", errors="ignore", **kwargs)
            self._cmd("uci")
            if self.nnue_path and os.path.exists(self.nnue_path):
                self._cmd(f"setoption name EvalFile value {self.nnue_path}")
            self._cmd(f"setoption name Threads value {self.threads}")
            self._cmd(f"setoption name Hash value {self.hash_mb}")
            self._cmd("ucinewgame")
            self._cmd("isready")
            self._wait_for("readyok", timeout=10)
        finally:
            self._starting = False

    def _kill(self):
        if self.proc:
            try:
                self.proc.kill()
            except Exception:
                pass
            self.proc = None

    def _cmd(self, cmd):
        try:
            self.proc.stdin.write(cmd + "\n")
            self.proc.stdin.flush()
        except Exception:
            if self._starting:
                raise
            self._start()
            self.proc.stdin.write(cmd + "\n")
            self.proc.stdin.flush()

    def _wait_for(self, token, timeout=30):
        t0 = time.time()
        while time.time() - t0 < timeout:
            line = self.proc.stdout.readline()
            if not line:
                if self._starting:
                    raise RuntimeError(f"{self.name} 引擎无响应")
                self._start()
                raise RuntimeError(f"{self.name} 引擎无响应, 已重启")
            if line.strip().startswith(token):
                return
        raise RuntimeError(f"{self.name} 等待 {token} 超时")

    def bestmove(self, fen, movetime_ms=800, max_depth=None):
        """同步搜索, 返回结果 dict"""
        for attempt in (0, 1):
            try:
                return self._search(fen, movetime_ms, max_depth)
            except Exception:
                if attempt:
                    raise
                self._start()
        raise RuntimeError("unreachable")

    def _search(self, fen, movetime_ms, max_depth):
        self._cmd(f"position fen {fen}")
        go = f"go movetime {int(movetime_ms)}"
        if max_depth:
            go = f"go depth {int(max_depth)}"
        self._cmd(go)
        info = {"depth": 0, "score_cp": None, "score_mate": None,
                "pv": [], "nodes": 0, "nps": 0}
        t0 = time.time()
        while True:
            line = self.proc.stdout.readline()
            if not line:
                raise RuntimeError(f"{self.name} 引擎意外退出")
            line = line.strip()
            if line.startswith("info"):
                parts = line.split()
                try:
                    if "depth" in parts and "upperbound" not in parts and "lowerbound" not in parts:
                        if "multipv" not in parts or parts[parts.index("multipv") + 1] == "1":
                            info["depth"] = int(parts[parts.index("depth") + 1])
                    if "score" in parts:
                        i = parts.index("score")
                        if parts[i + 1] == "cp":
                            info["score_cp"] = int(parts[i + 2])
                        elif parts[i + 1] == "mate":
                            info["score_mate"] = int(parts[i + 2])
                    if "pv" in parts and ("multipv" not in parts or
                                          parts[parts.index("multipv") + 1] == "1"):
                        info["pv"] = parts[parts.index("pv") + 1:]
                    if "nodes" in parts:
                        info["nodes"] = int(parts[parts.index("nodes") + 1])
                    if "nps" in parts:
                        info["nps"] = int(parts[parts.index("nps") + 1])
                except (ValueError, IndexError):
                    pass
            elif line.startswith("bestmove"):
                parts = line.split()
                bestmove = parts[1] if len(parts) > 1 else "(none)"
                ponder = None
                if "ponder" in parts:
                    ponder = parts[parts.index("ponder") + 1]
                info["bestmove"] = bestmove
                info["ponder"] = ponder
                info["time_ms"] = int((time.time() - t0) * 1000)
                return info

    def quit(self):
        try:
            self._cmd("quit")
        except Exception:
            pass
        self._kill()


class EnginePool(object):
    """引擎池: N 个 worker, FIFO 队列, 线程安全"""

    def __init__(self, engine_path, nnue_path, workers=4, threads_per_worker=4,
                 hash_mb=256):
        self.queue = queue.Queue()
        self.workers = []
        self.total = workers
        for i in range(workers):
            eng = PoolEngine(engine_path, nnue_path, threads_per_worker,
                             hash_mb, name=f"engine-{i}")
            self.workers.append(eng)
            self.queue.put(eng)

    def acquire(self, timeout=60):
        return self.queue.get(timeout=timeout)

    def release(self, eng):
        self.queue.put(eng)

    def busy(self):
        return self.total - self.queue.qsize()


POOL: EnginePool = None
STATS = {"requests": 0, "errors": 0, "total_ms": 0}


class Handler(BaseHTTPRequestHandler):
    server_version = "XiangqiCloud/" + VERSION

    def log_message(self, fmt, *args):
        sys.stderr.write("[%s] %s\n" % (time.strftime("%H:%M:%S"), fmt % args))

    def _json(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?")[0]
        if path in ("/health", "/", "/healthz"):
            self._json(200, {
                "ok": True, "service": "xiangqi-cloud", "version": VERSION,
                "workers": POOL.total, "busy": POOL.busy(),
                "requests": STATS["requests"], "errors": STATS["errors"],
                "avg_ms": STATS["total_ms"] // max(1, STATS["requests"]),
            })
        elif path == "/stats":
            self._json(200, STATS)
        else:
            self._json(404, {"ok": False, "error": "not found"})

    def do_POST(self):
        path = self.path.split("?")[0]
        if path not in ("/bestmove", "/eval", "/analyze"):
            self._json(404, {"ok": False, "error": "not found"})
            return
        try:
            n = int(self.headers.get("Content-Length", 0))
            raw = self.rfile.read(n)
        except Exception as e:
            self._json(400, {"ok": False, "error": f"read body: {e}"})
            return

        # ---- 图片一条龙: 识别 -> FEN -> bestmove ----
        if path == "/analyze":
            if not _VISION_OK:
                self._json(501, {"ok": False, "error": "vision not available"})
                return
            ctype = self.headers.get("Content-Type", "")
            my_color = "r"
            try:
                if "json" in ctype:
                    body = json.loads(raw.decode("utf-8"))
                    raw = base64.b64decode(body.get("image_b64", ""))
                    my_color = body.get("my_color", "r")
                    movetime = int(body.get("movetime", 800))
                else:
                    qs = self.path.split("?")[-1] if "?" in self.path else ""
                    movetime = 800
                    for kv in qs.split("&"):
                        if kv.startswith("my_color="):
                            my_color = kv[9:10]
                        elif kv.startswith("movetime="):
                            movetime = int(kv[9:])
            except Exception as e:
                self._json(400, {"ok": False, "error": f"bad request: {e}"})
                return
            t0 = time.time()
            try:
                det = analyze_image_bytes(raw, my_color)
            except Exception as e:
                STATS["errors"] += 1
                self._json(500, {"ok": False, "error": f"vision: {e}"})
                return
            if not det.get("ok"):
                self._json(200, det)
                return
            fen = det["fen"]
            # turn: Pikafish UCI 用 w(红)/b(黑), my_color 是 r/b
            turn = "w" if my_color == "r" else "b"
            placement = fen.split(" ", 1)[0]
            # 兵种数量修正(未知兵种占位/误分类可能产生非法 FEN, 引擎会致命退出)
            sanitized = 0
            dropped = 0
            if not placement_legal(placement):
                placement, info = sanitize_placement(placement)
                if placement is None and det.get("unknown_cells"):
                    # 某侧超 16 子: 剔除"未知兵种"位置的棋子后重试(最不可靠)
                    orient = det.get("orientation", "red-bottom")
                    cells = [(r, c) if orient == "red-bottom" else (9 - r, 8 - c)
                             for (r, c) in det["unknown_cells"]]
                    p2, dropped = drop_cells(fen.split(" ", 1)[0], cells)
                    if p2:
                        p2, info = sanitize_placement(p2)
                        if p2 is not None:
                            placement, sanitized = p2, 0
                if placement is None:
                    resp = dict(det)
                    resp.update({"bestmove": None, "sanitized": -1,
                                 "error": f"局面非法: {info}"})
                    self._json(200, resp)
                    return
            fen = placement + f" {turn} - - 0 1"
            det = dict(det)
            det["sanitized"] = sanitized
            det["dropped"] = dropped
            det["fen"] = fen
            eng = None
            try:
                eng = POOL.acquire(timeout=60)
                info = eng.bestmove(fen, movetime)
                STATS["requests"] += 1
                STATS["total_ms"] += int((time.time() - t0) * 1000)
                resp = dict(det)
                resp.update({k: info.get(k) for k in
                             ("bestmove", "ponder", "depth", "score_cp",
                              "score_mate", "pv", "time_ms")})
                # 附带着法屏幕像素坐标(移动端免本地坐标映射, 直接可点击)
                bm = info.get("bestmove")
                g = det.get("grid")
                if bm and bm not in ("(none)", "0000") and g:
                    try:
                        (r1, c1), (r2, c2) = move_to_screen(bm, det["orientation"])
                        resp["move_pts"] = {
                            "from": [g["cols_x"][c1], g["rows_y"][r1]],
                            "to": [g["cols_x"][c2], g["rows_y"][r2]],
                        }
                    except Exception:
                        pass
                self._json(200, resp)
            except queue.Empty:
                self._json(503, {"ok": False, "error": "server busy"})
            except Exception as e:
                STATS["errors"] += 1
                self._json(500, {"ok": False, "error": str(e)})
            finally:
                if eng:
                    POOL.release(eng)
            return

        # ---- bestmove / eval ----
        try:
            body = json.loads(raw.decode("utf-8") or "{}")
        except Exception as e:
            self._json(400, {"ok": False, "error": f"bad json: {e}"})
            return
        fen = body.get("fen", "").strip()
        if not fen:
            self._json(400, {"ok": False, "error": "missing fen"})
            return
        movetime = int(body.get("movetime", 800))
        movetime = max(50, min(30000, movetime))
        max_depth = body.get("depth")
        if path == "/eval":
            movetime = min(movetime, 300)
        t0 = time.time()
        eng = None
        try:
            eng = POOL.acquire(timeout=60)
            info = eng.bestmove(fen, movetime, max_depth)
            STATS["requests"] += 1
            STATS["total_ms"] += int((time.time() - t0) * 1000)
            self._json(200, dict(ok=True, **info))
        except queue.Empty:
            STATS["errors"] += 1
            self._json(503, {"ok": False, "error": "server busy"})
        except Exception as e:
            STATS["errors"] += 1
            self._json(500, {"ok": False, "error": str(e)})
        finally:
            if eng:
                POOL.release(eng)


def main():
    global POOL
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8017)
    ap.add_argument("--workers", type=int, default=max(2, (os.cpu_count() or 4) // 4))
    ap.add_argument("--threads", type=int, default=0,
                    help="每 worker 线程数(0=自动: cpu/workers)")
    ap.add_argument("--hash", type=int, default=256)
    ap.add_argument("--engine", default=DEFAULT_ENGINE)
    ap.add_argument("--nnue", default=DEFAULT_NNUE)
    args = ap.parse_args()

    if not os.path.exists(args.engine):
        print(f"[!] 引擎不存在: {args.engine}", file=sys.stderr)
        sys.exit(1)
    os.chmod(args.engine, 0o755) if os.name != "nt" else None
    threads = args.threads or max(1, (os.cpu_count() or 4) // args.workers)
    print(f"[i] 引擎: {args.engine}")
    print(f"[i] NNUE: {args.nnue} ({'存在' if os.path.exists(args.nnue) else '缺失'})")
    print(f"[i] 启动引擎池: {args.workers} worker x {threads} 线程, Hash {args.hash}MB")
    POOL = EnginePool(args.engine, args.nnue, args.workers, threads, args.hash)
    srv = ThreadingHTTPServer(("0.0.0.0", args.port), Handler)
    print(f"[i] HTTP 监听 0.0.0.0:{args.port}")
    print(f"[i] GET /health | POST /bestmove {{\"fen\":..., \"movetime\":800}}")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        for w in POOL.workers:
            w.quit()


if __name__ == "__main__":
    main()
