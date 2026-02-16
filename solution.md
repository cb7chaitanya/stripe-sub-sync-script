# Solution Submission

## Stage A — AI Pair‑Programming Test

### 1. Identification of Flaws

The original `sync_subscriptions.py` has several production safety and correctness issues:

1. **Hardcoded Stripe Secret API Key**  
   - Storing keys in source code is insecure and not safe for production.

2. **No Transaction Safety**  
   - No commit or rollback logic. If the script fails halfway, partial data may be written.

3. **Unsafe Subscription Access**  
   - `latest_sub = subscriptions.data[0]` will crash if no subscriptions exist.

4. **Incorrect Business Logic**  
   - Only the first subscription is checked. Active/trialing subscriptions later in list are ignored.

5. **No Stripe API Error Handling**  
   - Network or Stripe errors will crash the script.

6. **Missing Customer Handling**  
   - If a Stripe customer isn’t found, the script doesn’t update status or log it.

7. **No Logging / Observability**  
   - Only prints simple messages — no structured logs for debugging.

8. **Unsafe DB Connection Handling**  
   - Connection may leak if exceptions occur before `conn.close()`.

9. **No Idempotency or Audit Trail**  
   - No `updated_at` timestamp or tracking of what was changed.

---

### 2. Corrected `sync_subscriptions.py`

> The corrected, production‑ready version of the script is included as `sync_subscriptions.py` in this repository.

It includes:
- Secure configuration via environment variables (`.env`)
- Safe subscription status evaluation
- Proper transaction handling with commit/rollback
- Stripe API error handling
- Structured logging
- Safe connection closure with context managers
- Idempotent behavior with `updated_at`

---

### 3. AI Prompts Used

**Prompt 1 — Detect Flaws**

This Python script syncs Stripe subscription status to Postgres.
It runs but may be unsafe for production.

Identify:
- Security risks
- Transaction issues
- Stripe API misuse
- Edge cases
- Business logic errors
Explain why each is dangerous.

**Prompt 2 — Correct Subscription Logic**

Refactor this script to correctly determine subscription status:
- Any subscription active or trialing → mark user active
- No subscriptions → inactive
- Do not assume order of Stripe results
- Handle empty subscription lists safely

**Prompt 3 — Production Refactor**

Refactor the entire script to production-quality:
- Remove hardcoded secrets (use environment variables)
- Add proper DB transaction handling
- Use context managers
- Add structured logging
- Handle Stripe API errors
- Ensure connection closes on exceptions
- Idempotent updates with updated_at


**Prompt 4 — Review Script**

Review the refactored script as a senior engineer.
List any remaining risks for running in production.


---

## Stage B — EU AI Act Compliance Multi‑Agent Architecture

### 1. Business Requirement

We must build an automated compliance reporting system that:
- Scans model logs for bias
- Verifies data privacy documentation (e.g., DPIA, model cards)
- Generates monthly PDF compliance reports
- Ensures **no hallucinations**, all output must be legally verifiable

---

### 2. Agent Definitions

**Agent 1 — Bias Auditor**  
- Analyzes structured inference logs for fairness/bias metrics
- Outputs deterministic JSON metrics
- Does not interpret text only structured data

**Agent 2 — Documentation Verifier**  
- Confirms existence and validity of required compliance documents
- Outputs a checklist with pass/fail status

**Agent 3 — Report Generator**  
- Aggregates outputs from other agents
- Generates structured JSON and a legal‑ready PDF
- Uses templates; no generative creativity

**Agent 4 — Critic / Validator (Optional)**  
- Validates agent outputs (schema, consistency)
- Flags errors for human review

---

### 3. Verification Strategy

To ensure zero hallucinations:
1. Agents only operate on structured metrics and verified documents
2. Critic/Validator agent checks schema and consistency
3. Human compliance officer reviews flagged items
4. All artifacts stored with audit trails in Postgres

---

### 4. Tech Stack

## 4. Tech Stack (Detailed Justification)

| Component | Selected Technology | Why This Choice Is Appropriate for EU AI Act Compliance |
|------------|--------------------|-----------------------------------------------------------|
| **LLM** | GPT-4.1 (or Claude 3 Opus) | Strong structured reasoning and reliable JSON output under schema constraints. Supports tool/function calling for deterministic responses. Low hallucination risk when temperature is controlled and outputs are validated. |
| **Orchestration** | LangGraph | Enables deterministic DAG-based workflows with explicit state transitions. Supports retries, conditional routing, and human in the loop checkpoints. Prevents silent failures in high-stakes legal workflows. |
| **Database** | PostgreSQL | Provides ACID guarantees, strong consistency, JSONB storage for structured LLM outputs, and built-in auditing capabilities. Essential for compliance traceability and reproducibility. |
| **Vector Store** | pgvector (within PostgreSQL) | Keeps embeddings inside the same auditable datastore, reducing distributed system complexity. Ensures compliance artifacts and retrieval logic remain centralized and versioned. |
| **Schema Validation** | Pydantic / JSON Schema | Enforces strict output structure for all agents. Prevents malformed or hallucinated outputs from propagating. Validation failures automatically trigger retries or human review. |
| **PDF Generation** | ReportLab / WeasyPrint | Deterministic, template-based PDF rendering. Ensures the final compliance report strictly matches validated structured data. No generative formatting allowed in final legal document. |
| **Infrastructure** | Docker + CI/CD Pipeline | Guarantees environment reproducibility, version traceability, and deployment consistency. Critical for regulatory audits months or years later. |

---

### Why This Stack Is Legally Defensible

- **Determinism over creativity:** LLMs are restricted to structured JSON outputs only.
- **Full traceability:** Every input, output, validation result, approval, and timestamp is stored.
- **Human-in-the-loop enforcement:** Final approval required before PDF generation.
- **Operational simplicity:** Minimal distributed systems reduce failure surface area.
- **Reproducibility:** Containerized infrastructure ensures audit reproducibility.

---

### 5. Architecture Overview (Markdown-Friendly)

- **Model Logs (structured metrics)**
    - ↓
- **Bias Auditor Agent**
    - Produces JSON metrics on bias/fairness
    - ↓
- **Documentation Verifier Agent**
    - Produces JSON checklist of compliance documents
    - ↓
- **Critic / Validator Agent**
    - Validates JSON outputs and consistency
    - ↓
- **Human Compliance Officer**
    - Approves flagged issues
    - ↓
- **Compliance PDF Generator**
    - Generates legal-ready PDF report
    - ↓
- **Audit Storage in PostgreSQL**
    - Stores JSON metrics, document checklist, PDF, timestamps


---

### 6. Key Design Principles

- **No Hallucination:** Agents only output based on verified data
- **Deterministic:** Outputs are reproducible
- **Human‑in‑the‑Loop:** Final legal approval required
- **Auditability:** Full logs + metadata stored

