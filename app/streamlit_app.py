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
def show_thought(box, text: str):
    box.markdown("> " + text.strip().replace("\n", "\n> "))


def show_call(box, name: str, args: dict):
    box.markdown(f"**Calling** `{name}`")
    box.code(json.dumps(args, indent=2, default=str)[:1500], language="json")


def show_result(box, name: str, result):
    box.markdown(summarize(name, result))
    blob = json.dumps(result, indent=2, default=str)
    if len(blob) > MAX_JSON_CHARS:
        blob = blob[:MAX_JSON_CHARS] + "\n… (truncated)"
    box.code(blob, language="json")


def render_steps(trace, expanded: bool):
    """Finished-message version of the live working box: same items, same order."""
    steps = [t for t in trace if "thought" in t or "tool" in t]
    if not steps:
        return
    with st.status(f"Done · {len(steps)} step{'s' if len(steps) != 1 else ''}", state="complete", expanded=expanded) as box:
        for t in trace:
            if "thought" in t:
                show_thought(box, t["thought"])
            elif "note" in t:
                box.markdown(t["note"])
            elif "tool" in t:
                show_call(box, t["tool"], t["args"])
                show_result(box, t["tool"], t["result"])


def summarize(name: str, r) -> str:
    """One-line description of a tool result for the live status box."""
    if not isinstance(r, dict):
        return "✓ Returned results"
    if "error" in r:
        return f"⚠️ **Error:** {str(r['error'])[:200]}"
    if name == "execute_sql":
        return f"✓ {r.get('row_count', 0)} rows" + (" (truncated)" if r.get("truncated") else "")
    if name == "get_bottleneck_machines":
        b = r.get("bottleneck")
        return f"✓ Bottleneck ({r.get('metric')}): `{b['machine']}`" if b else "✓ No ranked machines"
    if name == "get_database_schema":
        return f"✓ {len(r.get('tables', {}))} table(s)"
    return "✓ Returned results"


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
            render_steps(m.get("trace", []), expanded=(i == len(ss["messages"]) - 1))
            with st.container(key=f"ans_{i}"):
                st.markdown(m["text"])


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
    idx = len(ss["messages"])  # index the assistant message will get
    with body:
        status = st.status("Working…", expanded=True)
        with st.container(key=f"ans_{idx}"):
            answer_ph = st.empty()
        steps = {"n": 0}
        live = {"think": "", "think_ph": None, "answer": ""}

        def on_event(kind, p):
            if kind == "thought_delta":
                if live["think_ph"] is None:
                    live["think_ph"] = status.empty()
                live["think"] += p
                show_thought(live["think_ph"], live["think"])
            elif kind == "thought":
                steps["n"] += 1
                live["think"], live["think_ph"] = "", None
            elif kind == "text_delta":
                live["answer"] += p
                answer_ph.markdown(live["answer"])
            elif kind == "tool_call":
                steps["n"] += 1
                if live["answer"]:  # text written before a tool call is narration, not the answer
                    status.markdown(live["answer"].strip())
                    live["answer"] = ""
                    answer_ph.empty()
                show_call(status, p["name"], p["args"])
            elif kind == "tool_result":
                show_result(status, p["name"], p["result"])
            status.update(label=f"Working… step {steps['n'] + 1}", state="running", expanded=True)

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
