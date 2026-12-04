#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""修复 A 上 cloud_server.py 对 Python 3.6 的兼容性。

Python 3.6 的 subprocess.Popen 不支持 text= 关键字，
用 universal_newlines=True 替代（等价于 text=True）。
另外 python3.6 也不支持 f-string 里的 = 说明符等新语法，这里仅处理 Popen。
"""
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paramiko

HOST = "47.106.203.46"
PORT = 22
USER = "root"
PWD = "QTYqin502_2"

FIX = r"""
python3 - <<'PYEOF'
import io, re, sys

path = "/opt/xiangqi-pikafish-server/cloud_server.py"
src = io.open(path, encoding="utf-8").read()

# 1) text=True  ->  universal_newlines=True （Python 3.6 兼容）
before = src
src = src.replace("text=True", "universal_newlines=True")

# 2) 该服务器 python 为 3.6，f-string 中嵌套引号需谨慎：
#    把 f"setoption name EvalFile value {self.nnue_path}" 保持不变即可（3.6 支持）

if src != before:
    io.open(path, "w", encoding="utf-8").write(src)
    print("patched: text=True -> universal_newlines=True")
else:
    print("no change needed")
PYEOF

echo "=== restart ==="
systemctl restart xiangqi-pikafish.service
sleep 12
systemctl is-active xiangqi-pikafish.service
echo "=== log tail ==="
journalctl -u xiangqi-pikafish -n 15 --no-pager | tail -12
echo "=== health ==="
curl -s -m 10 http://127.0.0.1:8019/health
echo ""
echo "=== bestmove ==="
curl -s -m 40 -X POST http://127.0.0.1:8019/bestmove \
  -H 'Content-Type: application/json' \
  -d '{"fen":"rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C5C1/9/RNBAKABNR w","movetime":1000}'
echo ""
"""


def main():
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    client.connect(HOST, port=PORT, username=USER, password=PWD, timeout=30)
    stdin, stdout, stderr = client.exec_command(FIX, timeout=180, get_pty=True)
    print(stdout.read().decode("utf-8", errors="replace"))
    err = stderr.read().decode("utf-8", errors="replace")
    if err.strip():
        print("--- STDERR ---")
        print(err[-2000:])
    client.close()


if __name__ == "__main__":
    main()
