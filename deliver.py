# -*- coding: utf-8 -*-
"""把日报导出成桌面上的 html，并弹一条系统通知"""
import datetime
import html
import os
import re
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
DESKTOP = os.path.join(os.path.expanduser("~"), "Desktop")


def _inline(s):
    s = re.sub(r"\[\[m\d+-\d+\]\]", "", s or "")   # 去掉原文编号（html 里点不了）
    s = html.escape(s)
    s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    s = re.sub(r"(https?://[^\s<）)]+)", r'<a href="\1" target="_blank">\1</a>', s)
    return s


def md2html(md):
    out, in_ul, in_bq = [], False, False

    def close_ul():
        nonlocal in_ul
        if in_ul:
            out.append("</ul>")
            in_ul = False

    def close_bq():
        nonlocal in_bq
        if in_bq:
            out.append("</blockquote>")
            in_bq = False

    for raw in (md or "").split("\n"):
        line = raw.rstrip()
        if not line.strip():
            close_ul()
            close_bq()
            continue
        m = re.match(r"^(#{1,3})\s+(.*)$", line)
        if m:
            close_ul(); close_bq()
            n = len(m.group(1))
            out.append(f"<h{n}>{_inline(m.group(2))}</h{n}>")
            continue
        m = re.match(r"^(?:-|\d+\.)\s+(.*)$", line)
        if m:
            close_bq()
            if not in_ul:
                out.append("<ul>")
                in_ul = True
            out.append(f"<li>{_inline(m.group(1))}</li>")
            continue
        m = re.match(r"^>\s?(.*)$", line)
        if m:
            close_ul()
            if not in_bq:
                out.append("<blockquote>")
                in_bq = True
            out.append(_inline(m.group(1)))
            continue
        close_ul(); close_bq()
        out.append(f"<p>{_inline(line)}</p>")
    close_ul(); close_bq()
    return "\n".join(out)


TEMPLATE = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>今日日报 {date}</title>
<style>
 body{{margin:0;background:#f5f6f8;color:#1f2328;
   font:15px/1.75 -apple-system,BlinkMacSystemFont,"Segoe UI","Microsoft YaHei",sans-serif}}
 .wrap{{max-width:820px;margin:0 auto;padding:32px 20px 60px}}
 .head{{display:flex;align-items:baseline;gap:12px;margin-bottom:6px}}
 .head h1{{font-size:20px;margin:0;border:none;padding:0}}
 .head .d{{color:#6b7280;font-size:13px}}
 .card{{background:#fff;border:1px solid #e4e7ec;border-radius:12px;padding:8px 26px 22px;margin-top:18px}}
 .meta{{color:#6b7280;font-size:12.5px;margin:10px 0 0}}
 h1{{font-size:18px;margin:26px 0 12px;padding-bottom:8px;border-bottom:1px solid #e4e7ec}}
 h2{{font-size:15px;margin:26px 0 10px;padding-bottom:6px;border-bottom:1px solid #eef1f5}}
 h3{{font-size:14px;margin:18px 0 6px}}
 p{{margin:8px 0}}
 ul{{margin:8px 0;padding-left:22px}}
 li{{margin:5px 0}}
 blockquote{{margin:8px 0 14px;padding:8px 14px;border-left:3px solid #e4e7ec;
   background:#fafbfc;border-radius:0 8px 8px 0;color:#4b5563;word-break:break-word}}
 code{{background:#f1f3f6;padding:1px 5px;border-radius:4px;font-size:13px}}
 a{{color:#2563eb;word-break:break-all}}
 .sec{{margin-top:34px}}
 .sec-title{{font-size:16px;font-weight:650;margin-bottom:2px}}
 .foot{{color:#9aa3af;font-size:12px;margin-top:36px;text-align:center}}
</style></head><body><div class="wrap">
 <div class="head"><h1>今日日报</h1><span class="d">{date} · {weekday} {clock}</span></div>
 <div class="meta">来自 {groups} 个群 · {messages} 条消息 · 筛出 {todos} 条待办候选</div>
 <div class="card">{report}</div>
 <div class="foot">由微信助手自动生成 · 双击本文件即可查看 · 每天 {at} 自动刷新</div>
</div></body></html>
"""


def export_daily(report_md, todo_md, date, meta, at="22:00"):
    """生成 reports/今日日报.html，返回路径（桌面放快捷方式指向它）"""
    out_dir = os.path.join(HERE, "reports")
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, "今日日报.html")
    weekday = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"][date.weekday()]
    body = md2html(report_md) if report_md else md2html(todo_md)
    page = TEMPLATE.format(
        date=date.strftime("%Y-%m-%d"), weekday=weekday,
        clock=date.strftime("%H:%M"), at=at,
        groups=meta.get("groups", "-"), messages=meta.get("messages", "-"),
        todos=meta.get("todos", "-"), report=body,
    )
    with open(path, "w", encoding="utf-8") as f:
        f.write(page)
    return path


def notify(title, text, seconds=8):
    """弹一条横幅通知（失败就算了，不影响主流程）"""
    ps = (
        "Add-Type -AssemblyName System.Windows.Forms;"
        "Add-Type -AssemblyName System.Drawing;"
        "$n=New-Object System.Windows.Forms.NotifyIcon;"
        "$n.Icon=[System.Drawing.SystemIcons]::Information;"
        "$n.Visible=$true;"
        f"$n.ShowBalloonTip({seconds*1000},'{title}','{text}',"
        "[System.Windows.Forms.ToolTipIcon]::Info);"
        f"Start-Sleep -Seconds {seconds};$n.Dispose()"
    )
    try:
        subprocess.Popen(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps],
                         creationflags=0x08000000)
        return True
    except Exception:
        return False
