# -*- coding: utf-8 -*-
"""
gateway.py — 象棋云引擎网关 (部署在公网节点 47.106.203.46)

职责：
  1. 反向代理 Pikafish 云引擎请求到内网主力节点 (192.168.1.9:8017)
  2. 主力节点不可用时，自动故障转移到 chessdb.cn 公开云库
  3. chessdb.cn 请求代理 + 内存缓存（抗网络波动、降延迟）
  4. /health 返回自身+上游健康状态
  5. /nodes 返回节点列表（客户端用于发现可用节点）

仅依赖 Python 标准库，兼容 Python 3.6+。

端点：
  GET  /health            健康检查
  GET  /nodes             节点发现 {nodes:[{url,role,healthy}]}
  POST /bestmove          {fen, movetime?} -> {ok, bestmove, ...}  (优先 Pikafish, 失败转 cdb)
  GET  /cdb?board=<FEN>   chessdb.cn 代理 (带缓存)
  POST /cdb               {board:<FEN>} -> chessdb 原始多着法列表

运行: python3 gateway.py --port 8018 --upstream http://192.168.1.9:8017
"""
import argparse
import json
import sys
import threading
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
try:
    from http.server import ThreadingHTTPServer
except ImportError:
    # Python 3.6 兼容
    from socketserver import ThreadingMixIn
    class ThreadingHTTPServer(ThreadingMixIn, HTTPServer):
        daemon_threads = True

VERSION = "1.0.0"
CDB_URL = "http://www.chessdb.cn/chessdb.php"

# ---- 上游状态 ----
class UpstreamState:
    def __init__(self):
        self.lock = threading.Lock()
        self.healthy = True
        self.last_check = 0.0
        self.fail_until = 0.0          # 熔断到该时刻
        self.success_streak = 0
        self.fail_streak = 0
        self.total = 0
        self.fail = 0

UPSTREAM = UpstreamState()
STATS = {"requests": 0, "errors": 0, "pika_hits": 0, "cdb_hits": 0, "cdb_cache_hits": 0}

# ---- chessdb 内存缓存 ----
class CdbCache:
    def __init__(self, max_size=2000, ttl=3600):
        self.lock = threading.Lock()
        self.store = {}  # key -> (value, expire_at)
        self.max_size = max_size
        self.ttl = ttl

    def get(self, key):
        with self.lock:
            ent = self.store.get(key)
            if not ent:
                return None
            v, exp = ent
            if time.time() > exp:
                self.store.pop(key, None)
                return None
            return v

    def set(self, key, value):
        with self.lock:
            if len(self.store) >= self.max_size:
                # 简单淘汰：删最早过期的一半
                items = sorted(self.store.items(), key=lambda kv: kv[1][1])
                for k, _ in items[: self.max_size // 2]:
                    self.store.pop(k, None)
            self.store[key] = (value, time.time() + self.ttl)

CDB_CACHE = CdbCache()


def http_request(url, data=None, timeout=5, method="GET"):
    """简易 HTTP 请求，返回 (status, body_text) 或 raise。"""
    req = urllib.request.Request(url, method=method)
    if data is not None:
        if isinstance(data, (dict, list)):
            data = json.dumps(data).encode("utf-8")
        elif isinstance(data, str):
            data = data.encode("utf-8")
        req.add_header("Content-Type", "application/json")
        req.data = data
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", errors="replace")
            return resp.status, body
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace") if e.fp else ""
        return e.code, body
    except Exception:
        raise


def check_upstream(upstream_url):
    """健康探测上游 Pikafish 节点。

    注意：上游引擎池 worker 数有限，`/health` 会排在 `go movetime` 之后再响应。
    单 worker + 1 秒搜索时，3 秒超时极易误判为故障，进而连续 3 次失败触发熔断，
    把后续请求全部降级到 chessdb（source=chessdb, depth=0）——这正是曾经的现象。
    因此超时放宽到 8 秒，且熔断冷却缩短为 10 秒，避免长时间误降级。
    """
    try:
        st, body = http_request(upstream_url + "/health", timeout=8)
        # 必须用 JSON 解析判断，不能做字符串包含匹配：
        # 上游 json.dumps 默认输出 '{"ok": true, ...}'，冒号后有空格，
        # 用 '"ok":true' in body 会永远为 False，导致上游始终被判为不可用，
        # 所有请求都被降级到 chessdb（这正是线上长期 source=chessdb 的真凶）。
        ok = False
        if st == 200:
            try:
                parsed = json.loads(body)
                ok = bool(parsed.get("ok"))
            except (ValueError, AttributeError):
                ok = False
        with UPSTREAM.lock:
            UPSTREAM.last_check = time.time()
            UPSTREAM.total += 1
            if ok:
                UPSTREAM.healthy = True
                UPSTREAM.fail_until = 0
                UPSTREAM.success_streak += 1
                UPSTREAM.fail_streak = 0
            else:
                UPSTREAM.fail += 1
                UPSTREAM.fail_streak += 1
                UPSTREAM.success_streak = 0
                # 连续3次失败，熔断10秒（原 30 秒过长，期间所有请求都走兜底）
                if UPSTREAM.fail_streak >= 3:
                    UPSTREAM.healthy = False
                    UPSTREAM.fail_until = time.time() + 10
        return ok
    except Exception:
        with UPSTREAM.lock:
            UPSTREAM.fail += 1
            UPSTREAM.fail_streak += 1
            UPSTREAM.success_streak = 0
            UPSTREAM.last_check = time.time()
            if UPSTREAM.fail_streak >= 3:
                UPSTREAM.healthy = False
                UPSTREAM.fail_until = time.time() + 10
        return False


def upstream_available():
    with UPSTREAM.lock:
        if not UPSTREAM.healthy and time.time() < UPSTREAM.fail_until:
            return False
        return True


def query_pikafish(upstream_url, fen, movetime):
    """请求上游 Pikafish，失败返回 None。"""
    if not upstream_available():
        # 异步触发一次健康检查，但不阻塞当前请求
        threading.Thread(target=check_upstream, args=(upstream_url,), daemon=True).start()
        return None
    try:
        st, body = http_request(upstream_url + "/bestmove", data={"fen": fen, "movetime": movetime}, timeout=movetime / 1000.0 + 6, method="POST")
        if st == 200:
            obj = json.loads(body)
            if obj.get("ok") and obj.get("bestmove"):
                with UPSTREAM.lock:
                    UPSTREAM.healthy = True
                    UPSTREAM.fail_until = 0
                    UPSTREAM.success_streak += 1
                    UPSTREAM.fail_streak = 0
                return obj
        # 5xx 视为上游故障
        with UPSTREAM.lock:
            UPSTREAM.fail_streak += 1
            if UPSTREAM.fail_streak >= 3:
                UPSTREAM.healthy = False
                UPSTREAM.fail_until = time.time() + 10
        return None
    except Exception:
        with UPSTREAM.lock:
            UPSTREAM.fail_streak += 1
            if UPSTREAM.fail_streak >= 3:
                UPSTREAM.healthy = False
                UPSTREAM.fail_until = time.time() + 10
        return None


def query_chessdb(fen, action="queryall"):
    """查询 chessdb.cn，带内存缓存。返回原始响应文本或 None。"""
    key = action + "|" + fen
    cached = CDB_CACHE.get(key)
    if cached is not None:
        STATS["cdb_cache_hits"] += 1
        return cached
    board = urllib.parse.quote(fen)
    url = CDB_URL + "?action=" + action + "&board=" + board
    try:
        st, body = http_request(url, timeout=5)
        if st == 200 and body and "unknown" not in body[:20]:
            CDB_CACHE.set(key, body)
            return body
        return body if st == 200 else None
    except Exception:
        return None


def parse_cdb_response(text):
    """把 chessdb 的 'move:b0c2,score:1,...|move:...' 解析成结构化列表。"""
    if not text:
        return []
    moves = []
    for seg in text.split("|"):
        seg = seg.strip()
        if not seg or seg == "unknown" or seg == "nobestmove":
            continue
        d = {}
        for kv in seg.split(","):
            if ":" in kv:
                k, v = kv.split(":", 1)
                d[k.strip()] = v.strip()
        if "move" in d:
            moves.append(d)
    return moves


class Handler(BaseHTTPRequestHandler):
    server_version = "XiangqiGateway/" + VERSION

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
            with UPSTREAM.lock:
                healthy = UPSTREAM.healthy
                fail_streak = UPSTREAM.fail_streak
                success_streak = UPSTREAM.success_streak
                total = UPSTREAM.total
                fail = UPSTREAM.fail
            self._json(200, {
                "ok": True, "service": "xiangqi-gateway", "version": VERSION,
                "upstream_healthy": healthy, "upstream_fail_streak": fail_streak,
                "upstream_success_streak": success_streak,
                "upstream_checks": total, "upstream_fails": fail,
                "stats": STATS,
            })
        elif path == "/nodes":
            with UPSTREAM.lock:
                up_ok = UPSTREAM.healthy
            self._json(200, {"nodes": [
                {"url": "http://47.106.203.46:8018", "role": "gateway", "healthy": True},
                {"url": self.server.upstream_url, "role": "pikafish-primary", "healthy": up_ok},
            ]})
        elif path == "/cdb":
            qs = urllib.parse.parse_qs(self.path.split("?", 1)[-1] if "?" in self.path else "")
            fen = (qs.get("board", [""])[0]).strip()
            if not fen:
                self._json(400, {"ok": False, "error": "missing board param"})
                return
            text = query_chessdb(fen)
            if text is None:
                STATS["errors"] += 1
                self._json(502, {"ok": False, "error": "chessdb unreachable"})
                return
            STATS["cdb_hits"] += 1
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Access-Control-Allow-Origin", "*")
            b = text.encode("utf-8")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)
        else:
            self._json(404, {"ok": False, "error": "not found"})

    def do_POST(self):
        path = self.path.split("?")[0]
        if path not in ("/bestmove", "/cdb", "/eval", "/analyze"):
            self._json(404, {"ok": False, "error": "not found"})
            return
        try:
            n = int(self.headers.get("Content-Length", 0))
            raw = self.rfile.read(n)
        except Exception as e:
            self._json(400, {"ok": False, "error": "read body: %s" % e})
            return

        # /eval 与 /analyze 直接透传给上游引擎池，保持接口与 cloud_server 一致
        if path in ("/eval", "/analyze"):
            if not upstream_available():
                threading.Thread(target=check_upstream, args=(self.server.upstream_url,), daemon=True).start()
                self._json(503, {"ok": False, "error": "engine upstream unavailable"})
                return
            try:
                st, body = http_request(
                    self.server.upstream_url + path,
                    data=raw.decode("utf-8", errors="replace"),
                    timeout=12,
                    method="POST",
                )
                try:
                    obj = json.loads(body)
                except ValueError:
                    obj = {"ok": False, "error": "bad upstream response"}
                if st == 200 and obj.get("ok"):
                    obj["source"] = "pikafish"
                self._json(st, obj)
            except Exception as e:
                STATS["errors"] += 1
                self._json(502, {"ok": False, "error": "upstream: %s" % e})
            return

        if path == "/cdb":
            try:
                body = json.loads(raw.decode("utf-8") or "{}")
            except Exception as e:
                self._json(400, {"ok": False, "error": "bad json: %s" % e})
                return
            fen = body.get("board", "").strip()
            if not fen:
                self._json(400, {"ok": False, "error": "missing board"})
                return
            text = query_chessdb(fen)
            if text is None:
                self._json(502, {"ok": False, "error": "chessdb unreachable"})
                return
            moves = parse_cdb_response(text)
            STATS["cdb_hits"] += 1
            self._json(200, {"ok": True, "source": "chessdb", "moves": moves, "raw": text})
            return

        # /bestmove：优先 Pikafish，失败转 chessdb
        try:
            body = json.loads(raw.decode("utf-8") or "{}")
        except Exception as e:
            self._json(400, {"ok": False, "error": "bad json: %s" % e})
            return
        fen = body.get("fen", "").strip()
        if not fen:
            self._json(400, {"ok": False, "error": "missing fen"})
            return
        movetime = int(body.get("movetime", 800))
        movetime = max(50, min(10000, movetime))
        STATS["requests"] += 1

        # 1) Pikafish 主路径
        pika = query_pikafish(self.server.upstream_url, fen, movetime)
        if pika:
            STATS["pika_hits"] += 1
            pika["source"] = "pikafish"
            self._json(200, pika)
            return

        # 2) chessdb 兜底
        text = query_chessdb(fen, action="querybest")
        best = None
        if text:
            # chessdb 响应可能带 null 字节/换行，清理
            text = text.strip().rstrip("\x00").strip()
            if text.startswith("move:"):
                # move:b0c2,score:1,...  取第一个 move 字段
                first_seg = text.split("|")[0].strip()
                best = first_seg.split(",", 1)[0].split(":", 1)[1].strip()
            elif text and text not in ("unknown", "nobestmove"):
                best = text.split(",")[0].replace("move:", "").strip()
            # 清理可能的尾部 null/空白
            if best:
                best = best.rstrip("\x00").strip()
        if best and best not in ("unknown", "nobestmove", "(none)", ""):
            STATS["cdb_hits"] += 1
            self._json(200, {"ok": True, "bestmove": best, "source": "chessdb",
                             "depth": 0, "score_cp": None, "score_mate": None,
                             "pv": [best], "time_ms": 0})
            return

        # 3) 都失败
        STATS["errors"] += 1
        self._json(503, {"ok": False, "error": "all backends failed",
                         "upstream_healthy": upstream_available()})


def health_check_loop(upstream_url, interval=15):
    while True:
        try:
            check_upstream(upstream_url)
        except Exception:
            pass
        time.sleep(interval)


class GatewayServer(ThreadingHTTPServer):
    daemon_threads = True
    upstream_url = "http://192.168.1.9:8017"

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8018)
    ap.add_argument("--upstream", default="http://192.168.1.9:8017",
                    help="上游 Pikafish 节点 URL")
    ap.add_argument("--health-interval", type=int, default=15)
    args = ap.parse_args()

    GatewayServer.upstream_url = args.upstream
    # 启动前先探测一次
    check_upstream(args.upstream)

    t = threading.Thread(target=health_check_loop, args=(args.upstream, args.health_interval), daemon=True)
    t.start()

    srv = GatewayServer(("0.0.0.0", args.port), Handler)
    print("[i] 象棋云引擎网关 v%s" % VERSION)
    print("[i] 上游: %s" % args.upstream)
    print("[i] 监听 0.0.0.0:%d" % args.port)
    print("[i] GET /health /nodes /cdb?board=FEN | POST /bestmove /cdb")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
