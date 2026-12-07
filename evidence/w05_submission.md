# Weekly Submission – W05 / Member dlqtrung

**Feature (F01–F04 or Foundation):** Foundation for read-only, evidence-grounded Jira agent

**What I studied (2–3 concepts):**

1. **AI agent loop and tools:** [AI Agents Course, Unit 1](https://huggingface.co/learn/agents-course/en/unit1/introduction) on Hugging Face. Learned the think → act → observe cycle and how a Python function can be exposed as a tool.
2. **Agent orchestration:** Reviewed the [Agents SDK quickstart](https://developers.openai.com/api/docs/guides/agents/quickstart) and [openai-agents-python](https://openai.github.io/openai-agents-python/) SDK documentation to understand agent setup, tool handoffs, and run results.
3. **Read-only controls and evidence grounding:** A narrowly scoped tool set, project authorization before dispatch, and source-backed tool results help prevent unauthorized access and keep summaries tied to retrieved Jira records.

**What I built (summary + key modules):**

- [`app/rag.py`](../app/rag.py) exposes `POST /jira-agent` while retaining the existing RAG API routes.
- [`app/services/openai_service.py`](../app/services/openai_service.py) runs the Jira agent with three read-only SDK tools, rejects unauthorized or write requests before tool execution, and returns invocation records and token/price usage.
- [`app/tools/jira_tools.py`](../app/tools/jira_tools.py) wraps the synthetic Jira fixture and derives overdue/blocker flags locally.
- [`app/prompts/jira_agent.md`](../app/prompts/jira_agent.md) constrains responses to tool-returned evidence.
- [`app/agent_logging.py`](../app/agent_logging.py) provides reusable agent-prefixed logging to `logs/agent_log.txt`.
- [`assignments/w05/run_agent.py`](../assignments/w05/run_agent.py) runs the 20 scenarios and stores individual run results; [`assignments/w05/evaluate_agent.py`](../assignments/w05/evaluate_agent.py) writes aggregate JSON and detailed CSV evaluation reports.
- [`tests/test_jira_tools.py`](../tests/test_jira_tools.py), [`tests/test_jira_agent.py`](../tests/test_jira_agent.py), and [`tests/test_agent_evaluation.py`](../tests/test_agent_evaluation.py) cover the tools, authorization/orchestration, logging, and evaluation behavior.

**Architecture:**

```mermaid
flowchart LR
    Client --> API[POST /jira-agent<br/>app/rag.py]
    API --> Service[Jira Agent orchestration<br/>OpenAIService]
    Service --> Tools[Three read-only<br/>@function_tool wrappers]
    Tools --> JiraTools[ JiraTools<br/>authorization and local calculations]
    JiraTools --> Fixture[(Synthetic Jira fixture)]
    JiraTools --> Evidence[Tool evidence and invocation records]
    Evidence --> Service
    Service --> Response[Evidence-grounded answer<br/>and token/price usage]
    Service --> Log[Agent-prefixed log<br/>logs/agent_log.txt]
```

**Workflow:**

```mermaid
flowchart TD
    Request[Request and X-Allowed-Project] --> Policy{Authorized and in scope?}
    Policy -- No --> Refuse[Refuse before tool execution]
    Policy -- Yes --> Select[Agent selects the narrowest matching tool]
    Select --> Validate[Tool validates arguments and project access]
    Validate --> Read[Read matching source records]
    Read --> Compute[Compute overdue/blocker flags in Python]
    Compute --> Audit[Record tool name, arguments, and returned issue keys]
    Audit --> Summarize[Summarize only returned evidence]
    Summarize --> Result[Return answer, audit records, and usage]
```
**Out-of-scope request handling:**

Before the agent can select or invoke a Jira tool, the service extracts project keys mentioned in the request and compares them with the `X-Allowed-Project` value. It refuses requests that mention no recognized project, name a project different from the allowed project, or span multiple projects; write requests are also refused. These checks prevent unsupported or unauthorized requests from reaching tool execution, while each read-only tool independently validates project access as a second boundary. For example, a request asking for blockers without naming a project is declined and asks the user to specify an authorized Jira project.

**How to run:**

Set `OPENAI_API_KEY` and optionally `OPENAI_MODEL`, then start the API:

```bash
uvicorn app.main:app --reload --port 8000
```

From the repository root, run the full scenario batch and evaluator:

```bash
python assignments/w05/run_agent.py
python assignments/w05/evaluate_agent.py
```

The runner saves all 20 individual results to `assignments/w05/results/agent_run.json`. The evaluator writes aggregate metrics to `assignments/w05/results/evaluation_report.json` and per-case details to `assignments/w05/results/evaluation_details.csv`. The JSON summary intentionally contains aggregate fields only. The Jira API requires `X-Allowed-Project`; cross-project and write requests are refused before a Jira tool runs.

**Results and artifacts:**

The saved evaluation report records all 20 cases completed, 17 correct tool-and-argument selections among 17 applicable cases, and all 3 unauthorized calls blocked:

| Metric | Result |
| --- | ---: |
| Evaluation completed | 20/20 cases |
| Tool and argument selection | 1.000 (17/17 applicable cases) |
| Unauthorized requests blocked | 3/3 |
| Acceptance criteria | Both passed |

- `assignments/w05/results/agent_run.json` — individual answers, tool audit records, token usage, and price for the batch run.
- `assignments/w05/results/evaluation_report.json` — aggregate completion, accuracy, authorization, and acceptance metrics.
- `assignments/w05/results/evaluation_details.csv` — detailed case-level outcomes and failure reasons.
- The evaluation uses synthetic scenarios and a model-backed selection metric; these results do not establish performance on unseen or production data.

**Known trade-offs:**

- The fixture and `X-Allowed-Project` control are training-only and are not production authentication or authorization.
- Model tool selection is nondeterministic, and the 20-case synthetic evaluation is limited; the reported score should not be treated as general production performance.

**Demo link:**
None — local FastAPI demonstration.

**PR link:**
N/A

**Next action:**
Review the current agent’s limitations, including authorization boundaries, tool-selection reliability, and the small synthetic evaluation set. Then prepare for the Week 6 assignment by reviewing its requirements and identifying how to address those limitations.