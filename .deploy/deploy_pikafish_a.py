"""在服务器A上部署Pikafish云引擎(轻量)+配置systemd+更新网关指向本地Pikafish。"""
import paramiko
import io
import time

HOST = "47.106.203.46"
USER = "root"
PASSWORD = "QTYqin502_2"

# 轻量配置：1 worker, 1 thread, 64MB hash（适配2核1.8G）
CLOUD_SERVICE = """[Unit]
Description=Xiangqi Cloud Engine (Pikafish, lightweight)
After=network.target

[Service]
Type=simple
WorkingDirectory=/opt/xiangqi-cloud
ExecStart=/usr/bin/python3 /opt/xiangqi-cloud/cloud_server.py --port 8017 --workers 1 --threads 1 --hash 64 --engine /opt/xiangqi-cloud/Pikafish-Linux-x86-64 --nnue /opt/xiangqi-cloud/pikafish.nnue
Restart=always
RestartSec=5
StandardOutput=append:/var/log/xiangqi-cloud.log
StandardError=append:/var/log/xiangqi-cloud.log
LimitNOFILE=65535

[Install]
WantedBy=multi-user.target
"""

# 网关更新：上游改为本地 127.0.0.1:8017（A本地的Pikafish），不再指向B内网
GATEWAY_SERVICE = """[Unit]
Description=Xiangqi Cloud Engine Gateway
After=network.target xiangqi-cloud.service

[Service]
Type=simple
ExecStart=/usr/bin/python3 /opt/xiangqi-gateway/gateway.py --port 8018 --upstream http://127.0.0.1:8017 --health-interval 15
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
    sftp = c.open_sftp()

    # 2. 写 cloud service unit
    print("[2/5] 写入 xiangqi-cloud systemd unit (轻量配置)...")
    sftp.putfo(io.BytesIO(CLOUD_SERVICE.encode()), "/etc/systemd/system/xiangqi-cloud.service")

    # 3. 更新 gateway service unit（指向本地 127.0.0.1:8017）
    print("[3/5] 更新 xiangqi-gateway systemd unit (指向本地Pikafish)...")
    sftp.putfo(io.BytesIO(GATEWAY_SERVICE.encode()), "/etc/systemd/system/xiangqi-gateway.service")
    sftp.close()

    # 4. 启动 Pikafish 云引擎
    print("[4/5] 启动 xiangqi-cloud (Pikafish)...")
    for cmd in [
        "systemctl daemon-reload",
        "systemctl enable xiangqi-cloud",
        "systemctl restart xiangqi-cloud",
        "sleep 4",
        "systemctl is-active xiangqi-cloud",
    ]:
        run(c, cmd)

    # 5. 重启网关并验证
    print("[5/5] 重启网关并验证...")
    for cmd in ["systemctl restart xiangqi-gateway", "sleep 2"]:
        run(c, cmd)

    time.sleep(2)
    print("\n--- A 本地 Pikafish health ---")
    run(c, "curl -s -m 5 http://127.0.0.1:8017/health; echo")
    print("\n--- A 本地 Pikafish bestmove 测试 ---")
    run(c, """curl -s -m 15 -X POST http://127.0.0.1:8017/bestmove -H 'Content-Type: application/json' -d '{"fen":"rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C5C1/9/RNBAKABNR w - - 0 1","movetime":800}'; echo""")
    print("\n--- 经网关 bestmove 测试 ---")
    run(c, """curl -s -m 15 -X POST http://127.0.0.1:8018/bestmove -H 'Content-Type: application/json' -d '{"fen":"rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C5C1/9/RNBAKABNR w - - 0 1","movetime":800}'; echo""")
    print("\n--- 网关 health ---")
    run(c, "curl -s -m 5 http://127.0.0.1:8018/health; echo")
    print("\n--- 公网访问测试 ---")
    run(c, "curl -s -m 5 http://47.106.203.46:8018/health; echo")

    c.close()
    print("\n[OK] A 节点 Pikafish+网关部署完成")


def run(c, cmd):
    _, o, e = c.exec_command(cmd, timeout=60)
    out = o.read().decode("utf-8", errors="replace")
    err = e.read().decode("utf-8", errors="replace")
    if out.strip(): print("  $ %s\n%s" % (cmd, out.rstrip()))
    if err.strip(): print("  ! %s" % err.rstrip())


if __name__ == "__main__":
    main()
