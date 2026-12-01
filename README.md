# ☁️ AI Agent for EC2 Automation

A chat-based AI agent that **creates and terminates Amazon EC2 instances** from plain-language requests.

- **LLM:** Groq (free) with tool calling, model `openai/gpt-oss-20b`
- **AWS SDK:** Python `boto3`
- **Chat UI:** Streamlit
- **Environment:** AWS Academy Sandbox (`us-east-1`)

## How it works

```
User (chat) ──► Streamlit ──► Groq LLM (tool calling)
                                   │
                                   ▼  the LLM can only *request* a tool
                         Guardrails (validation in code)
                                   │
                                   ▼  create / terminate wait for the user
                         Confirm / Cancel buttons
                                   │
                                   ▼
                            boto3 ──► Amazon EC2
```

1. The user asks for an instance, e.g. *"Create a t2.micro instance called web-test"*.
2. The LLM calls the `create_instance` tool, and the code validates the request.
3. The app shows a confirmation message with **Confirm** / **Cancel** buttons.
4. After confirmation, the instance is created and the bot returns its **Instance ID** and **Public IP**.
5. The user says *"terminate it"*, confirms, and the instance is terminated.

## Guardrails (enforced in code)

| Guardrail | How it is enforced | Where |
|---|---|---|
| **micro/small instance types only** | Allow-list `t2.micro`, `t2.small`, `t3.micro`, `t3.small`; anything else raises `GuardrailError` | `ec2_tools.py` → `ALLOWED_INSTANCE_TYPES`, `validate_create()` |
| **One instance per request** | `MinCount=1, MaxCount=1` in `run_instances`; if the LLM requests more than one action in a message, the extra ones are rejected | `ec2_tools.py` → `create_instance()`, `app.py` → `handle_tool()` |
| **Confirmation before any create or terminate** | The LLM never executes actions. Requests are stored as *pending*, and they only run when the user clicks **Confirm** (or types *yes*) | `app.py` → `run_agent()`, `execute_pending()` |
| **Tags on every instance** | `Name`, `ManagedBy=ec2-ai-agent`, `Owner`, `Project`, `CreatedAt` on the instance **and** its EBS volume | `ec2_tools.py` → `create_instance()` |
| **No keys in the code** | Groq key read from `.env` (ignored by git); AWS credentials read by boto3 from `~/.aws/credentials` | `.env.example`, `.gitignore` |

**Extra safety:** the agent refuses to terminate any instance it did not create, because it checks for the `ManagedBy=ec2-ai-agent` tag. It also re-validates every action right before calling AWS (defense in depth).

## Project structure

```
ec2-ai-agent/
├── app.py            # Streamlit chat UI + Groq tool-calling agent + confirmation flow
├── ec2_tools.py      # boto3 functions + all guardrails
├── requirements.txt  # Python dependencies
├── .env.example      # template for environment variables (no real keys)
└── .gitignore        # keeps .env and venv out of git
```

## Setup and run

### 1. Install
```powershell
python -m venv venv
.\venv\Scripts\activate
pip install -r requirements.txt
```

### 2. Groq API key
Create a free key at [console.groq.com](https://console.groq.com), then copy `.env.example` to `.env` and fill in your key:
```
GROQ_API_KEY=your_groq_api_key_here
GROQ_MODEL=openai/gpt-oss-20b
AWS_REGION=us-east-1
OWNER_TAG=your_name
```

### 3. AWS Academy credentials
1. Start the Sandbox lab and wait until the indicator is green.
2. Open **Details → Show → AWS CLI** and copy the credentials block.
3. Paste it into `C:\Users\<you>\.aws\credentials` (`~/.aws/credentials` on Linux/macOS).

> AWS Academy credentials expire with each lab session, so copy them again after every **Start Lab**.

### 4. Run
```powershell
streamlit run app.py
```
Then open http://localhost:8501.

## Example conversation

| User | Agent |
|---|---|
| Create a t2.micro instance called web-test | ⚠️ Please confirm: create 1 instance (t2.micro, web-test) → **Confirm** |
| *(Confirm)* | ✅ Instance created: ID `i-08d6753c1205dac53`, Public IP `107.20.44.235` |
| terminate it | ⚠️ Please confirm: TERMINATE `i-08d6753c1205dac53` → **Confirm** |
| *(Confirm)* | 🗑️ Instance is terminating (running → shutting-down) |
| Create a t2.large instance | ❌ Only t2.micro, t2.small, t3.micro, t3.small are allowed |
| Create 3 instances | ❌ I can only create one instance per request |

## Author
**Zakaria**, Cloud Computing bonus assignment
