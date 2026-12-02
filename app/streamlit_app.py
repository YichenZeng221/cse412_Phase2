"""Streamlit chat UI. Run from the project root:  streamlit run app/streamlit_app.py"""
import json
import os
import traceback
from pathlib import Path

import streamlit as st
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

import ui  # noqa: E402
from agent import DEFAULT_MODEL, ask, describe_error, make_client  # noqa: E402
from tools import ping  # noqa: E402

st.set_page_config(page_title="Mini-Fab Data Agent", page_icon="🔬", layout="centered", initial_sidebar_state="expanded")
ui.inject()

EXAMPLES = [
    "Which machines belong to E001?",
    "Find the bottleneck machines in E001",
    "Compare machine performance between 0-6-0-235 and 6-0-0-235",
    "Show a trajectory's observations ordered by time",
]
MAX_JSON_CHARS = 6000

ss = st.session_state
ss.setdefault("contents", [])   # Gemini history
ss.setdefault("messages", [])   # what we render
ss.setdefault("tokens", 0)
if "db" not in ss:
    ss["db"] = ping()


def reset():
    for k in ("contents", "messages", "tokens", "pending"):
        ss.pop(k, None)


# ---------------------------------------------------------------- sidebar
with st.sidebar:
    st.html(ui.brand())
    if st.button("New conversation", type="primary", icon=":material/add:", width="stretch"):
        reset()
        st.rerun()
    session_ph = st.empty()

    db = ss["db"]
    ping_text = f"Ping OK · {db['ms']} ms" if db["ok"] else (db["error"] or "Connection failed")
    with st.container(key="status_card" if db["ok"] else "status_card_bad"):
        st.html(ui.status_rows(
            db["ok"],
            os.environ.get("PGUSER", "agent_ro"),
            f"{os.environ.get('PGHOST', 'localhost')}:{os.environ.get('PGPORT', '5432')}",
            os.environ.get("GEMINI_MODEL", DEFAULT_MODEL).removeprefix("models/"),
            ping_text,
        ))
        if st.button("Test database", icon=":material/database:", width="stretch", key="test_db"):
            ss["db"] = ping()
            st.rerun()


def draw_session():
    users = [m for m in ss["messages"] if m["role"] == "user"]
    session_ph.html(ui.session_block(users[0]["text"] if users else None, len(users), ss["tokens"]))


draw_session()


# ---------------------------------------------------------------- rendering helpers
def render_trace(trace):
    thoughts = [t for t in trace if "thought" in t]
    tools = [t for t in trace if "tool" in t]
    if thoughts:
        tokens = sum(t.get("tokens") or 0 for t in thoughts)
        with st.expander(f"Reasoning · {tokens:,} tokens" if tokens else "Reasoning"):
            st.markdown("\n\n".join(t["thought"] for t in thoughts))
    if tools:
        with st.expander(f"Database tool calls ({len(tools)})"):
            for t in tools:
                st.markdown(f"`{t['tool']}`")
                blob = json.dumps({"arguments": t["args"], "result": t["result"]}, indent=2, default=str)
                if len(blob) > MAX_JSON_CHARS:
                    blob = blob[:MAX_JSON_CHARS] + "\n… (truncated)"
                st.code(blob, language="json")


def retry(i: int):
    msgs = ss["messages"]
    ss["pending"] = msgs[i]["question"]
    del msgs[i - 1:i + 1]  # the user message and the error card; the question is asked again
    st.rerun()


def render_error(i: int, m: dict):
    e = m["error"]
    with st.container(key=f"err_{i}"):
        st.markdown(f"**{e['title']}**")
        st.write(e["message"])
        if st.button("Retry request", key=f"retry_{i}", icon=":material/refresh:"):
            retry(i)
        with st.expander("Technical error details"):
            st.code(e["details"], language="text")


def render_message(i: int, m: dict):
    if m["role"] == "user":
        st.html(ui.user_bubble(m["text"]))
        return
    av, body = st.columns([1, 14], gap="small")
    av.html(ui.assistant_avatar(error=bool(m.get("error"))))
    with body:
        if m.get("error"):
            render_error(i, m)
        else:
            with st.container(key=f"ans_{i}"):
                st.markdown(m["text"])
                render_trace(m.get("trace", []))


# ---------------------------------------------------------------- main
question = st.chat_input("Ask about fab experiments, machines, or bottlenecks…") or ss.pop("pending", None)

if not ss["messages"] and not question:
    st.html(ui.welcome(ss["db"]["ok"]))
    with st.container(horizontal=True, key="chips"):
        for i, ex in enumerate(EXAMPLES):
            if st.button(ex, key=f"chip_{i}"):
                ss["pending"] = ex
                st.rerun()

for i, m in enumerate(ss["messages"]):
    render_message(i, m)

if question:
    ss["messages"].append({"role": "user", "text": question})
    draw_session()
    st.html(ui.user_bubble(question))
    av, body = st.columns([1, 14], gap="small")
    av.html(ui.assistant_avatar())
    result = None
    with body:
        status = st.status("Working…", expanded=True)
        steps = {"n": 0}

        def on_event(kind, p):
            if kind == "thought":
                steps["n"] += 1
                status.write("Reasoning about the question…")
            elif kind == "tool_call":
                steps["n"] += 1
                status.write(f"Calling `{p['name']}`")
            elif kind == "tool_result":
                r = p["result"]
                status.write("Tool error: " + r["error"] if isinstance(r, dict) and "error" in r else "Tool returned results")
            status.update(label=f"Working… step {steps['n']}", state="running", expanded=True)

        try:
            answer, trace = ask(make_client(), ss["contents"], question, on_event)
            result = {"role": "assistant", "text": answer, "trace": trace}
            ss["tokens"] += sum(t.get("usage", 0) for t in trace)
        except Exception as e:  # missing key, quota, overload, network
            title, message = describe_error(e)
            result = {"role": "assistant", "question": question,
                      "error": {"title": title, "message": message, "details": traceback.format_exc()}}
    ss["messages"].append(result)
    st.rerun()
