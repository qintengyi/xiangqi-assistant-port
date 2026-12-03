"""从B下载Pikafish二进制+nnue+cloud_server.py到本地，再上传到A。
B: 192.168.1.9 (内网，本机可直接SSH)
A: 47.106.203.46 (paramiko密码登录)
"""
import paramiko
import os
import sys

B_HOST = "192.168.1.9"
B_USER = "root"
# B用密钥登录（前面BatchMode成功）
A_HOST = "47.106.203.46"
A_USER = "root"
A_PASS = "QTYqin502_2"

LOCAL_DIR = r"C:\Users\Administrator\Desktop\象棋移植\.deploy\transfer"
os.makedirs(LOCAL_DIR, exist_ok=True)

FILES = [
    "/opt/xiangqi-cloud/Pikafish-Linux-x86-64",
    "/opt/xiangqi-cloud/pikafish.nnue",
    "/opt/xiangqi-cloud/cloud_server.py",
]


def main():
    # 1. 从B下载到本地
    print("[1/4] 从B下载文件到本地...")
    b = paramiko.SSHClient()
    b.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    b.connect(B_HOST, port=22, username=B_USER, timeout=15)
    bsftp = b.open_sftp()
    for remote in FILES:
        name = os.path.basename(remote)
        local = os.path.join(LOCAL_DIR, name)
        size = bsftp.stat(remote).st_size
        print("  下载 %s (%.1f MB)..." % (name, size / 1048576))
        bsftp.get(remote, local)
        assert os.path.getsize(local) == size, "size mismatch"
        print("  OK %d bytes" % size)
    bsftp.close()
    b.close()

    # 2. 连接A
    print("[2/4] 连接A并创建目录...")
    a = paramiko.SSHClient()
    a.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    a.connect(A_HOST, port=22, username=A_USER, password=A_PASS, timeout=15, allow_agent=False, look_for_keys=False)
    _, o, _ = a.exec_command("mkdir -p /opt/xiangqi-cloud && echo OK")
    print("  " + o.read().decode().strip())
    asftp = a.open_sftp()

    # 3. 上传到A
    print("[3/4] 上传文件到A...")
    for remote in FILES:
        name = os.path.basename(remote)
        local = os.path.join(LOCAL_DIR, name)
        size = os.path.getsize(local)
        print("  上传 %s (%.1f MB)..." % (name, size / 1048576))
        asftp.put(local, "/opt/xiangqi-cloud/" + name)
    asftp.chmod("/opt/xiangqi-cloud/Pikafish-Linux-x86-64", 0o755)
    asftp.close()

    # 4. 验证
    print("[4/4] 验证A上的文件...")
    _, o, e = a.exec_command("ls -la /opt/xiangqi-cloud/ && file /opt/xiangqi-cloud/Pikafish-Linux-x86-64")
    print(o.read().decode())
    a.close()
    print("[OK] 传输完成")


if __name__ == "__main__":
    main()
