# -*- coding: utf-8 -*-
"""本地 UI 服务：http://127.0.0.1:8765
只用标准库，不装任何依赖。"""
import datetime
import json
import mimetypes
import os
import socket
import threading
import time
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import wxpipe

HERE = os.path.dirname(os.path.abspath(__file__))
UI = os.path.join(HERE, "ui")
PORT = 8765

LOCK = threading.Lock()
RUN = {"running": False, "phase": "", "lines": [], "result": None, "started": None, "error": None}
SCHED = {"last_date": None}


# ------------------------------------------------------------------ 后台任务
def _do_run(days, trigger):
    with LOCK:
        if RUN["running"]:
            return
        RUN.update(running=True, phase="准备中", lines=[], result=None,
                   started=time.time(), error=None, trigger=trigger)
    log = wxpipe.RunLog("run")

    def add(msg):
        line = log.add(msg)
        with LOCK:
            RUN["lines"].append(line)
            RUN["phase"] = msg
        return line

    try:
        add(f"[{trigger}] 开始执行")
        cfg = wxpipe.load_config()
        sel = cfg.get("selected", [])
        add(f"已选 {len(sel)} 个群，范围 {days} 天")
        # 手动点「立即读取」= 强制重新解密；定时任务才走缓存
        force = (trigger == "手动")
        wxpipe.ensure_decrypted(_FakeLog(add), force=force)
        names, _ = wxpipe.load_names()
        group_names = {u: names.get(u, u) for u in sel}
        rows, start, now = wxpipe.fetch_messages(sel, days)
        total = sum(len(v) for v in rows.values())
        latest = max((msgs[-1][0] for msgs in rows.values() if msgs), default=0)
        add(f"取到 {total} 条消息" + (f"，最新一条 {datetime.datetime.fromtimestamp(latest):%H:%M:%S}" if latest else ""))

        digest = wxpipe.build_markdown(rows, group_names, start, now, days)
        digest_ids = wxpipe.build_markdown(rows, group_names, start, now, days, with_ids=True)
        dpath = os.path.join(wxpipe.DIG, f"{now:%Y-%m-%d}_chat.md")
        with open(dpath, "w", encoding="utf-8") as f:
            f.write(digest)
        with open(os.path.join(wxpipe.DIG, f"{now:%Y-%m-%d}_chat_indexed.md"), "w", encoding="utf-8") as f:
            f.write(digest_ids)
        add(f"摘要 → {os.path.basename(dpath)}")

        todos = wxpipe.todo_candidates(rows, group_names)
        tpath = os.path.join(wxpipe.REP, f"{now:%Y-%m-%d}_待办候选.md")
        with open(tpath, "w", encoding="utf-8") as f:
            f.write(wxpipe.build_todo_markdown(todos, now))
        add(f"待办候选 {len(todos)} 条 → {os.path.basename(tpath)}")

        ai, err = wxpipe.call_llm(cfg, digest_ids, todos)
        rpath = None
        if ai:
            rpath = os.path.join(wxpipe.REP, f"{now:%Y-%m-%d}_AI日报.md")
            with open(rpath, "w", encoding="utf-8") as f:
                f.write(ai)
            add("AI 日报已生成")
        else:
            add(f"未生成 AI 日报（{err}）")

        cfg["last_run"] = {"at": now.isoformat(timespec="seconds"), "days": days,
                           "groups": len(sel), "messages": total, "todos": len(todos),
                           "latest": datetime.datetime.fromtimestamp(latest).strftime("%H:%M:%S") if latest else None}
        wxpipe.save_config(cfg)
        # 同步刷一份到桌面，方便直接双击看
        try:
            import deliver
            report_md = None
            if rpath and os.path.exists(rpath):
                with open(rpath, encoding="utf-8") as f:
                    report_md = f.read()
            with open(tpath, encoding="utf-8") as f:
                todo_md = f.read()
            deliver.export_daily(report_md, todo_md, now,
                                 {"groups": len(sel), "messages": total, "todos": len(todos)},
                                 at=cfg.get("schedule", {}).get("time", "22:00"))
            add("已刷新桌面「今日日报.html」")
        except Exception as e:
            add(f"桌面导出失败：{e}")
        add("完成")
        log.flush()
        with LOCK:
            RUN.update(running=False, phase="完成", result={
                "digest": dpath, "todos": tpath, "report": rpath,
                "messages": total, "groups": len(sel), "todo_count": len(todos),
                "log_name": log.name,
                "latest": datetime.datetime.fromtimestamp(latest).strftime("%H:%M:%S") if latest else None,
            })
    except Exception as e:
        msg = f"出错: {e}"
        add(msg)
        log.flush()
        with LOCK:
            RUN.update(running=False, phase="出错", error=str(e))
        traceback.print_exc()


class _FakeLog:
    def __init__(self, add):
        self.add = add


def _start_run(days, trigger="手动"):
    t = threading.Thread(target=_do_run, args=(days, trigger), daemon=True)
    t.start()
    return t


def _scheduler():
    while True:
        try:
            cfg = wxpipe.load_config()
            sched = cfg.get("schedule", {})
            now = datetime.datetime.now()
            if sched.get("enabled") and sched.get("time") and SCHED["last_date"] != now.date():
                try:
                    hh, mm = [int(x) for x in sched["time"].split(":")]
                    tgt = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
                    # 到点后 10 分钟内都算（防止休眠/卡顿错过整点）
                    if 0 <= (now - tgt).total_seconds() <= 600 and not RUN["running"]:
                        SCHED["last_date"] = now.date()
                        _start_run(cfg.get("days", 1), trigger="定时")
                except ValueError:
                    pass
        except Exception:
            traceback.print_exc()
        time.sleep(20)


# ------------------------------------------------------------------ HTTP
class Handler(BaseHTTPRequestHandler):
    server_version = "wx-assistant/1.0"

    def log_message(self, fmt, *args):
        pass

    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _text(self, text, ctype="text/plain; charset=utf-8", code=200, extra=None):
        body = text.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        if extra:
            for k, v in extra.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _file(self, path):
        if not os.path.exists(path) or not os.path.isfile(path):
            return self._json({"error": "not found"}, 404)
        ctype = mimetypes.guess_type(path)[0] or "application/octet-stream"
        if ctype.startswith("text/") or path.endswith(".js") or path.endswith(".css"):
            ctype += "; charset=utf-8"
        with open(path, "rb") as f:
            data = f.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    # ---------------- GET
    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(u.query)
        p = u.path
        try:
            if p in ("/", "/index.html"):
                return self._file(os.path.join(UI, "index.html"))
            if p.startswith("/static/"):
                return self._file(os.path.join(UI, p.lstrip("/")))
            if p == "/api/state":
                cfg = wxpipe.load_config()
                # key 不回传给前端，只告诉它"有没有配"
                has_key = bool((cfg.get("llm") or {}).get("api_key"))
                safe = json.loads(json.dumps(cfg))
                if has_key:
                    k = safe["llm"]["api_key"]
                    safe["llm"]["api_key"] = ""
                    safe["llm"]["api_key_hint"] = (k[:3] + "…" + k[-4:]) if len(k) > 8 else "已保存"
                info = {}
                try:
                    i = wxpipe.wx_info()
                    info = {"nickname": i.get("nickname"), "wxid": i.get("wxid"),
                            "version": i.get("version"), "ok": bool(i.get("key"))}
                except Exception as e:
                    info = {"ok": False, "error": str(e)}
                with LOCK:
                    state = dict(RUN)
                return self._json({"config": safe, "wx": info, "run": state})
            if p == "/api/groups":
                groups = wxpipe.list_chatrooms()
                cfg = wxpipe.load_config()
                sel = set(cfg.get("selected", []))
                for g in groups:
                    g["selected"] = g["user"] in sel
                return self._json({"groups": groups})
            if p == "/api/logs":
                files = []
                for fn in sorted(os.listdir(wxpipe.LOG), reverse=True):
                    if fn.endswith(".log"):
                        fp = os.path.join(wxpipe.LOG, fn)
                        files.append({"name": fn, "size": os.path.getsize(fp),
                                      "mtime": datetime.datetime.fromtimestamp(
                                          os.path.getmtime(fp)).strftime("%Y-%m-%d %H:%M:%S")})
                return self._json({"logs": files[:80]})
            if p == "/api/log":
                name = os.path.basename(q.get("name", [""])[0])
                fp = os.path.join(wxpipe.LOG, name)
                if not os.path.exists(fp):
                    return self._json({"error": "not found"}, 404)
                with open(fp, encoding="utf-8", errors="replace") as f:
                    return self._text(f.read())
            if p == "/api/msg":
                key = q.get("id", [""])[0]
                return self._json(wxpipe.message_context(key))
            if p == "/api/preview":
                kind = q.get("kind", ["digest"])[0]
                base = {"digest": wxpipe.DIG, "todos": wxpipe.REP, "report": wxpipe.REP}.get(kind, wxpipe.DIG)
                pat = {"digest": "_chat.md", "todos": "_待办候选.md", "report": "_AI日报.md"}[kind]
                cands = [f for f in os.listdir(base) if f.endswith(pat)]
                if not cands:
                    return self._text("（还没有生成）")
                cands.sort()
                with open(os.path.join(base, cands[-1]), encoding="utf-8", errors="replace") as f:
                    return self._text(f.read())
            if p == "/api/files":
                items = []
                for label, d in (("摘要", wxpipe.DIG), ("待办", wxpipe.REP)):
                    for fn in sorted(os.listdir(d), reverse=True):
                        if fn.endswith(".md"):
                            items.append({"label": label, "name": fn, "size": os.path.getsize(os.path.join(d, fn)),
                                          "mtime": datetime.datetime.fromtimestamp(
                                              os.path.getmtime(os.path.join(d, fn))).strftime("%m-%d %H:%M")})
                return self._json({"files": items[:60]})
            if p == "/api/status":
                with LOCK:
                    return self._json(dict(RUN))
            return self._json({"error": "no route"}, 404)
        except Exception as e:
            traceback.print_exc()
            return self._json({"error": str(e)}, 500)

    # ---------------- POST
    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            body = json.loads(raw.decode("utf-8") or "{}")
        except Exception:
            body = {}
        try:
            if u.path == "/api/config":
                cfg = wxpipe.load_config()
                if "selected" in body:
                    cfg["selected"] = body["selected"]
                if "schedule" in body:
                    cfg["schedule"].update(body["schedule"])
                if "days" in body:
                    cfg["days"] = int(body["days"])
                if "llm" in body:
                    new = dict(body["llm"])
                    if not new.get("api_key"):      # 空串 = 不改动已有 key
                        new.pop("api_key", None)
                    cfg["llm"].update(new)
                wxpipe.save_config(cfg)
                return self._json({"ok": True, "config": cfg})
            if u.path == "/api/llm/test":
                cfg = wxpipe.load_config()
                if "llm" in body:
                    new = dict(body["llm"])
                    if not new.get("api_key"):
                        new.pop("api_key", None)
                    cfg["llm"].update(new)
                    wxpipe.save_config(cfg)
                ok, msg = wxpipe.test_llm(cfg)
                return self._json({"ok": ok, "message": msg})
            if u.path == "/api/run":
                with LOCK:
                    if RUN["running"]:
                        return self._json({"ok": False, "error": "正在跑，别急"})
                cfg = wxpipe.load_config()
                if not cfg.get("selected"):
                    return self._json({"ok": False, "error": "还没选群"})
                days = int(body.get("days") or cfg.get("days", 1))
                _start_run(days, trigger="手动")
                return self._json({"ok": True})
            return self._json({"error": "no route"}, 404)
        except Exception as e:
            traceback.print_exc()
            return self._json({"error": str(e)}, 500)


def port_already_open(port):
    s = socket.socket()
    s.settimeout(0.3)
    try:
        return s.connect_ex(("127.0.0.1", port)) == 0
    finally:
        s.close()


def main():
    if port_already_open(PORT):
        print(f"已经有一个实例在 {PORT} 上跑了，不重复启动。")
        return
    threading.Thread(target=_scheduler, daemon=True).start()
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"微信助手 UI: http://127.0.0.1:{PORT}")
    print("按 Ctrl+C 停止")
    srv.serve_forever()


if __name__ == "__main__":
    main()
