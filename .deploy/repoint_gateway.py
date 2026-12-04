#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 A 网关的上游从不可达的内网 B(192.168.1.9:8017)
改为 A 本机源码编译的 Pikafish(127.0.0.1:8019)。

背景：A 位于阿里云公网，无法路由到用户家里的 192.168.1.9，
导致 gateway 的 upstream_healthy 长期为 false、失败 360+ 次，
所有请求都走 chessdb 兜底（depth 0，非皮卡鱼）。
现在 A 本机已有真引擎，改为本机上游，公网即可获得皮卡鱼结果。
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

cat > /etc/systemd/system/xiangqi-gateway.service <<'UNIT'
[Unit]
Description=Xiangqi Cloud Engine Gateway
After=network.target xiangqi-pikafish.service
Wants=xiangqi-pikafish.service

[Service]
Type=simple
ExecStart=/usr/bin/python3 /opt/xiangqi-gateway/gateway.py --port 8018 --upstream http://127.0.0.1:8019 --health-interval 30
Restart=always
RestartSec=5
StandardOutput=append:/var/log/xiangqi-gateway.log
StandardError=append:/var/log/xiangqi-gateway.log
LimitNOFILE=65535

[Install]
WantedBy=multi-user.target
UNIT

systemctl daemon-reload
systemctl restart xiangqi-gateway.service
sleep 8
systemctl is-active xiangqi-gateway.service

echo "=== health (upstream 应为 healthy) ==="
curl -s -m 12 http://127.0.0.1:8018/health
echo ""

echo "=== bestmove (应返回 source=pikafish, depth>0) ==="
curl -s -m 40 -X POST http://127.0.0.1:8018/bestmove \
  -H 'Content-Type: application/json' \
  -d '{"fen":"rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C5C1/9/RNBAKABNR w","movetime":1200}'
echo ""
"""


def main():
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(HOST, port=PORT, username=USER, password=PWD, timeout=30)
    _, out, err = c.exec_command(RUN, timeout=180, get_pty=True)
    print(out.read().decode("utf-8", errors="replace"))
    e = err.read().decode("utf-8", errors="replace")
    if e.strip():
        print("--- STDERR ---")
        print(e[-2000:])
    c.close()


if __name__ == "__main__":
    main()
