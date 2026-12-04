#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""在 A 服务器（47.106.203.46）上部署源码编译的 Pikafish 云引擎服务。

A 是 Alibaba Cloud Linux 3 / glibc 2.32 / 2C1.8G：
  - 官方预编译二进制需要 glibc>=2.33，无法运行
  - 已从源码用 optimize=no -j1 编译成功（/opt/pikafish-src/Pikafish-master/src/pikafish）
本脚本把该二进制装到 /opt/xiangqi-pikafish/，写 systemd 单元，
监听 127.0.0.1:8019（只对网关开放，不暴露公网）。
"""
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paramiko

HOST = "47.106.203.46"
PORT = 22
USER = "root"
PWD = "QTYqin502_2"

SETUP = r"""
set -e

echo "=== 1. 目录与二进制 ==="
mkdir -p /opt/xiangqi-pikafish
SRC=/opt/pikafish-src/Pikafish-master/src
cp -f "$SRC/pikafish" /opt/xiangqi-pikafish/pikafish
cp -f "$SRC/pikafish.nnue" /opt/xiangqi-pikafish/pikafish.nnue
chmod +x /opt/xiangqi-pikafish/pikafish
ls -la /opt/xiangqi-pikafish/

echo "=== 2. 验证引擎可启动 ==="
printf 'uci\nisready\nquit\n' | timeout 30 /opt/xiangqi-pikafish/pikafish 2>&1 | grep -E 'uciok|readyok|NNUE' | head -3

echo "=== 3. 复制云引擎服务 ==="
mkdir -p /opt/xiangqi-pikafish-server
cp -f /opt/xiangqi-cloud/cloud_server.py /opt/xiangqi-pikafish-server/cloud_server.py
cp -rf /opt/xiangqi-cloud/core /opt/xiangqi-pikafish-server/ 2>/dev/null || true
cp -rf /opt/xiangqi-cloud/templates /opt/xiangqi-pikafish-server/ 2>/dev/null || true
ls /opt/xiangqi-pikafish-server/

echo "=== 4. 写 systemd ==="
cat > /etc/systemd/system/xiangqi-pikafish.service <<'UNIT'
[Unit]
Description=Xiangqi Pikafish Cloud Engine (locally built)
After=network.target

[Service]
Type=simple
WorkingDirectory=/opt/xiangqi-pikafish-server
ExecStart=/usr/bin/python3 /opt/xiangqi-pikafish-server/cloud_server.py \
  --port 8019 \
  --engine /opt/xiangqi-pikafish/pikafish \
  --nnue /opt/xiangqi-pikafish/pikafish.nnue \
  --workers 1 --threads 1 --hash 64
Restart=always
RestartSec=3
StandardOutput=journal
StandardError=journal

[Service]
LimitNOFILE=65535

[Install]
WantedBy=multi-user.target
UNIT

systemctl daemon-reload
systemctl enable xiangqi-pikafish.service
systemctl restart xiangqi-pikafish.service
sleep 6
systemctl is-active xiangqi-pikafish.service

echo "=== 4.1 只允许本机访问 8019（不暴露公网） ==="
iptables -C INPUT -p tcp --dport 8019 ! -s 127.0.0.1 -j DROP 2>/dev/null || \
  iptables -I INPUT -p tcp --dport 8019 ! -s 127.0.0.1 -j DROP
iptables -C INPUT -p tcp --dport 8019 -s 127.0.0.1 -j ACCEPT 2>/dev/null || \
  iptables -I INPUT -p tcp --dport 8019 -s 127.0.0.1 -j ACCEPT
echo "iptables rules applied"
iptables -L INPUT -n --line-numbers 2>/dev/null | grep 8019 | head -4

echo "=== 5. 健康检查 ==="
curl -s -m 10 http://127.0.0.1:8019/health || echo "health failed"
echo ""
echo "=== 6. bestmove 测试 ==="
curl -s -m 30 -X POST http://127.0.0.1:8019/bestmove \
  -H 'Content-Type: application/json' \
  -d '{"fen":"rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C5C1/9/RNBAKABNR w","movetime":1000}'
echo ""
echo "=== DONE ==="
"""


def main():
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    client.connect(HOST, port=PORT, username=USER, password=PWD, timeout=30)
    stdin, stdout, stderr = client.exec_command(SETUP, timeout=300, get_pty=True)
    out = stdout.read().decode("utf-8", errors="replace")
    err = stderr.read().decode("utf-8", errors="replace")
    print(out)
    if err.strip():
        print("--- STDERR ---")
        print(err[-3000:])
    client.close()


if __name__ == "__main__":
    main()
