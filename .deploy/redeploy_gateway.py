#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把仓库里的 cloud-engine/gateway.py（含 Python 3.6 ThreadingHTTPServer 兼容补丁）
重新上传到 A 服务器并重启网关，上游指向本机 8019 的真 Pikafish。

之前服务器上的 gateway.py 被旧版覆盖，导致 `ImportError: cannot import name
'ThreadingHTTPServer'`，服务反复崩溃重启，health 显示 upstream 长期不健康。
"""
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paramiko

HOST = "47.106.203.46"
PORT = 22
USER = "root"
PWD = "QTYqin502_2"

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOCAL_GATEWAY = os.path.join(ROOT, "cloud-engine", "gateway.py")


def main():
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(HOST, port=PORT, username=USER, password=PWD, timeout=30)

    print("=== 1. 上传 gateway.py ===")
    sftp = c.open_sftp()
    sftp.put(LOCAL_GATEWAY, "/opt/xiangqi-gateway/gateway.py")
    st = sftp.stat("/opt/xiangqi-gateway/gateway.py")
    sftp.close()
    print(f"uploaded, remote size = {st.st_size} bytes")

    print("=== 2. 语法检查 ===")
    _, out, _ = c.exec_command(
        "python3 -m py_compile /opt/xiangqi-gateway/gateway.py && echo SYNTAX_OK",
        timeout=60, get_pty=True)
    print(out.read().decode("utf-8", errors="replace"))

    print("=== 3. 重启网关 ===")
    _, out, _ = c.exec_command(
        "systemctl restart xiangqi-gateway; sleep 10; "
        "systemctl is-active xiangqi-gateway; "
        "echo '--- health ---'; curl -s -m 12 http://127.0.0.1:8018/health; echo ''; "
        "echo '--- log ---'; tail -6 /var/log/xiangqi-gateway.log",
        timeout=120, get_pty=True)
    print(out.read().decode("utf-8", errors="replace"))
    c.close()


if __name__ == "__main__":
    main()
