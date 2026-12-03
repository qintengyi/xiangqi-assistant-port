"""部署云引擎网关到服务器A (47.106.203.46)。
上传 gateway.py + xiangqi-gateway.service + nginx 配置，启动服务。
"""
import paramiko
import os
import sys
import time

HOST = "47.106.203.46"
PORT = 22
USER = "root"
PASSWORD = "QTYqin502_2"
LOCAL_GATEWAY = r"C:\Users\Administrator\Desktop\象棋移植\cloud-engine\gateway.py"

SERVICE_UNIT = """[Unit]
Description=Xiangqi Cloud Engine Gateway
After=network.target

[Service]
Type=simple
ExecStart=/usr/bin/python3 /opt/xiangqi-gateway/gateway.py --port 8018 --upstream http://192.168.1.9:8017 --health-interval 15
Restart=always
RestartSec=5
StandardOutput=append:/var/log/xiangqi-gateway.log
StandardError=append:/var/log/xiangqi-gateway.log
LimitNOFILE=65535

[Install]
WantedBy=multi-user.target
"""

NGINX_CONF = """# 象棋云引擎网关 - Nginx 反代
upstream xiangqi_gateway {
    server 127.0.0.1:8018;
    keepalive 32;
}

server {
    listen 8018;
    server_name _;

    # 超大 movetime 请求需要长超时
    proxy_connect_timeout 5s;
    proxy_send_timeout 30s;
    proxy_read_timeout 30s;

    # health 不记日志
    location = /health { proxy_pass http://xiangqi_gateway; access_log off; }
    location = / { proxy_pass http://xiangqi_gateway; access_log off; }
    location = /healthz { proxy_pass http://xiangqi_gateway; access_log off; }

    location / {
        proxy_pass http://xiangqi_gateway;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header Connection "";
        proxy_buffering off;
    }
}
"""


def main():
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    print("[1/6] 连接服务器A %s..." % HOST)
    client.connect(hostname=HOST, port=PORT, username=USER, password=PASSWORD, timeout=15, allow_agent=False, look_for_keys=False)

    sftp = client.open_sftp()

    # 2. 创建目录、上传 gateway.py
    print("[2/6] 创建目录并上传 gateway.py...")
    for cmd in [
        "mkdir -p /opt/xiangqi-gateway",
        "rm -f /opt/xiangqi-gateway/gateway.py",
    ]:
        run(client, cmd)
    sftp.put(LOCAL_GATEWAY, "/opt/xiangqi-gateway/gateway.py")
    sftp.chmod("/opt/xiangqi-gateway/gateway.py", 0o755)

    # 3. 写 systemd unit
    print("[3/6] 写入 systemd unit...")
    write_remote(sftp, SERVICE_UNIT, "/etc/systemd/system/xiangqi-gateway.service")

    # 4. 写 nginx 配置（实际我们用 8018 端口直接跑 python 网关，nginx 这层可选；
    #    但保留配置以备需要 TLS 或更大并发时启用）
    print("[4/6] 写入 nginx 配置(备用)...")
    write_remote(sftp, NGINX_CONF, "/etc/nginx/conf.d/xiangqi-gateway.conf")

    # 5. 启动服务
    print("[5/6] 启动 xiangqi-gateway 服务...")
    for cmd in [
        "systemctl daemon-reload",
        "systemctl enable xiangqi-gateway",
        "systemctl restart xiangqi-gateway",
        "sleep 2",
        "systemctl is-active xiangqi-gateway",
    ]:
        run(client, cmd)

    # 6. 验证
    print("[6/6] 验证服务...")
    time.sleep(2)
    run(client, "curl -s -m 5 http://127.0.0.1:8018/health; echo")
    run(client, "curl -s -m 5 http://127.0.0.1:8018/nodes; echo")
    print("--- bestmove 测试(经网关→B的Pikafish) ---")
    run(client, """curl -s -m 15 -X POST http://127.0.0.1:8018/bestmove -H 'Content-Type: application/json' -d '{"fen":"rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C5C1/9/RNBAKABNR w - - 0 1","movetime":500}'; echo""")

    sftp.close()
    client.close()
    print("\n[OK] 网关部署完成。公网地址: http://47.106.203.46:8018")


def run(client, cmd):
    stdin, stdout, stderr = client.exec_command(cmd, timeout=60)
    out = stdout.read().decode("utf-8", errors="replace")
    err = stderr.read().decode("utf-8", errors="replace")
    rc = stdout.channel.recv_exit_status()
    if out.strip():
        print("  $ %s\n%s" % (cmd, out.rstrip()))
    if err.strip():
        print("  ! stderr: %s" % err.rstrip())
    return rc


def write_remote(sftp, content, remote_path):
    import io
    sftp.putfo(io.BytesIO(content.encode("utf-8")), remote_path)


if __name__ == "__main__":
    main()
