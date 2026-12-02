"""Streamlit chat UI. Run from the project root:  streamlit run app/streamlit_app.py"""
import os
from pathlib import Path

import streamlit as st
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

from agent import make_client, ask, describe_error  # noqa: E402
from tools import run_tool  # noqa: E402

st.set_page_config(page_title="Mini-Fab Data Agent", page_icon="🏭", layout="wide")
st.title("🏭 Two-Stage Mini-Fab Data Agent")

@st.dialog("Something went wrong")
def error_dialog(title: str, message: str, question: str):
    st.error(f"**{title}**")
    st.write(message)
    c1, c2 = st.columns(2)
    if c1.button("Retry", type="primary"):
        st.session_state["pending"] = question
        st.rerun()
    if c2.button("Close"):
        st.rerun()


def render_trace(trace):
    for t in trace:
        if "thought" in t:
            label = "💭 Reasoning" + (f" ({t['tokens']} tokens)" if t.get("tokens") else "")
            with st.expander(label):
                st.markdown(t["thought"])
        else:
            with st.expander(f"🔧 {t['tool']}"):
                st.json(t["args"])
                st.json(t["result"], expanded=False)


EXAMPLES = [
    "Show the available information for experiment E001.",
    "Which machines belong to E001?",
    "Find the bottleneck machines in E001 by throughput and by turnaround.",
    "Compare machine performance between experiments 0-6-0-235 and 6-0-0-235.",
    "Give the average observed values for the first numeric trajectory of E001's machine a1.",
]

with st.sidebar:
    st.subheader("Connection")
    st.caption(
        f"DB: `{os.environ.get('PGUSER', 'agent_ro')}@{os.environ.get('PGHOST', 'localhost')}:"
        f"{os.environ.get('PGPORT', '5432')}/{os.environ.get('PGDATABASE', 'cse412_team19')}`"
    )
    st.caption(f"Model: `{os.environ.get('GEMINI_MODEL', 'gemini-2.5-flash')}`")
    if st.button("Test database"):
        r = run_tool("get_database_schema", {})
        st.error(r["error"]) if "error" in r else st.success(f"Connected, {len(r['tables'])} tables")
    if st.button("New conversation"):
        st.session_state.clear()
        st.rerun()
    st.subheader("Try")
    for ex in EXAMPLES:
        if st.button(ex, key=ex):
            st.session_state["pending"] = ex

st.session_state.setdefault("contents", [])   # Gemini history
st.session_state.setdefault("messages", [])   # what we render

for m in st.session_state["messages"]:
    with st.chat_message(m["role"]):
        st.markdown(m["text"])
        render_trace(m.get("trace", []))

question = st.chat_input("Ask about the experiments…") or st.session_state.pop("pending", None)
if question:
    st.session_state["messages"].append({"role": "user", "text": question})
    with st.chat_message("user"):
        st.markdown(question)
    error = None
    with st.chat_message("assistant"):
        status = st.status("Working…", expanded=True)

        def on_event(kind, p):
            if kind == "thought":
                status.markdown("💭 " + p["text"])
            elif kind == "tool_call":
                status.write(f"🔧 Calling `{p['name']}`")
                status.json(p["args"])
            elif kind == "tool_result":
                r = p["result"]
                status.write("⚠️ Tool error: " + r["error"] if isinstance(r, dict) and "error" in r else "✅ Tool returned")

        try:
            answer, trace = ask(make_client(), st.session_state["contents"], question, on_event)
        except Exception as e:  # missing key, quota, overload, network
            error = describe_error(e)
            status.update(label="Failed", state="error", expanded=False)
        if error is None:
            status.update(label="Done", state="complete", expanded=False)
            st.markdown(answer)
            render_trace(trace)
    if error is None:
        st.session_state["messages"].append({"role": "assistant", "text": answer, "trace": trace})
    else:
        st.session_state["messages"].pop()  # drop the unanswered question; Retry re-asks it
        error_dialog(error[0], error[1], question)
