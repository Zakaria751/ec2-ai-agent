import json
import os

import streamlit as st
from dotenv import load_dotenv
from groq import Groq

load_dotenv()
import ec2_tools as ec2

MODEL = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile")

SYSTEM_PROMPT = f"""You are an AWS EC2 assistant working in region {ec2.REGION}.
- Allowed instance types: {', '.join(sorted(ec2.ALLOWED_INSTANCE_TYPES))}. Default: {ec2.DEFAULT_INSTANCE_TYPE}.
- Only ONE instance per request.
- Use create_instance to create, terminate_instance to terminate, list_instances to list.
- If the user says "terminate it", use the instance ID from earlier in the chat.
- The app asks the user to confirm. Never say an instance was created/terminated unless you see a success message.
- Be short. Reply in the user's language."""

TOOLS = [
    {"type": "function", "function": {
        "name": "create_instance",
        "description": "Create ONE EC2 instance (user must confirm).",
        "parameters": {"type": "object", "properties": {
            "instance_type": {"type": "string", "description": f"One of {sorted(ec2.ALLOWED_INSTANCE_TYPES)}"},
            "name": {"type": "string", "description": "Name tag"},
        }, "required": ["instance_type"]},
    }},
    {"type": "function", "function": {
        "name": "terminate_instance",
        "description": "Terminate ONE EC2 instance by ID (user must confirm).",
        "parameters": {"type": "object", "properties": {
            "instance_id": {"type": "string", "description": "e.g. i-0abc123"},
        }, "required": ["instance_id"]},
    }},
    {"type": "function", "function": {
        "name": "list_instances",
        "description": "List instances created by this agent.",
        "parameters": {"type": "object", "properties": {}},
    }},
]

def get_client():
    key = os.getenv("GROQ_API_KEY")
    if not key:
        st.error("GROQ_API_KEY is missing in .env")
        st.stop()
    return Groq(api_key=key)


def add_msg(role, content):
    st.session_state.messages.append({"role": role, "content": content})


def confirmation_text(p):
    if p["action"] == "create":
        return (f"⚠️ **Please confirm:** create **1** instance\n\n"
                f"- Type: `{p['instance_type']}`\n- Name: `{p['name']}`\n\n"
                "Click **Confirm** or **Cancel** (or type yes / no).")
    i = p["info"]
    return (f"⚠️ **Please confirm:** TERMINATE `{i['instance_id']}`\n\n"
            f"- Name: `{i['name']}`\n- Type: `{i['instance_type']}`\n- IP: `{i['public_ip']}`\n\n"
            "Click **Confirm** or **Cancel** (or type yes / no).")


def handle_tool(name, args, already_have_action):
    """Returns (result_for_llm, pending_action)."""
    if name == "list_instances":
        return ec2.list_instances(), None
    if already_have_action:  # Guardrail 2: one action per request
        return {"error": "Only one instance per request."}, None
    try:
        if name == "create_instance":
            itype, nm = ec2.validate_create(args.get("instance_type"), args.get("name"))
            return None, {"action": "create", "instance_type": itype, "name": nm}
        if name == "terminate_instance":
            info = ec2.validate_terminate(args.get("instance_id"))
            return None, {"action": "terminate", "instance_id": info["instance_id"], "info": info}
    except ec2.GuardrailError as e:
        return {"error": str(e)}, None
    return {"error": f"Unknown tool {name}"}, None


def run_agent():
    client = get_client()
    msgs = [{"role": "system", "content": SYSTEM_PROMPT}] + [
        {"role": m["role"], "content": m["content"]} for m in st.session_state.messages
    ]
    for _ in range(5):
        resp = client.chat.completions.create(
            model=MODEL, messages=msgs, tools=TOOLS, tool_choice="auto", temperature=0
        )
        msg = resp.choices[0].message
        if not msg.tool_calls:          # normal text answer
            return msg.content or ""

        msgs.append({"role": "assistant", "content": msg.content or "", "tool_calls": [
            {"id": tc.id, "type": "function",
             "function": {"name": tc.function.name, "arguments": tc.function.arguments}}
            for tc in msg.tool_calls
        ]})
        pending = None
        for tc in msg.tool_calls:
            try:
                args = json.loads(tc.function.arguments or "{}")
            except json.JSONDecodeError:
                args = {}
            result, new_pending = handle_tool(tc.function.name, args, pending is not None)
            if new_pending:
                pending = new_pending
                result = {"status": "waiting for user confirmation"}
            msgs.append({"role": "tool", "tool_call_id": tc.id, "content": json.dumps(result)})

        if pending:                     
            st.session_state.pending = pending
            return confirmation_text(pending)
    return "Sorry, please try again."


def execute_pending():
    p = st.session_state.pending
    st.session_state.pending = None
    with st.spinner("Working on AWS..."):
        if p["action"] == "create":
            r = ec2.create_instance(p["instance_type"], p["name"])
            if r["ok"]:
                tags = ", ".join(f"{k}={v}" for k, v in r["tags"].items())
                add_msg("assistant",
                        f"✅ Instance created!\n\n- **Instance ID:** `{r['instance_id']}`\n"
                        f"- **Public IP:** `{r['public_ip']}`\n- Type: `{r['instance_type']}`\n"
                        f"- State: `{r['state']}`\n- Tags: {tags}")
            else:
                add_msg("assistant", f"❌ {r['error']}")
        else:
            r = ec2.terminate_instance(p["instance_id"])
            if r["ok"]:
                add_msg("assistant", f"🗑️ `{r['instance_id']}` is terminating "
                                     f"({r['previous_state']} → {r['current_state']}).")
            else:
                add_msg("assistant", f"❌ {r['error']}")


def cancel_pending():
    st.session_state.pending = None
    add_msg("assistant", "👍 Cancelled. Nothing was changed.")

st.set_page_config(page_title="EC2 AI Agent", page_icon="☁️")
st.title("☁️ AI Agent for EC2 Automation")
st.caption(f"Model: {MODEL} | Region: {ec2.REGION}")

if "messages" not in st.session_state:
    st.session_state.messages = [{"role": "assistant",
        "content": "Hi! Ask me to create or terminate an EC2 instance."}]
if "pending" not in st.session_state:
    st.session_state.pending = None

with st.sidebar:
    st.header("Guardrails")
    st.markdown(
        f"- Types: {', '.join(sorted(ec2.ALLOWED_INSTANCE_TYPES))}\n"
        "- One instance per request\n"
        "- Confirmation before create/terminate\n"
        "- Tags on every instance\n"
        "- No keys in code"
    )
    if st.button("List my instances"):
        r = ec2.list_instances()
        if r["ok"]:
            st.dataframe(r["instances"])
        else:
            st.error(r["error"])

for m in st.session_state.messages:
    with st.chat_message(m["role"]):
        st.markdown(m["content"])

if st.session_state.pending:
    c1, c2 = st.columns(2)
    if c1.button("✅ Confirm", type="primary", use_container_width=True):
        execute_pending()
        st.rerun()
    if c2.button("❌ Cancel", use_container_width=True):
        cancel_pending()
        st.rerun()

YES = {"yes", "y", "confirm", "ok", "نعم", "اه", "ايوه", "تمام"}
NO = {"no", "n", "cancel", "لا", "الغاء"}

if prompt := st.chat_input("Type your request..."):
    add_msg("user", prompt)
    word = prompt.strip().lower()
    if st.session_state.pending and word in YES:
        execute_pending()
    elif st.session_state.pending and word in NO:
        cancel_pending()
    else:
        st.session_state.pending = None
        try:
            add_msg("assistant", run_agent())
        except Exception as e:
            add_msg("assistant", f"❌ LLM error: {e}")
    st.rerun()