# -*- coding: utf-8 -*-
"""找 WeChat.exe -> 读内存取数据库密钥 -> 存成 wx_info.json

必须由「用户自己的桌面会话」运行（双击 run_getkey.bat）。
如果取不到 key，右键 run_getkey.bat -> 以管理员身份运行。
"""
import ctypes, json, os, sys, time
from ctypes import wintypes

HERE = os.path.dirname(os.path.abspath(__file__))

user32 = ctypes.WinDLL("user32", use_last_error=True)


def find_wechat_pids():
    found = set()
    Proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def cb(hwnd, lparam):
        buf = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, buf, 256)
        if buf.value == "WeChatMainWndForPC":
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            found.add(pid.value)
        return True

    user32.EnumWindows(Proc(cb), 0)
    return sorted(found)


def main():
    print("=" * 60)
    pids = find_wechat_pids()
    print("微信主窗口 pid:", pids)
    if not pids:
        print("!! 没找到微信主窗口 —— 请先把电脑版微信打开并登录")
        return 1
    pid = pids[0]

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    h = k32.OpenProcess(0x0400 | 0x0010, False, pid)
    print("OpenProcess:", "OK" if h else f"FAIL err={ctypes.get_last_error()}")
    if not h:
        print("!! 读不到微信进程内存。请关闭本窗口，右键 run_getkey.bat -> 以管理员身份运行")
        return 2
    k32.CloseHandle(h)

    from pywxdump import WX_OFFS
    from pywxdump.wx_core.wx_info import get_info_details

    print("微信版本偏移表里有:", [k for k in WX_OFFS if k.startswith("3.9.12")])
    t0 = time.time()
    rd = get_info_details(pid, WX_OFFS)
    print(f"取信息用时 {time.time() - t0:.1f}s")

    key = rd.get("key")
    for k, v in rd.items():
        if k == "key" and isinstance(v, str) and len(v) > 8:
            print(f"  {k:>8}: {v[:4]}...{v[-4:]} (len={len(v)})")
        else:
            print(f"  {k:>8}: {v}")

    out = os.path.join(HERE, "wx_info.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(rd, f, ensure_ascii=False, indent=2)
    print("已保存 ->", out)

    if not key:
        print("\n!! 没拿到密钥。可能原因：微信版本偏移表没覆盖这个版本，可以试试用管理员身份运行")
        return 3
    print("\n✅ 密钥拿到了。回到对话里说一声即可。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
