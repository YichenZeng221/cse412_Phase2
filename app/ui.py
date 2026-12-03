"""Visual layer: Stitch "Cleanroom Telemetry" tokens as CSS + small HTML helpers.

Streamlit cannot run Tailwind, so the design is rebuilt with CSS variables and
`st.container(key=...)` hooks (Streamlit adds a `st-key-<key>` class to them).
"""
from __future__ import annotations

from html import escape

import streamlit as st

LIGHT = {
    "bg": "#F9F9FD", "side": "#F3F3F7", "card": "#FFFFFF", "cont": "#EDEDF1", "cont-hi": "#E8E8EC",
    "line": "#C2C7CF", "text": "#1A1C1F", "muted": "#42474E", "primary": "#003759", "on-primary": "#FFFFFF",
    "bubble": "#D3E4F9", "on-bubble": "#1B2C3B", "err-bg": "#FFDAD6", "err-text": "#410002", "err": "#BA1A1A",
    "on-err": "#FFFFFF", "ok-bg": "#D3F2D8", "ok-text": "#073815", "ok": "#146C2E", "info-bg": "#D3E4F9",
}
DARK = {
    "bg": "#111416", "side": "#1A1C1F", "card": "#1E2023", "cont": "#282A2D", "cont-hi": "#333538",
    "line": "#42474E", "text": "#E2E2E6", "muted": "#C2C7CF", "primary": "#9ECBF8", "on-primary": "#003353",
    "bubble": "#384859", "on-bubble": "#E8F2FF", "err-bg": "#93000A", "err-text": "#FFDAD6", "err": "#FFB4AB",
    "on-err": "#690005", "ok-bg": "#0F5223", "ok-text": "#D3F2D8", "ok": "#7CDA91", "info-bg": "#384859",
}


def _vars(d: dict) -> str:
    return "".join(f"--{k}:{v};" for k, v in d.items())


def _theme_type() -> str | None:
    try:
        return st.context.theme.type  # "light" | "dark" | None
    except Exception:
        return None


STATIC_CSS = """
@import url('https://fonts.googleapis.com/css2?family=Alata&family=Instrument+Sans:wght@400;500;600;700&family=Red+Hat+Mono:wght@400;500&display=swap');
@keyframes enter{from{opacity:0;transform:translateY(4px)}to{opacity:1;transform:none}}
@keyframes pulse{0%,100%{opacity:1}50%{opacity:.35}}

.stApp{background:var(--bg);color:var(--text);font-family:'Instrument Sans',sans-serif}
.stApp h1,.stApp h2,.stApp h3{font-family:'Alata',sans-serif;font-weight:400;letter-spacing:-.25px}
.stApp code,.stApp pre,.stApp kbd,.stApp samp,.stApp [data-testid="stCode"] *{font-family:'Red Hat Mono',monospace !important}
[data-testid="stAppDeployButton"],[data-testid="stMainMenu"],[data-testid="stDecoration"],footer{display:none !important}
[data-testid="stHeader"]{background:transparent}
[data-testid="stMainBlockContainer"]{max-width:780px;padding-top:2rem;padding-bottom:7rem}

/* sidebar */
[data-testid="stSidebar"]{background:var(--side);border-right:1px solid var(--line)}
[data-testid="stSidebar"] [data-testid="stSidebarContent"]{padding-top:.5rem}
.brand{display:flex;align-items:center;gap:12px;margin:4px 0 8px}
.logo{width:32px;height:32px;border-radius:8px;background:var(--primary);color:var(--on-primary);display:flex;align-items:center;justify-content:center;font-family:'Alata',sans-serif;font-size:14px;flex:none}
.brand .name{font-weight:600;font-size:15px;line-height:18px}
.brand .sub{font-size:12px;color:var(--muted)}
.sess{border-top:1px solid var(--line);margin-top:8px;padding-top:12px}
.sess .lbl{font-size:12px;font-weight:600;color:var(--muted);margin-bottom:4px}
.sess .ttl{font-size:13px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.sess .meta{font-family:'Red Hat Mono',monospace;font-size:11px;color:var(--muted)}
[class*="st-key-status_card"]{border:1px solid var(--line);border-radius:12px;background:var(--card);padding:12px;margin-top:28vh}
.st-key-status_card_bad{border-color:var(--err)}
.kv{display:flex;justify-content:space-between;gap:8px;font-size:12px;padding:2px 0;color:var(--muted)}
.kv .v{font-family:'Red Hat Mono',monospace;color:var(--text);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.srow{display:flex;justify-content:space-between;align-items:center;font-size:12px;font-weight:600;padding-bottom:8px;margin-bottom:6px;border-bottom:1px solid var(--line)}
.badge{display:inline-flex;align-items:center;gap:6px;border-radius:9999px;padding:2px 8px;font-size:11px;font-weight:600}
.badge.ok{background:var(--ok-bg);color:var(--ok-text)}
.badge.bad{background:var(--err-bg);color:var(--err-text)}
.badge.info{background:var(--info-bg);color:var(--on-bubble)}
.dot{width:6px;height:6px;border-radius:50%;background:currentColor}
.ping{font-family:'Red Hat Mono',monospace;font-size:11px;text-align:center;padding-top:4px}
.ping.ok{color:var(--ok)}.ping.bad{color:var(--err)}

/* buttons */
.stApp .stButton button{border-radius:8px;font-weight:600;transition:background 120ms ease-out,border-color 120ms ease-out}
.stApp [data-testid="stBaseButton-secondary"]{background:var(--card);color:var(--text);border:1px solid var(--line)}
.stApp [data-testid="stBaseButton-secondary"]:hover{border-color:var(--primary);color:var(--primary)}
.stApp [data-testid="stBaseButton-primary"]{background:var(--primary);color:var(--on-primary);border:1px solid var(--primary)}
[class*="st-key-chip_"] button{border-radius:9999px !important;font-weight:400 !important;font-size:14px;padding:4px 14px}

/* welcome */
.welcome{padding-top:10vh}
.wh1{font-family:'Alata',sans-serif;font-size:36px;line-height:44px;letter-spacing:-.5px;margin:14px 0 10px}
.wp{color:var(--muted);font-size:16px;line-height:24px;max-width:640px}
.try{font-size:12px;font-weight:600;color:var(--muted);margin:26px 0 6px}

/* messages */
.urow{display:flex;justify-content:flex-end;align-items:center;gap:8px;margin:10px 0;animation:enter 200ms cubic-bezier(.2,0,0,1)}
.ububble{background:var(--bubble);color:var(--on-bubble);border-radius:12px;padding:8px 14px;font-size:14px;max-width:80%;white-space:pre-wrap}
.uav{width:28px;height:28px;border-radius:8px;background:var(--cont-hi);color:var(--muted);font-size:11px;font-weight:600;display:flex;align-items:center;justify-content:center;flex:none}
.aav{width:28px;height:28px;border-radius:8px;background:var(--primary);color:var(--on-primary);font-family:'Alata',sans-serif;font-size:12px;display:flex;align-items:center;justify-content:center;margin-top:4px}
[class*="st-key-ans_"]{border:1px solid var(--line);border-radius:12px;background:var(--card);padding:16px;animation:enter 200ms cubic-bezier(.2,0,0,1)}
[class*="st-key-ans_"] p{font-size:14px;line-height:21px}
[class*="st-key-ans_"]:not(:has([data-testid="stMarkdownContainer"])){display:none}

/* tables from markdown */
.stMarkdown table{width:100%;border-collapse:separate;border-spacing:0;border:1px solid var(--line);border-radius:8px;overflow:hidden;font-size:13px;font-variant-numeric:tabular-nums}
.stMarkdown thead th{background:var(--cont);font-size:12px;font-weight:600;color:var(--muted);padding:8px 12px;border-bottom:1px solid var(--line) !important}
.stMarkdown th,.stMarkdown td{border-left:0 !important;border-right:0 !important;border-top:0 !important}
.stMarkdown td p,.stMarkdown th p{margin:0}
.stMarkdown tbody td{padding:6px 12px;border-bottom:1px solid var(--line) !important;background:var(--card)}
.stMarkdown tbody tr:last-child td{border-bottom:0 !important}
.stMarkdown td code,.stMarkdown th code{background:transparent;padding:0;font-size:12px;color:var(--text)}

/* expanders and status */
[data-testid="stExpander"] details,[data-testid="stStatus"] details{border:1px solid var(--line);border-radius:8px;background:var(--side)}
[data-testid="stExpander"] summary,[data-testid="stStatus"] summary{font-weight:600;font-size:13px}

/* errors */
[class*="st-key-err_"]{border:1px solid var(--err);border-radius:12px;background:var(--err-bg);padding:16px;animation:enter 200ms cubic-bezier(.2,0,0,1)}
[class*="st-key-err_"] p,[class*="st-key-err_"] strong{color:var(--err-text)}
[class*="st-key-err_"] [data-testid="stExpander"] details{background:var(--card);border-color:var(--line)}
[class*="st-key-err_"] [data-testid="stExpander"] summary,[class*="st-key-err_"] [data-testid="stExpander"] p{color:var(--text)}
.aav.bad{background:var(--err-bg);color:var(--err);border:1px solid var(--err)}
[class*="st-key-retry_"] button p{color:var(--on-err) !important}
[class*="st-key-retry_"] button{background:var(--err) !important;color:var(--on-err) !important;border:1px solid var(--err) !important}

/* chat input */
[data-testid="stBottom"] > div{background:var(--bg)}
[data-testid="stChatInput"]{border-radius:12px;border:1px solid var(--line);background:var(--card)}
"""


def inject() -> None:
    t = _theme_type()
    if t == "dark":
        root = f":root{{{_vars(DARK)}}}"
    elif t == "light":
        root = f":root{{{_vars(LIGHT)}}}"
    else:  # unknown: light, with a media query for dark system setting
        root = f":root{{{_vars(LIGHT)}}}@media (prefers-color-scheme: dark){{:root{{{_vars(DARK)}}}}}"
    st.html(f"<style>{STATIC_CSS}{root}</style>")


def brand() -> str:
    return '<div class="brand"><div class="logo">mf</div><div><div class="name">Mini-Fab Agent</div><div class="sub">Fab simulation analyst</div></div></div>'


def session_block(title: str | None, turns: int, tokens: int) -> str:
    if not turns:
        body = '<div class="ttl">No messages yet</div>'
    else:
        body = f'<div class="ttl">{escape(title or "")}</div><div class="meta">{turns} turn{"s" if turns != 1 else ""} · {tokens:,} tokens</div>'
    return f'<div class="sess"><div class="lbl">Current session</div>{body}</div>'


def status_rows(ok: bool, user: str, host: str, model: str, ping_text: str) -> str:
    badge = ('<span class="badge ok"><span class="dot"></span>Connected</span>' if ok
             else '<span class="badge bad"><span class="dot"></span>Disconnected</span>')
    rows = "".join(f'<div class="kv"><span>{k}</span><span class="v">{escape(v)}</span></div>'
                   for k, v in (("DB user", user), ("Host", host), ("AI model", model)))
    ping = f'<div class="ping {"ok" if ok else "bad"}">{escape(ping_text)}</div>' if ping_text else ""
    return f'<div class="srow"><span>Status</span>{badge}</div>{rows}{ping}'


def welcome(ok: bool) -> str:
    badge = ('<span class="badge info"><span class="dot"></span>Database ready</span>' if ok
             else '<span class="badge bad"><span class="dot"></span>Database unreachable</span>')
    return (f'<div class="welcome">{badge}<div class="wh1">Ask about your semiconductor fab simulations</div>'
            '<div class="wp">Query machines, throughput, turnaround times and bottlenecks in plain language. '
            'Every answer includes the SQL tool calls and reasoning behind it.</div>'
            '<div class="try">Try an example question</div></div>')


def user_bubble(text: str) -> str:
    return f'<div class="urow"><div class="ububble">{escape(text)}</div><div class="uav">you</div></div>'


def assistant_avatar(error: bool = False) -> str:
    return '<div class="aav bad">!</div>' if error else '<div class="aav">mf</div>'
