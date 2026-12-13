# AI Revenue Recovery

[![CI](https://github.com/Abhayraj0Anegundi/payment-recovery-ai/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Abhayraj0Anegundi/payment-recovery-ai/actions/workflows/ci.yml)

An applied-AI payment recovery workflow that combines deterministic decision-making, LLM-assisted explanations and customer messaging, Razorpay test-mode payment links, and an auditable transaction history.

<p align="center">
  <a href="https://payment-recovery-ai.onrender.com"><strong>Open the live demo →</strong></a>
</p>

> **Public demo:** no login or tenant isolation. Visitors share one SQLite database, and
> demo write endpoints are publicly reachable with abuse throttling. Use synthetic inputs
> only; never submit real customer, personal, or payment information. The free Render
> filesystem is ephemeral, so demo records may reset after restarts or redeploys.

<p align="center">
  <img src="docs/screenshots/01-landing-hero.png" width="820" alt="AI Revenue Recovery landing page and product overview">
</p>

## What it does

The system processes a failed-payment event through a controlled recovery workflow:

1. Classifies the failure using a fixed set of recognised causes.
2. Selects a recovery action from a deterministic decision table.
3. Uses Gemini only for ambiguous-cause classification and customer-facing Hinglish message generation.
4. Creates a Razorpay test-mode payment link when configured; otherwise, the documented fallback creates a clearly identified mock link.
5. Records decisions, messages, payment-link events and outcomes in SQLite.
6. Stops automated recovery after three attempts and escalates uncertain or exhausted cases for human review.

**The LLM does not choose the recovery strategy.** The strategy table is deterministic, and low-confidence classifications are escalated instead of being used to send a customer nudge.

## Architecture

```mermaid
flowchart LR
    Event[Failed payment] --> Classifier[Failure classifier]
    Classifier --> Decision[Fixed decision table]
    Decision --> Gemini[Gemini: explanation and message]
    Gemini --> Link[Razorpay test link or disclosed mock]
    Link --> Outcome[Payment event or simulated response]
    Outcome --> Audit[(SQLite audit trail)]
    Decision --> Audit
```

## Product preview

<p align="center">
  <img src="docs/screenshots/05-dashboard-overview.png" width="820" alt="Payment recovery dashboard with live demo controls and recovery metrics">
</p>

## Technology

- **Backend:** Python, Flask, SQLite
- **Frontend:** React, Vite
- **AI:** Gemini API for ambiguous classification and message generation
- **Payments:** Razorpay test-mode Payment Links and signed webhook verification
- **Deployment:** Render

## Run locally

Requirements: Python 3 and Node.js.

```bash
git clone https://github.com/Abhayraj0Anegundi/payment-recovery-ai.git
cd payment-recovery-ai/backend
py -3 -m pip install -r requirements.txt
```

Create `backend/.env` for the integrations you want to enable:

```dotenv
GEMINI_API_KEY=your_gemini_api_key
GEMINI_MODEL=gemini-3.5-flash-lite
RAZORPAY_KEY_ID=your_razorpay_test_key_id
RAZORPAY_KEY_SECRET=your_razorpay_test_key_secret
RAZORPAY_WEBHOOK_SECRET=your_razorpay_webhook_secret
```

Run the classifier tests:

```bash
py -3 -m unittest test_classifier test_api_security -v
```

Start the API:

```bash
py -3 api.py --db recovery.db --port 5001  # creates a local demo database on first request
```

In a second terminal:

```bash
cd frontend
npm install
npm run dev
```

Open the local URL printed by Vite (normally `http://localhost:5173`). The dashboard API runs on port `5001`.

## What is real and what is simulated

This repository is a demonstration project, not a live payment-recovery service.

- SQLite database files are **not committed**. The API creates a local database from `schema.sql` on first use and inserts eight clearly synthetic demo transactions with placeholder contact values. Use `seed.py` when you want to generate a larger local batch.
- Historical batch results described in the technical deep dive came from local datasets and are not bundled with the repository. Simulated customer responses are not measured customer behaviour or real recovered revenue.
- Razorpay test-mode activity is not a production payment or evidence of commercial recovery.
- The dashboard's simplified `/api/webhook/payment-failed` request is a public demo trigger. Razorpay-shaped `payment.failed` events must include a valid `X-Razorpay-Signature`; the `/api/webhook/razorpay` receiver separately verifies signed `payment_link.paid` events.
- The live demo is publicly accessible and its data can change as visitors use its write-enabled demo flows. Do not enter personal or payment information.

These distinctions are intentional and are documented in the detailed project record.

## Verification

The backend CI runs **44 Python unit tests** covering the deterministic classifier, fixed strategy table, three-attempt cap, confidence-based escalation, API privacy controls, webhook validation, database initialization and health checks. CI also builds the frontend with `npm ci`.

## Further documentation

- [Technical deep dive](docs/technical-deep-dive.md) — detailed architecture, implementation, results, limitations and verification notes.
- [ESP32 needs-human indicator](esp32/README.md) — optional read-only hardware add-on.

---

This project is for demonstration and educational use. It is not a payment processor, production collections system, or compliance-certified financial service.
