#!/usr/bin/env python3
"""修复 A 服务器网关的健康探测误判。

问题：check_upstream 用 '"ok":true' in body 做字符串匹配，
但上游 json.dumps 输出 '{"ok": true, ...}'（冒号后有空格），
导致健康检查永远失败，连续 3 次后熔断，所有 /bestmove 降级到 chessdb。

本脚本上传修复后的 gateway.py 并重启服务，然后做端到端验证。
"""
import os
import sys
import time

import paramiko

HOST = "47.106.203.46"
PORT = 22
USER = "root"
PWD = "QTYqin502_2"

LOCAL_GATEWAY = os.path.join(os.path.dirname(__file__), "..", "cloud-engine", "gateway.py")
REMOTE_PATH = "/opt/xiangqi-gateway/gateway.py"


def run(cli, cmd, timeout=120):
    stdin, stdout, stderr = cli.exec_command(cmd, timeout=timeout)
    out = stdout.read().decode("utf-8", errors="replace")
    err = stderr.read().decode("utf-8", errors="replace")
    code = stdout.channel.recv_exit_status()
    return code, out, err


def main():
    cli = paramiko.SSHClient()
    cli.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    cli.connect(HOST, port=PORT, username=USER, password=PWD, timeout=30)
    print(f"[connect] {USER}@{HOST}")

    # 1. 上传修复版
    sftp = cli.open_sftp()
    sftp.put(LOCAL_GATEWAY, REMOTE_PATH)
    st = sftp.stat(REMOTE_PATH)
    sftp.close()
    print(f"[upload] {REMOTE_PATH} ({st.st_size} bytes)")

    # 2. 语法检查
    code, out, err = run(cli, f"/usr/bin/python3 -m py_compile {REMOTE_PATH} && echo SYNTAX_OK")
    print(f"[syntax] {out.strip()} {err.strip()}")
    if "SYNTAX_OK" not in out:
        print("[FATAL] 语法检查失败")
        return 1

    # 3. 重启
    code, out, err = run(cli, "systemctl restart xiangqi-gateway && sleep 3 && systemctl is-active xiangqi-gateway")
    print(f"[restart] {out.strip()}")

    # 4. 本机验证上游
    code, out, err = run(cli, "curl -s -m 10 http://127.0.0.1:8019/health")
    print(f"[upstream] {out.strip()[:160]}")

    # 5. 本机验证网关健康
    code, out, err = run(cli, "curl -s -m 15 http://127.0.0.1:8018/health")
    print(f"[gateway-local] {out.strip()[:300]}")

    # 6. 本机验证网关 bestmove
    fen = "rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C5C1/9/RNBAKABNR w - - 0 1"
    payload = '{"fen":"%s","movetime":800}' % fen
    cmd = (
        "curl -s -m 30 -X POST http://127.0.0.1:8018/bestmove "
        "-H 'Content-Type: application/json' -d '%s'" % payload
    )
    code, out, err = run(cli, cmd)
    print(f"[gateway-bestmove] {out.strip()[:300]}")

    cli.close()
    print("[done]")
    return 0


if __name__ == "__main__":
    sys.exit(main())
