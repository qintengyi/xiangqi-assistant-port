# -*- coding: utf-8 -*-
"""把修复 manifest 后的 publish2 目录重新打包为 dist/windows zip（保留中文启动说明文件）"""
import os
import zipfile

SRC = r"C:\c\xqwin\publish3"
DIST_DIR = r"C:\Users\Administrator\Desktop\象棋移植\dist\windows"
ZIP_PATH = os.path.join(DIST_DIR, "XiangqiAssistant-windows-x64.zip")
UNZIP_DIR = os.path.join(DIST_DIR, "XiangqiAssistant-windows-x64")

README_NAME = "先读我-如何运行.txt"
README_TEXT = """================================
  象棋助手 Windows 版 v1.0.2
================================

【怎么打开】
直接双击本文件夹里的 XiangqiAssistant.exe 即可运行。
无需安装 .NET（自带运行时），无需管理员权限。

【首次使用步骤】
1. 双击 XiangqiAssistant.exe
2. 点击「框选棋盘区域」，在象棋游戏窗口上框选整个棋盘
3. 点击「识别」或开启「连续监控」
4. 点「分析」获取皮卡鱼推荐走法
5. （可选）打开「自动下棋」开关——默认关闭，打开后识别到轮到己方自动落子

【本地引擎（可选）】
- 本版本默认使用云引擎：http://47.106.203.46:8018
- 若要本地跑 Pikafish：把官方 Pikafish 可执行文件和 pikafish.nnue
  放到本目录的 Pikafish\\ 子目录（没有就新建），重启 App 即可自动启用
- 优先级：本地 Pikafish → 云引擎

【自动下棋说明】
- 开关默认关闭，需手动打开
- 打开后：识别到轮到己方时，自动点击起点和终点完成落子
- 落子通过模拟鼠标点击（SendInput）实现
- 间隔 250ms 点击起点→终点，与人工点击一致

【常见问题】
Q: 提示"无法识别棋盘"？
A: 确保框选区域覆盖完整棋盘（含边框），棋盘尽量不要被遮挡。

Q: 提示"云引擎不可用"？
A: 检查网络；云引擎地址 http://47.106.203.46:8018 (公网) 或
   http://192.168.1.9:8017 (内网)。

Q: 自动下棋不点击？
A: 程序必须在最前台；游戏窗口不能最小化。

【系统要求】
Windows 10 1809+ / Windows 11，x64

【v1.0.2 更新】
- 修复连续监控时高频刷"识别异常: 调用线程无法访问此对象"的跨线程 Bug
  （后台线程直接读 UI 控件导致；现已改为进入识别前一次性做 UI 状态快照）
- 修复多轮识别并发竞争（识别耗时超过监控间隔时不再叠加执行）
"""

BAT_NAME = "启动象棋助手.bat"
BAT_TEXT = """@echo off
rem 双击启动象棋助手（等价于直接双击 XiangqiAssistant.exe）
start "" "%~dp0XiangqiAssistant.exe"
"""

def main():
    os.makedirs(DIST_DIR, exist_ok=True)

    # 1) zip
    if os.path.exists(ZIP_PATH):
        os.remove(ZIP_PATH)
    count = 0
    with zipfile.ZipFile(ZIP_PATH, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for root, _dirs, files in os.walk(SRC):
            for f in files:
                full = os.path.join(root, f)
                rel = os.path.relpath(full, SRC)
                zf.write(full, rel)
                count += 1
        # 中文说明文件用 utf-8 内容写入 zip
        zf.writestr(README_NAME, README_TEXT)
        zf.writestr(BAT_NAME, BAT_TEXT)
        count += 2
    size_mb = os.path.getsize(ZIP_PATH) / 1024 / 1024
    print("zip: %s (%d files, %.1f MB)" % (ZIP_PATH, count, size_mb))

    # 2) 同步解压目录（删除旧的，重新展开）
    if os.path.exists(UNZIP_DIR):
        import shutil
        shutil.rmtree(UNZIP_DIR)
    os.makedirs(UNZIP_DIR, exist_ok=True)
    with zipfile.ZipFile(ZIP_PATH) as zf:
        zf.extractall(UNZIP_DIR)

    # 3) 校验
    with zipfile.ZipFile(ZIP_PATH) as zf:
        names = zf.namelist()
        assert README_NAME in names, "readme missing"
        assert BAT_NAME in names, "bat missing"
        assert "XiangqiAssistant.exe" in names, "exe missing"
        assert "XiangqiAssistant.deps.json" in names, "deps missing"
        bad = zf.testzip()
        assert bad is None, "corrupt: %s" % bad
    print("verify: readme/bat/exe/deps all present, zip integrity OK")
    print("unzip dir: %s (%d entries)" % (UNZIP_DIR, len(os.listdir(UNZIP_DIR))))

if __name__ == "__main__":
    main()
