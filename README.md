# Pitay Sales Automation

A portfolio MVP for a Persian-language sales and support desk. It routes inbound messages, extracts wholesale order details, prepares draft replies and records approved wholesale inquiries in a local demo CRM.

## Run the demo

Python 3.11 or newer. The demo uses deterministic agents and sample business rules. It starts without credentials or network calls.

Windows PowerShell, from the project directory:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install .
.\.venv\Scripts\python.exe -m uvicorn automation.api:app --host 127.0.0.1 --port 8001
```

On macOS/Linux, use `.venv/bin/python` in the last two commands. Open [the Persian review desk](http://127.0.0.1:8001/) or [the API docs](http://127.0.0.1:8001/docs).

Try this sample message:

> برای فروشگاهم ۲۰ بسته ۵۰۰ گرمی می‌خوام. عمده هم می‌فروشید؟

The case shows the wholesale category, 20 packages, 500 grams per package, and a draft. Click **تأیید** to store a lead in the demo CRM. Review leaves the reply in the application and does not send anything to a customer.

## Architecture

```mermaid
flowchart TD
    W["n8n webhook or Persian desk"] --> A["FastAPI intake"]
    A --> R["OpenClaw classification"]
    R --> H["Hermes draft and order details"]
    H --> S["SQLite review queue"]
    S --> O["Operator approval"]
    O -->|Approved wholesale| C["Demo CRM"]
```

| Component | Responsibility |
| --- | --- |
| n8n | Receives inbound webhooks, calls the intake API and forwards its response status and body. |
| FastAPI service | Orchestrates agent calls, validates structured outputs and manages case state. |
| OpenClaw | Selects wholesale, product, order status or general support. |
| Hermes | Drafts a reply using the sample playbook and extracts stated wholesale package quantity and weight. |
| SQLite | Stores incoming cases and approved wholesale leads. |

A sender must supply a stable UUID per event. Replaying a completed event with the same message and source returns the existing case. Reusing an event ID for a different payload yields HTTP 409. A failed stage is recorded and can be retried using the same event. A database lease prevents simultaneous retries from running both agents twice under normal timing, and a replaced worker cannot overwrite the new worker's result. Approval and lead creation commit in one transaction.

## Import the n8n workflow

1. Run the FastAPI app, then import `n8n/pitay-intake.json` into n8n.
2. In **Process Intake**, update the URL if n8n runs on another host or inside a container. Use the FastAPI address reachable from the n8n process. The default `127.0.0.1:8001` assumes both are running on the same host without container isolation.
3. Click **Listen for test event** on the webhook and use its displayed **Test URL**. n8n defaults to `http://localhost:5678/webhook-test/pitay-intake` for a local instance.
4. Send a sample event with PowerShell:

```powershell
$sample = @{
  event_id = [guid]::NewGuid().ToString()
  message = "برای فروشگاهم ۲۰ بسته ۵۰۰ گرمی می‌خوام. عمده هم می‌فروشید؟"
} | ConvertTo-Json -Compress
Invoke-RestMethod -Uri "http://localhost:5678/webhook-test/pitay-intake" `
  -Method Post -ContentType "application/json; charset=utf-8" `
  -Body ([System.Text.Encoding]::UTF8.GetBytes($sample))
```

Use the same `$sample` to test replay. Start the test listener again before sending another test event. For sustained use, configure webhook authentication in n8n and publish the workflow, then use its production URL. In live mode configure a Header Auth credential in the outbound **Process Intake** node with `Authorization: Bearer <PITAY_OPERATOR_TOKEN>`. Keep that credential in n8n and out of the workflow file.

## Use OpenClaw and Hermes

Configure the model provider for each agent separately before turning on live mode. Agent role examples are in `agents/`. Use dedicated, least-privilege agent configurations with tools and external account access disabled for these two roles. The application sends customer messages and the relevant playbook entry to the configured endpoints.

- **OpenClaw**: enable `gateway.http.endpoints.chatCompletions.enabled` in its configuration, configure an agent such as `pitay-intake` and use the gateway token. Default routing target is `openclaw/pitay-intake`. [OpenClaw HTTP interface](https://docs.openclaw.ai/gateway/openai-http-api)
- **Hermes**: enable its HTTP API with `API_SERVER_ENABLED=true`, set `API_SERVER_KEY`, select the model or API route used for drafting, and start its gateway. Set `HERMES_MODEL` to the alias your instance accepts. [Hermes API server](https://github.com/NousResearch/hermes-agent/blob/main/website/docs/user-guide/features/api-server.md)
- Set environment values in the shell that starts FastAPI. On PowerShell use `$env:NAME = "<value>"`. Both agent tokens and an operator token are required together to enable live mode. Use the operator token in the review desk and in the n8n HTTP node.

| Variable | Default |
| --- | --- |
| `OPENCLAW_BASE_URL` | `http://127.0.0.1:18789/v1` |
| `OPENCLAW_MODEL` | `openclaw/pitay-intake` |
| `OPENCLAW_TOKEN` | empty |
| `HERMES_BASE_URL` | `http://127.0.0.1:8642/v1` |
| `HERMES_MODEL` | `hermes-agent` |
| `HERMES_TOKEN` | empty |
| `PITAY_OPERATOR_TOKEN` | empty in local demo |
| `PITAY_DATABASE` | `data/pitay.sqlite3` |

## HTTP endpoints

| Method and path | Purpose |
| --- | --- |
| `GET /health` | Reports demo or live mode. |
| `POST /api/v1/events` | Classify and draft from an event ID and message. A running case returns 202 and an agent failure returns 502 with a case record. |
| `GET /api/v1/cases` | Latest 50 cases for operator review. |
| `POST /api/v1/cases/{event_id}/review` | Accepts `{"decision":"approve"}` or `{"decision":"reject"}`. |
| `GET /api/v1/leads` | Latest 50 approved wholesale leads with extracted details. |

## Tests and scope

```bash
python -m unittest discover -s tests -v
```

The tests cover the demo, both HTTP agent adapters against mock endpoints, operator auth, repeat delivery, invalid model output, lease expiry and human approval. The imported workflow was tested on n8n 2.50.15 against the demo API. The end-to-end checks covered webhook intake, retry, conflict, invalid input, approval, and an unavailable API. The demo CRM stores leads in SQLite. An external CRM connection and customer-message delivery are outside this portfolio demo. API schemas validate the shape of the model data, so an operator still reviews generated text and extracted order details before approval. Use simulated messages with the local demo.
