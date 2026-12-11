# -*- coding: utf-8 -*-
"""微信聊天记录 → 摘要/待办 的核心管线。被 server.py 调用，也可以命令行直接跑。"""
import datetime
import hashlib
import json
import os
import re
import shutil
import sqlite3
import threading
import time
import traceback

import walcheck

HERE = os.path.dirname(os.path.abspath(__file__))
RAW = os.path.join(HERE, "raw")
DEC = os.path.join(HERE, "decrypted")
DIG = os.path.join(HERE, "digests")
REP = os.path.join(HERE, "reports")
LOG = os.path.join(HERE, "logs")
CONFIG = os.path.join(HERE, "config.json")

for d in (RAW, DEC, DIG, REP, LOG):
    os.makedirs(d, exist_ok=True)

DEFAULT_CONFIG = {
    "selected": [],           # 选中的群 username
    "schedule": {"enabled": False, "time": "22:00"},
    "days": 1,
    "llm": {"enabled": False, "base_url": "https://api.deepseek.com/v1",
            "api_key": "", "model": "deepseek-chat"},
    "last_run": None,
}

TYPE_MAP = {3: "[图片]", 34: "[语音]", 43: "[视频]", 47: "[表情]",
            48: "[位置]", 42: "[名片]", 50: "[通话]"}
SENDER_RE = re.compile(rb"\x1a.\x08\x01\x12(.)", re.S)
TITLE_RE = re.compile(r"<title>(.*?)</title>", re.S)


# ---------------------------------------------------------------- 配置
def load_config():
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    if os.path.exists(CONFIG):
        try:
            with open(CONFIG, encoding="utf-8") as f:
                cfg.update(json.load(f))
        except Exception:
            pass
    return cfg


def save_config(cfg):
    tmp = CONFIG + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    os.replace(tmp, CONFIG)


def wx_info():
    p = os.path.join(HERE, "wx_info.json")
    if not os.path.exists(p):
        raise RuntimeError("没找到 wx_info.json，请先运行 run_getkey.bat 取密钥")
    with open(p, encoding="utf-8") as f:
        return json.load(f)


# ---------------------------------------------------------------- 日志
class RunLog:
    def __init__(self, tag="run"):
        self.lines = []
        self.t0 = time.time()
        self.name = f"{tag}-{datetime.datetime.now():%Y%m%d-%H%M%S}.log"
        self.path = os.path.join(LOG, self.name)

    def add(self, msg):
        self.lines.append(f"[{time.time()-self.t0:6.2f}s] {msg}")
        return self.lines[-1]

    def flush(self):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("\n".join(self.lines) + "\n")


# ---------------------------------------------------------------- 解密
def decrypt_db(key, src, dst):
    from pywxdump import decrypt
    if os.path.exists(dst):
        os.remove(dst)
    ok = decrypt(key, src, dst)
    return os.path.exists(dst) and os.path.getsize(dst) > 0


def ensure_decrypted(log=None, force=False):
    """把微信库复制一份并解密；返回解出来的库列表"""
    info = wx_info()
    key, wx_dir = info["key"], info["wx_dir"]
    msg_dir = os.path.join(wx_dir, "Msg")
    done = []
    for root, _, files in os.walk(msg_dir):
        for fn in files:
            if not fn.endswith(".db"):
                continue
            base = fn[:-3]
            if not (base.startswith("MSG") or base in ("MicroMsg", "ChatRoomUser", "MediaMSG")):
                continue
            src = os.path.join(root, fn)
            dst = os.path.join(DEC, base + ".db")
            # 新消息先落 wal，-wal 的 mtime 才是「有没有更新」的关键
            src_mtime = os.path.getmtime(src)
            for suf in ("-wal", "-shm"):
                if os.path.exists(src + suf):
                    src_mtime = max(src_mtime, os.path.getmtime(src + suf))
            if not force and os.path.exists(dst):
                try:
                    if os.path.getmtime(dst) >= src_mtime - 1 and os.path.getsize(dst) > 0:
                        done.append(base)
                        continue
                except OSError:
                    pass
            d = os.path.join(RAW, base)
            os.makedirs(d, exist_ok=True)
            tmp_db = os.path.join(d, base + ".db")
            shutil.copy2(src, tmp_db)
            for suf in ("-wal", "-shm"):
                if os.path.exists(src + suf):
                    shutil.copy2(src + suf, tmp_db + suf)
            if decrypt_db(key, tmp_db, dst):
                done.append(base)
                # 微信运行中，最新消息还在 -wal 里没落盘，必须合并进来
                try:
                    with open(tmp_db, "rb") as f:
                        salt = f.read(16)
                    a, s, _ = walcheck.apply_wal(dst, tmp_db + "-wal", key, salt, truncate=False)
                    if log and a:
                        log.add(f"  {base}: 合并 wal {a} 页（跳过旧代 {s} 帧）")
                except Exception as e:
                    if log:
                        log.add(f"  {base}: wal 合并失败 {e}")
                if log:
                    log.add(f"解密 {base}.db ({os.path.getsize(dst)/1048576:.1f} MB)")
            elif log:
                log.add(f"!! 解密失败 {base}")
    return done


def conn(name):
    p = os.path.join(DEC, name + ".db")
    c = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
    c.row_factory = sqlite3.Row
    return c


# ---------------------------------------------------------------- 群 & 消息
def load_names():
    """wxid -> 显示名；群 username -> 群名"""
    names, members = {}, {}
    try:
        c = conn("MicroMsg")
    except Exception:
        return names, members
    for r in c.execute("SELECT UserName, NickName, Remark FROM Contact"):
        names[r["UserName"]] = (r["Remark"] or "").strip() or (r["NickName"] or "").strip() or r["UserName"]
    for r in c.execute("SELECT ChatRoomName, UserNameList, DisplayNameList FROM ChatRoom"):
        users = (r["UserNameList"] or "").split("^G")
        disp = (r["DisplayNameList"] or "").split("^G")
        for u, n in zip(users, disp):
            if u and u not in names and n:
                names[u] = n
        members[r["ChatRoomName"]] = len([u for u in users if u])
    c.close()
    return names, members


def list_chatrooms(log=None):
    ensure_decrypted(log)
    names, members = load_names()
    my_pid = os.getpid()
    today0 = int(datetime.datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
    counts = {}
    for i in range(5):
        try:
            c = conn(f"MSG{i}")
        except Exception:
            continue
        try:
            for r in c.execute("SELECT StrTalker, COUNT(*) c, MAX(CreateTime) mx FROM MSG "
                               "WHERE CreateTime >= ? GROUP BY StrTalker", (today0,)):
                counts[r["StrTalker"]] = counts.get(r["StrTalker"], 0) + r["c"]
        except Exception:
            pass
        c.close()
    out = []
    for u, n in names.items():
        if not u.endswith("@chatroom"):
            continue
        out.append({"user": u, "name": n, "today": counts.get(u, 0),
                    "members": members.get(u, 0)})
    out.sort(key=lambda x: (-x["today"], x["name"]))
    return out


def sender_from_extra(be):
    if not be:
        return None
    m = SENDER_RE.search(be)
    if not m:
        return None
    n = m.group(1)[0]
    return bytes(be[m.end():m.end() + n]).decode("utf-8", errors="ignore")


def clean(s):
    return re.sub(r"<!\[CDATA\[|\]\]>", "", s or "").strip()


def render(row):
    t = row["Type"]
    content = row["StrContent"] or ""
    if isinstance(content, (bytes, bytearray)):
        content = bytes(content).decode("utf-8", errors="ignore")
    if t == 1:
        return content.strip()
    if t == 49:
        return "[链接/文件]"
    if t == 10000:
        if "revokemsg" in content:
            return "[撤回了一条消息]"
        txt = re.sub(r"<[^>]+>", "", content).strip()
        return f"[系统] {txt}" if txt else ""
    return TYPE_MAP.get(t, f"[类型{t}]")


def fetch_messages(selected, days=1):
    """返回 {群: [(ts, sender, text, key)]}；key 形如 m4-12345，用于回溯原文"""
    names, _ = load_names()
    now = datetime.datetime.now()
    start = (now - datetime.timedelta(days=max(0, days - 1))).replace(
        hour=0, minute=0, second=0, microsecond=0)
    ts0, ts1 = int(start.timestamp()), int(now.timestamp())
    rows = {u: [] for u in selected}
    for i in range(5):
        try:
            c = conn(f"MSG{i}")
        except Exception:
            continue
        try:
            q = ("SELECT localId, StrTalker, IsSender, CreateTime, Type, SubType, StrContent, BytesExtra "
                 "FROM MSG WHERE CreateTime BETWEEN ? AND ? AND StrTalker IN (%s)"
                 % ",".join("?" * len(selected)))
            for r in c.execute(q, [ts0, ts1] + list(selected)):
                raw = r["BytesExtra"]
                if r["IsSender"]:
                    sender = "我"
                else:
                    wid = sender_from_extra(raw)
                    sender = names.get(wid, wid) if wid else "某人"
                body = render(r)
                if body:
                    key = f"m{i}-{r['localId']}"
                    rows[r["StrTalker"]].append((r["CreateTime"], sender, body, key))
        except Exception:
            pass
        c.close()
    for u in rows:
        rows[u].sort()
    return rows, start, now


# ---------------------------------------------------------------- 回溯原文
MSG_KEY_RE = re.compile(r"^m(\d)-(\d+)$")


def message_context(key, span=4):
    """按 m4-12345 这样的编号取原消息 + 前后几条上下文"""
    m = MSG_KEY_RE.match((key or "").strip())
    if not m:
        return {"ok": False, "error": "编号格式不对"}
    shard, lid = int(m.group(1)), int(m.group(2))
    try:
        c = conn(f"MSG{shard}")
    except Exception:
        return {"ok": False, "error": "对应的数据库没解密"}
    c.row_factory = sqlite3.Row
    names, _ = load_names()
    try:
        row = c.execute(
            "SELECT localId, StrTalker, IsSender, CreateTime, Type, StrContent, BytesExtra "
            "FROM MSG WHERE localId = ?", (lid,)).fetchone()
        if not row:
            return {"ok": False, "error": "找不到这条消息"}
        talker, ts = row["StrTalker"], row["CreateTime"]
        # localId 相邻的往往是别的聊天，所以按时间取同一会话前后一段
        rs = c.execute(
            "SELECT localId, StrTalker, IsSender, CreateTime, Type, StrContent, BytesExtra "
            "FROM MSG WHERE StrTalker = ? AND CreateTime BETWEEN ? AND ? ORDER BY CreateTime",
            (talker, ts - 1800, ts + 1800)).fetchall()
    finally:
        c.close()

    idx = next((i for i, r in enumerate(rs) if r["localId"] == lid), None)
    if idx is not None:                      # 只留前后各 8 条，太长没人看
        rs = rs[max(0, idx - 8): idx + 9]

    items = []
    for r in rs:
        if r["IsSender"]:
            sender = "我"
        else:
            wid = sender_from_extra(r["BytesExtra"])
            sender = names.get(wid, wid) if wid else "某人"
        items.append({
            "key": f"m{shard}-{r['localId']}",
            "time": datetime.datetime.fromtimestamp(r["CreateTime"]).strftime("%m-%d %H:%M:%S"),
            "sender": sender,
            "text": render(r),
            "self": bool(r["IsSender"]),
            "current": r["localId"] == lid,
        })
    return {"ok": True, "group": names.get(talker, talker), "key": key, "items": items}



TODO_HINTS = ["截止", "报名", "提交", "填写", "上交", "领取", "前完成", "前交", "私聊", "私信",
              "记得", "别忘了", "问卷", "统计", "接龙", "确认", "务必", "抓紧", "尽快",
              "作业", "考试", "报告", "会议", "签到", "表格", "申请", "缴费"]
DATE_RE = re.compile(r"(?:\d{1,2}月\d{1,2}日|\d{1,2}/\d{1,2}|\d{1,2}月\d{1,2}号|明天|后天|今天|本周[一二三四五六日天]|周[一二三四五六日天])")
URL_RE = re.compile(r"https?://[^\s<>\"）)]+")


def todo_candidates(rows, group_names):
    out = []
    for u, msgs in rows.items():
        gname = group_names.get(u, u)
        for ts, sender, body, key in msgs:
            if len(body) < 4 or body.startswith("[表情]"):
                continue
            hit = [k for k in TODO_HINTS if k in body]
            dates = DATE_RE.findall(body)
            at_all = "@所有人" in body
            score = len(hit) * 2 + (3 if at_all else 0) + len(dates) * 2
            if score < 4:          # 光一个 @所有人、或者光提了句“周三”，不算待办
                continue
            out.append({
                "group": gname, "time": datetime.datetime.fromtimestamp(ts).strftime("%m-%d %H:%M"),
                "sender": sender, "text": body[:400], "dates": dates, "at_all": at_all,
                "score": score, "key": key,
            })
    out.sort(key=lambda x: -x["score"])

    # 同一条通知会在多个群转发：按链接/正文相似度去重
    seen_urls, kept = set(), []
    for it in out:
        urls = set(URL_RE.findall(it["text"]))
        if urls & seen_urls:
            continue
        dup = False
        for k in kept:
            a, b = it["text"][:120], k["text"][:120]
            import difflib
            if difflib.SequenceMatcher(None, a, b).ratio() > 0.72:
                dup = True
                break
        if dup:
            continue
        seen_urls |= urls
        kept.append(it)
    return kept[:60]


# ---------------------------------------------------------------- 渲染
def build_markdown(rows, group_names, start, now, days, with_ids=False):
    """with_ids=True 时每行前面带 [m4-123] 标记，让模型能引用回原文"""
    total = sum(len(v) for v in rows.values())
    lines = [f"# 微信群聊摘要 {start:%Y-%m-%d} ~ {now:%m-%d}", "",
             f"- 生成: {now:%Y-%m-%d %H:%M}",
             f"- 群: {len(rows)} 个 / 消息: {total} 条", ""]
    if with_ids:
        lines += ["每条消息前面方括号里是它的编号，引用原文时用这个编号。", ""]
    for u, msgs in rows.items():
        gname = group_names.get(u, u)
        lines.append(f"\n## 【{gname}】 {len(msgs)} 条\n")
        if not msgs:
            lines.append("_(这段时间没有新消息)_")
            continue
        last_s, last_t, last_day = None, None, None
        for ts, sender, body, key in msgs:
            t = datetime.datetime.fromtimestamp(ts)
            day = t.strftime("%m-%d")
            if days > 1 and day != last_day:
                lines.append(f"\n**—— {day} {['周一','周二','周三','周四','周五','周六','周日'][t.weekday()]} ——**\n")
                last_s = None
                last_day = day
            same = (sender == last_s and last_t and ts - last_t < 120)
            head = "" if same else f"**{sender}**: "
            tag = f"[{key}] " if with_ids else ""
            lines.append(f"{tag}{t:%H:%M} {head}{body}")
            last_s, last_t = sender, ts
    return "\n".join(lines)


def build_todo_markdown(items, now):
    lines = [f"# 待办候选 {now:%Y-%m-%d %H:%M}", "",
             "> 关键词规则筛出来的，未经 AI 归纳，按命中强度排序", ""]
    for i, it in enumerate(items, 1):
        tag = "🔴" if it["at_all"] else ("🟡" if it["dates"] else "⚪")
        dl = ("  ⏰ " + " / ".join(it["dates"])) if it["dates"] else ""
        lines.append(f"### {i}. {tag} [{it['group']}] {it['time']} · {it['sender']}{dl}")
        body = it["text"]
        if len(body) > 300:
            body = body[:300] + "…"
        for ln in body.split("\n"):
            lines.append(("> " + ln.strip()) if ln.strip() else ">")
        lines.append("")
    return "\n".join(lines)


def test_llm(cfg):
    """用一句话探活，验证 base_url / model / api_key 是否可用"""
    import urllib.request
    llm = cfg.get("llm", {})
    if not llm.get("api_key"):
        return False, "还没填 API Key"
    body = json.dumps({
        "model": llm.get("model") or "deepseek-chat",
        "messages": [{"role": "user", "content": "只回复两个字：正常"}],
        "max_tokens": 16,
        "temperature": 0,
    }).encode("utf-8")
    url = (llm.get("base_url") or "https://api.deepseek.com/v1").rstrip("/") + "/chat/completions"
    req = urllib.request.Request(url, data=body, headers={
        "Content-Type": "application/json",
        "Authorization": "Bearer " + llm["api_key"],
    })
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            data = json.loads(r.read().decode("utf-8"))
        reply = data["choices"][0]["message"]["content"].strip()
        return True, f"连接正常，模型回复：{reply[:40]}"
    except Exception as e:
        msg = str(e)
        try:
            if hasattr(e, "read"):
                msg = e.read().decode("utf-8", errors="ignore")[:200]
        except Exception:
            pass
        return False, f"失败：{msg}"


def call_llm(cfg, digest_md, todos):
    """可选：配置了 api_key 就调模型生成日报（要求标注来源编号，便于回溯原文）"""
    import urllib.request
    llm = cfg.get("llm", {})
    if not llm.get("enabled") or not llm.get("api_key"):
        return None, "未启用 AI"
    prompt = (
        "你是我的助理。下面是我今天几个微信群的聊天摘要和关键词筛出的待办候选。\n"
        "请输出一份 markdown 日报，结构：\n"
        "## 🔴 48小时内到期\n## 🟡 本周内\n## 🟢 知道就行\n## ⚪ 群里没结论的\n## 📌 有人点名等我回应\n"
        "要求：每条写清【哪个群】【谁说的】【截止时间】；合并多个群里的同一条通知；"
        "不要编造摘要里没有的内容；没有内容的板块写“无”。\n\n"
        "【重要】摘要里每条消息前面方括号里是它的编号，例如 [m4-12345]。\n"
        "每一条结论的末尾必须附上它依据的消息编号，格式：[[m4-12345]]，多条就写 [[m4-123]][[m4-124]]。\n"
        "没有依据不要写编号，也不要把编号写进正文。\n\n"
        "=== 聊天摘要（带编号）===\n" + digest_md[:24000]
        + "\n\n=== 待办候选 ===\n"
        + "\n".join(f"- [{t['group']}] {t['sender']}: {t['text'][:200]} [{t.get('key','')}]"
                    for t in todos[:40])
    )
    body = json.dumps({
        "model": llm.get("model") or "deepseek-chat",
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.3,
    }).encode("utf-8")
    req = urllib.request.Request(
        (llm.get("base_url") or "https://api.deepseek.com/v1").rstrip("/") + "/chat/completions",
        data=body,
        headers={"Content-Type": "application/json",
                 "Authorization": "Bearer " + llm["api_key"]},
    )
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            data = json.loads(r.read().decode("utf-8"))
        return data["choices"][0]["message"]["content"], None
    except Exception as e:
        return None, f"AI 调用失败: {e}"


# ---------------------------------------------------------------- 主流程
def run(days=None, log=None):
    """跑一次：解密 → 取消息 → 摘要 → 待办 →（可选）AI 日报"""
    cfg = load_config()
    log = log or RunLog()
    if days is None:
        days = cfg.get("days", 1)
    sel = [u for u in cfg.get("selected", [])]
    if not sel:
        raise RuntimeError("还没有选择要读取的群")
    log.add(f"开始读取：{len(sel)} 个群 / 最近 {days} 天")

    ensure_decrypted(log)
    names, _ = load_names()
    group_names = {u: names.get(u, u) for u in sel}

    rows, start, now = fetch_messages(sel, days)
    total = sum(len(v) for v in rows.values())
    log.add(f"取到 {total} 条消息")

    digest = build_markdown(rows, group_names, start, now, days)
    digest_ids = build_markdown(rows, group_names, start, now, days, with_ids=True)
    dpath = os.path.join(DIG, f"{now:%Y-%m-%d}_chat.md")
    with open(dpath, "w", encoding="utf-8") as f:
        f.write(digest)
    with open(os.path.join(DIG, f"{now:%Y-%m-%d}_chat_indexed.md"), "w", encoding="utf-8") as f:
        f.write(digest_ids)
    log.add(f"摘要已写入 {os.path.basename(dpath)}")

    todos = todo_candidates(rows, group_names)
    log.add(f"筛出待办候选 {len(todos)} 条")
    tpath = os.path.join(REP, f"{now:%Y-%m-%d}_待办候选.md")
    with open(tpath, "w", encoding="utf-8") as f:
        f.write(build_todo_markdown(todos, now))
    log.add(f"待办已写入 {os.path.basename(tpath)}")

    rpath, err = None, None
    ai, err = call_llm(cfg, digest_ids, todos)
    if ai:
        rpath = os.path.join(REP, f"{now:%Y-%m-%d}_AI日报.md")
        with open(rpath, "w", encoding="utf-8") as f:
            f.write(ai)
        log.add("AI 日报已生成")
    else:
        log.add(f"跳过 AI 日报：{err}")

    cfg["last_run"] = {"at": now.isoformat(timespec="seconds"), "days": days,
                       "groups": len(sel), "messages": total, "todos": len(todos)}
    save_config(cfg)
    log.add("完成")
    log.flush()
    return {"digest": dpath, "todos": tpath, "report": rpath,
            "messages": total, "groups": len(sel), "todo_count": len(todos),
            "log": log.path, "log_name": log.name, "lines": log.lines}


if __name__ == "__main__":
    import sys
    d = int(sys.argv[1]) if len(sys.argv) > 1 else None
    r = run(d)
    # 导出到桌面 + 弹通知，这样不用回来找人
    try:
        import deliver
        at = load_config().get("schedule", {}).get("time", "22:00")
        report_md = None
        if r.get("report") and os.path.exists(r["report"]):
            with open(r["report"], encoding="utf-8") as f:
                report_md = f.read()
        todo_md = open(r["todos"], encoding="utf-8").read() if r.get("todos") else ""
        p = deliver.export_daily(report_md, todo_md, datetime.datetime.now(),
                                 {"groups": r["groups"], "messages": r["messages"],
                                  "todos": r["todo_count"]}, at=at)
        deliver.notify("微信助手 · 今日日报", f"{r['messages']} 条消息 / {r['todo_count']} 条待办，已放到桌面")
        r["html"] = p
    except Exception as e:
        r["html_error"] = str(e)
    try:
        print(json.dumps({k: v for k, v in r.items() if k != "lines"}, ensure_ascii=False, indent=2))
    except Exception:
        pass
