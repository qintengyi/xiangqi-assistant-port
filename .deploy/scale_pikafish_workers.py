#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 A 上的 Pikafish 引擎池从 1 worker 提升到 2 workers。

原因：单 worker 时 `/health` 会排在 `/bestmove`（1 秒搜索）之后，
健康检查容易超时 → 连续 3 次失败 → 网关熔断 → 所有请求降级到 chessdb。
2 个 worker 可以并行服务健康检查与搜索请求。

内存约束：A 只有 1.8GB，每 worker Hash 32MB（原 64MB），
NNUE 约 60MB 常驻，2 worker 总占用仍可控。
"""
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paramiko

HOST = "47.106.203.46"
PORT = 22
USER = "root"
PWD = "QTYqin502_2"

RUN = r"""
set -e

echo "=== 1. 更新 systemd（2 workers, 每 worker Hash 32MB） ==="
sed -i 's/--workers 1 --threads 1 --hash 64/--workers 2 --threads 1 --hash 32/' \
  /etc/systemd/system/xiangqi-pikafish.service
grep -E "ExecStart" /etc/systemd/system/xiangqi-pikafish.service

systemctl daemon-reload
systemctl restart xiangqi-pikafish.service
sleep 15
systemctl is-active xiangqi-pikafish.service

echo "=== 2. 引擎池状态 ==="
curl -s -m 12 http://127.0.0.1:8019/health
echo ""

echo "=== 3. 并发验证（同时 3 个请求，确认不互相阻塞） ==="
for i in 1 2 3; do
  ( curl -s -m 40 -X POST http://127.0.0.1:8019/bestmove \
      -H 'Content-Type: application/json' \
      -d '{"fen":"rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C5C1/9/RNBAKABNR w","movetime":800}' \
      | head -c 160; echo " [req$i]" ) &
done
wait

echo ""
echo "=== 4. 内存占用 ==="
free -m | head -2
ps aux | grep -E 'pikafish$' | grep -v grep | awk '{print "  pikafish RSS:", $6/1024 " MB"}'

echo "=== 5. 重启网关 ==="
systemctl restart xiangqi-gateway.service
sleep 10
curl -s -m 12 http://127.0.0.1:8018/health
echo ""
echo "=== 6. 外网链路 bestmove ==="
curl -s -m 40 -X POST http://127.0.0.1:8018/bestmove \
  -H 'Content-Type: application/json' \
  -d '{"fen":"rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C5C1/9/RNBAKABNR w","movetime":1000}'
echo ""
echo "=== DONE ==="
"""


def main():
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(HOST, port=PORT, username=USER, password=PWD, timeout=30)
    _, out, err = c.exec_command(RUN, timeout=300, get_pty=True)
    print(out.read().decode("utf-8", errors="replace"))
    e = err.read().decode("utf-8", errors="replace")
    if e.strip():
        print("--- STDERR ---")
        print(e[-1500:])
    c.close()


if __name__ == "__main__":
    main()
