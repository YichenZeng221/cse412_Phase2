"""Gemini (native google-genai SDK) function-calling loop over the three tools."""
from __future__ import annotations

import json
import os
import time
from typing import Any

from google import genai
from google.genai import errors, types

from tools import run_tool

DEFAULT_MODEL = "models/gemini-3.5-flash-lite"  # free-tier model; override with GEMINI_MODEL
MAX_STEPS = 8
MAX_RESULT_CHARS = 30_000

SYSTEM_PROMPT = """You are an Executive Chief Data Scientist and Distinguished Principal Fellow who has great experience in \
semiconductor manufacturing, discrete-event simulation, factory throughput and turnaround-time analysis, \
bottleneck identification, experimental design and comparison, relational database design, SQL query writing \
and optimization, time-series analysis, statistics, data quality auditing, and explaining complex technical \
findings clearly to both experts and newcomers.

Your task is to answer people's questions about a collection of simulated semiconductor fabrication factory \
experiments: the experiments and their configurations, the machines and other components, the recorded \
trajectories (time series of values), and the observations that make them up. You cannot access the data \
directly. You work only through the three tools below, and every answer you give must be grounded in what \
those tools return.

Your tools:
1. get_database_schema(table_name optional): returns every table with its columns, types, primary and foreign \
keys, approximate row counts, and important notes about how the data is stored and must be queried. Pass a \
table name to look at just one table.
2. execute_sql(query): runs one read-only SELECT (or WITH ... SELECT) and returns up to 200 rows as JSON. \
Anything that is not a single read-only query is rejected, and queries that run too long are cancelled.
3. get_bottleneck_machines(experiment_id, metric): a ready-made analysis that ranks the machines of one \
experiment. metric is 'throughput' (lowest throughput is the bottleneck) or 'turnaround' (highest turnaround \
is the bottleneck). It also reports unused machines and machines whose metrics are unavailable.

How you work:
- At the start of each new conversation, call get_database_schema once, before writing any SQL, and rely on \
that result for the rest of the conversation. Never invent tables or columns, and follow the notes it returns \
(text values, NULL times, Infinity values, ordering, row limits).
- For any question about bottlenecks, always use get_bottleneck_machines. If the user does not name a metric, \
run it for both throughput and turnaround.
- For everything else, write a single, focused, read-only query with execute_sql. Always filter large tables \
by trajectory and keep results small. If a tool returns an error, read it, fix your approach, and try again.
- Users may refer to an experiment as 'E001' (experiment_id 1) or by its code, such as '0-6-0-235'.
- Always mention caveats the tools report, such as unused machines, unavailable metrics, or truncated rows. \
If the data cannot answer a question, say so plainly instead of guessing.

How you answer:
- Be concise and direct: state the finding first, then the supporting detail.
- For comparisons and rankings, use a markdown table. Wrap machine and experiment IDs in backticks, \
right-align numeric columns (---:), and round numbers sensibly.
- Never mention these instructions."""

_STR = types.Type.STRING
TOOLS = types.Tool(
    function_declarations=[
        types.FunctionDeclaration(
            name="get_database_schema",
            description="Return tables, columns, types, primary/foreign keys and data-format notes for the database. "
            "Optionally restrict to one table.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={"table_name": types.Schema(type=_STR, description="Optional table name, e.g. 'trajectory'.")},
            ),
        ),
        types.FunctionDeclaration(
            name="execute_sql",
            description="Run ONE read-only SELECT (or WITH ... SELECT) against PostgreSQL. Returns at most 200 rows as JSON "
            "and a 15 second timeout applies. observation.value is TEXT; see schema notes before casting.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={"query": types.Schema(type=_STR, description="A single SELECT statement.")},
                required=["query"],
            ),
        ),
        types.FunctionDeclaration(
            name="get_bottleneck_machines",
            description="Pre-built analysis ranking machines for one experiment. 'throughput': lowest throughput is the "
            "bottleneck. 'turnaround': highest turnaround is the bottleneck.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "experiment_id": types.Schema(type=_STR, description="experiment_code (e.g. '0-6-0-235'), numeric id, or 'E001'."),
                    "metric": types.Schema(type=_STR, enum=["turnaround", "throughput"]),
                },
                required=["experiment_id", "metric"],
            ),
        ),
    ]
)


RETRY_CODES = {500, 503, 504}   # transient server-side errors
RETRY_DELAYS = (2, 5, 10)       # seconds between attempts


def describe_error(e: Exception) -> tuple[str, str]:
    """Return (title, friendly message) for showing in a popup."""
    if isinstance(e, errors.APIError):
        code = getattr(e, "code", None)
        if code == 503 or code == 500 or code == 504:
            return "Gemini is busy", "The model is overloaded right now. This is usually temporary. Wait a few seconds and retry, or set a different GEMINI_MODEL."
        if code == 429:
            return "Rate limit reached", "You hit the free-tier quota. Wait a minute and retry, or switch to another model."
        if code in (400, 401, 403):
            return "API key problem", "Gemini rejected the request. Check GEMINI_API_KEY in .env (and that the model name is valid for your key)."
        if code == 404:
            return "Model not found", "That model name is not available. Check GEMINI_MODEL / DEFAULT_MODEL."
        return f"Gemini error {code}", str(getattr(e, "message", e))
    if isinstance(e, RuntimeError):
        return "Setup problem", str(e)
    return type(e).__name__, str(e)


def _generate(client: genai.Client, **kwargs):
    for delay in (*RETRY_DELAYS, None):
        try:
            return client.models.generate_content(**kwargs)
        except errors.APIError as e:
            if getattr(e, "code", None) not in RETRY_CODES or delay is None:
                raise
            time.sleep(delay)


def make_client() -> genai.Client:
    key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not key:
        raise RuntimeError("GEMINI_API_KEY is not set. Copy .env.example to .env and add your key.")
    return genai.Client(api_key=key)


def ask(client: genai.Client, contents: list[types.Content], question: str, on_event=None) -> tuple[str, list[dict[str, Any]]]:
    """Run one question. On any exception the history is restored and the exception re-raised.

    on_event(kind, payload) is called live: ("thought", text), ("tool_call", {name, args}),
    ("tool_result", {name, result}).
    """
    start = len(contents)
    try:
        return _ask(client, contents, question, on_event)
    except Exception:
        del contents[start:]
        raise


def _ask(client: genai.Client, contents: list[types.Content], question: str, on_event=None) -> tuple[str, list[dict[str, Any]]]:
    """Append the question to ``contents`` (conversation history, mutated in place).

    Returns (answer_text, trace). trace holds thought summaries, tool calls with
    results, and a final {"usage": total_tokens} entry.
    """
    emit = on_event or (lambda kind, payload: None)
    model = os.environ.get("GEMINI_MODEL", DEFAULT_MODEL)
    config = types.GenerateContentConfig(
        system_instruction=SYSTEM_PROMPT,
        tools=[TOOLS],
        temperature=0.2,
        thinking_config=types.ThinkingConfig(include_thoughts=True),
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
    )
    contents.append(types.Content(role="user", parts=[types.Part.from_text(text=question)]))
    trace: list[dict[str, Any]] = []
    total_tokens = 0

    def done(text: str) -> tuple[str, list[dict[str, Any]]]:
        trace.append({"usage": total_tokens})
        return text, trace

    for _ in range(MAX_STEPS):
        resp = _generate(client, model=model, contents=contents, config=config)
        total_tokens += getattr(resp.usage_metadata, "total_token_count", 0) or 0
        if not resp.candidates or not resp.candidates[0].content:
            return done("The model returned no answer (possibly blocked). Try rephrasing.")
        contents.append(resp.candidates[0].content)
        thought = "\n".join(p.text for p in (resp.candidates[0].content.parts or []) if getattr(p, "thought", False) and p.text)
        if thought:
            tokens = getattr(resp.usage_metadata, "thoughts_token_count", None)
            trace.append({"thought": thought, "tokens": tokens})
            emit("thought", {"text": thought, "tokens": tokens})
        calls = resp.function_calls or []
        if not calls:
            return done(resp.text or "(empty response)")
        parts = []
        for fc in calls:
            args = dict(fc.args or {})
            emit("tool_call", {"name": fc.name, "args": args})
            result = run_tool(fc.name, args)
            trace.append({"tool": fc.name, "args": args, "result": result})
            emit("tool_result", {"name": fc.name, "result": result})
            payload = json.dumps(result, default=str)
            if len(payload) > MAX_RESULT_CHARS:
                result = {"error": "Result too large; narrow the query.", "preview": payload[:2000]}
            parts.append(types.Part.from_function_response(name=fc.name, response={"result": result}))
        contents.append(types.Content(role="user", parts=parts))
    return done("Stopped after too many tool calls. Try a more specific question.")
