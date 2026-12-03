"""更新A上的gateway.py(修复null字节+chessdb兜底)，停掉跑不了的Pikafish服务，
   让A专注做网关+chessdb代理。Pikafish主力由B承担。"""
import paramiko
import io
import time

HOST = "47.106.203.46"
USER = "root"
PASSWORD = "QTYqin502_2"

LOCAL_GATEWAY = r"C:\Users\Administrator\Desktop\象棋移植\cloud-engine\gateway.py"
LOCAL_CLOUD = r"C:\Users\Administrator\Desktop\象棋移植\cloud-engine\cloud_server.py"

# 网关上游指向B（局域网，同网段客户端可达）；A做chessdb兜底
# 注意：A在公网，B在内网192.168.1.9，A无法直连B。所以A的网关上游health会失败，
# 但/health仍返回ok（网关自身健康），/bestmove会走chessdb兜底。
# 同局域网客户端应优先直连B:8017。
GATEWAY_SERVICE = """[Unit]
Description=Xiangqi Cloud Engine Gateway
After=network.target

[Service]
Type=simple
ExecStart=/usr/bin/python3 /opt/xiangqi-gateway/gateway.py --port 8018 --upstream http://192.168.1.9:8017 --health-interval 30
Restart=always
RestartSec=5
StandardOutput=append:/var/log/xiangqi-gateway.log
StandardError=append:/var/log/xiangqi-gateway.log
LimitNOFILE=65535

[Install]
WantedBy=multi-user.target
"""


def main():
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    print("[1/5] 连接A...")
    c.connect(HOST, port=22, username=USER, password=PASSWORD, timeout=15, allow_agent=False, look_for_keys=False)

    # 停掉跑不了的Pikafish服务（glibc不够），但保留二进制文件供未来OS升级后使用
    print("[2/5] 停止A上的Pikafish服务(glibc版本不足，无法运行)...")
    for cmd in ["systemctl stop xiangqi-cloud", "systemctl disable xiangqi-cloud"]:
        run(c, cmd)

    # 上传修复后的gateway.py和cloud_server.py
    print("[3/5] 上传修复后的gateway.py...")
    sftp = c.open_sftp()
    sftp.put(LOCAL_GATEWAY, "/opt/xiangqi-gateway/gateway.py")
    sftp.chmod("/opt/xiangqi-gateway/gateway.py", 0o755)
    # 同步cloud_server.py到A（备用，虽然A跑不了Pikafish）
    sftp.put(LOCAL_CLOUD, "/opt/xiangqi-cloud/cloud_server.py")
    # 更新gateway systemd unit
    sftp.putfo(io.BytesIO(GATEWAY_SERVICE.encode()), "/etc/systemd/system/xiangqi-gateway.service")
    sftp.close()

    print("[4/5] 重启网关...")
    for cmd in ["systemctl daemon-reload", "systemctl restart xiangqi-gateway", "sleep 2", "systemctl is-active xiangqi-gateway"]:
        run(c, cmd)

    print("[5/5] 验证...")
    time.sleep(2)
    print("\n--- 网关 health (公网) ---")
    run(c, "curl -s -m 5 http://47.106.203.46:8018/health; echo")
    print("\n--- bestmove 经网关(chessdb兜底) ---")
    run(c, """curl -s -m 15 -X POST http://47.0.0.1:8018/bestmove -H 'Content-Type: application/json' -d '{"fen":"rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C5C1/9/RNBAKABNR w - - 0 1","movetime":800}'; echo""")
    run(c, """curl -s -m 15 -X POST http://47.106.203.46:8018/bestmove -H 'Content-Type: application/json' -d '{"fen":"rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C5C1/9/RNBAKABNR w - - 0 1","movetime":800}'; echo""")
    print("\n--- cdb 代理(多着法) ---")
    run(c, """curl -s -m 10 -X POST http://47.106.203.46:8018/cdb -H 'Content-Type: application/json' -d '{"board":"rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C5C1/9/RNBAKABNR w - - 0 1"}'; echo""")
    c.close()
    print("\n[OK] A 网关修复完成")


def run(c, cmd):
    _, o, e = c.exec_command(cmd, timeout=60)
    out = o.read().decode("utf-8", errors="replace")
    err = e.read().decode("utf-8", errors="replace")
    if out.strip(): print("  $ %s\n%s" % (cmd, out.rstrip()))
    if err.strip(): print("  ! %s" % err.rstrip())


if __name__ == "__main__":
    main()
