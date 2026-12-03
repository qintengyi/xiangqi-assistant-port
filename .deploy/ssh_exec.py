"""SSH 执行器：支持密码和密钥两种认证，用于象棋云引擎部署。
用法：
  python ssh_exec.py <host> <port> <user> <password_or_keypath> "<command>"
  若 password_or_keypath 以 .pem/.key 结尾视为私钥路径，否则视为密码。
"""
import sys
import paramiko


def run(host, port, user, cred, command, timeout=60):
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    is_key = cred.lower().endswith(('.pem', '.key', '.ppk')) or cred.startswith('-----BEGIN')
    try:
        if is_key:
            pkey = paramiko.RSAKey.from_private_key(open(cred)) if not cred.startswith('-----BEGIN') else paramiko.RSAKey(data=cred.encode())
            client.connect(hostname=host, port=int(port), username=user, pkey=pkey, timeout=15, allow_agent=False, look_for_keys=False)
        else:
            client.connect(hostname=host, port=int(port), username=user, password=cred, timeout=15, allow_agent=False, look_for_keys=False)
    except Exception as e:
        print(f"[CONNECT FAIL] {host}:{port} as {user}: {e}", file=sys.stderr)
        return 1

    try:
        stdin, stdout, stderr = client.exec_command(command, timeout=timeout, get_pty=False)
        out = stdout.read().decode('utf-8', errors='replace')
        err = stderr.read().decode('utf-8', errors='replace')
        rc = stdout.channel.recv_exit_status()
        sys.stdout.write(out)
        if err.strip():
            sys.stderr.write(err)
        return rc
    finally:
        client.close()


if __name__ == "__main__":
    if len(sys.argv) < 6:
        print("用法: python ssh_exec.py <host> <port> <user> <password_or_keypath> <command>", file=sys.stderr)
        sys.exit(2)
    sys.exit(run(sys.argv[1], int(sys.argv[2]), sys.argv[3], sys.argv[4], sys.argv[5], timeout=int(sys.argv[6]) if len(sys.argv) > 6 else 60))
