# INVARIANT Research Lab

INVARIANT is the Buildathon presentation brand for JENNY. It adds a local research workflow to the existing financial verification app. All company-inspired fixture data is fictional.

## Start the demonstration

From the project directory, use a new local SQLite file.

```powershell
python -m pip install -r requirements-reports.txt
python research_demo.py --db invariant-demo.sqlite3 --evaluate
python app.py --db invariant-demo.sqlite3 --port 8081
```

Open [Research Lab](http://127.0.0.1:8081/#research). Use this unauthenticated configuration only for the local synthetic demonstration. The existing production authentication checks still apply to hosted configurations.

## Three-minute run of show

| Time | Action | Expected screen |
|---|---|---|
| 0:00–0:40 | Choose **Synthetic Postman**, select its latest snapshot and ask **Is the reported ARR accurate?** | FIN-001 reads **Contradicted**. Reported ARR is USD 540,000 and reconstructed ARR is USD 486,000. |
| 0:40–1:20 | Expand references and open a subscription row. Return to Research Lab and inspect the execution timeline and FIN-004. | Evidence Explorer opens the selected snapshot and original row. FIN-004 tests whether ended subscriptions remain seller-active. |
| 1:20–2:05 | Choose **Synthetic Notion** and run the suggested concentration question. | FIN-013 shows 39.79% measured concentration against the 25% threshold and identifies the top customer. |
| 2:05–2:35 | Choose **Synthetic Linear** and run the ARR question. | FIN-001 supports the USD 330,000 reported ARR. |
| 2:35–3:00 | Choose **Synthetic Missing evidence** and run the ARR question. | FIN-001 withholds a conclusion because seller-reported ARR is absent. Download the underlying snapshot PDF if time permits. |

## How it works

The browser submits a question and snapshot ID to the existing authenticated API. The server interprets the question into allowlisted topics. A fixed server-owned plan selects read-only tools, reloads the snapshot under the caller's workspace permissions for each call, reruns applicable engine checks, and resolves their references through the snapshot's evidence graph. A deterministic gate compares stored and recomputed status and values before displaying them. Cross-source alternatives are surfaced with source coverage and a request for analyst review. The timeline shows completed server actions and elapsed time.

The same-origin request supports up to 12 tool calls, two follow-up rounds, and a configurable cooperative timeout via `JENNY_RESEARCH_TIMEOUT` (15 seconds default, 60 maximum). In-flight synchronous engine code can finish before the timeout is observed. The browser can stop waiting for a response. The API returns partial results if the budget is exhausted. Investigations and timeline events live in the response. Snapshot evidence and financial reports are persisted through the existing application.

## Optional external provider

In an authenticated local configuration, set `JENNY_RESEARCH_PROVIDER` to `openai` or `anthropic`, with the corresponding server-side `JENNY_OPENAI_KEY` and `JENNY_OPENAI_MODEL` or `JENNY_ANTHROPIC_KEY` and `JENNY_ANTHROPIC_MODEL`. Enable provider consent in the existing investigation controls for the workspace, then explicitly authorize each Research Lab run using the checkbox. The provider receives the question, allowlisted topics, and check status and coverage metadata. Avoid putting confidential figures or details in the question. Source rows, customer IDs and financial calculation inputs stay local. A provider can suggest only recognized research topics and return allowlisted check IDs for human review. The local engine owns all figures, citations and final verification statuses.

## Scope and limitations

The deterministic planner recognizes supported financial topics, and broader questions may return insufficient evidence. Research Lab independently reruns the core engine and selected reconciliation checks. Other historical or custom checks can require review even when the persisted result contains a finding. Source coverage does not settle timing differences, discounts, amendment approvals or other alternative explanations by itself. The downloadable PDF is the existing financial snapshot report. The interface shows the completed tool timeline after the request returns and displays at most twelve reference buttons per check. External providers have not been verified live. The synthetic evaluation does not measure real-world financial research accuracy.

## Verification

```powershell
python -m unittest discover -v
python research_demo.py --db invariant-demo.sqlite3 --evaluate
```

To run browser checks with local Chrome, set `JENNY_PLAYWRIGHT_MODULE` to a path to playwright-core, `JENNY_CHROMIUM` to the Chrome executable, and run `node verify-browser.cjs`. Set `JENNY_SCREENSHOTS` to a local directory to capture screenshots.

### Measured fixture run

| Fictional profile | Expected verification outcome | Observed value | Valid citations shown | Tool calls | Server time |
|---|---|---|---:|---:|---:|
| Postman-inspired | Contradicted | USD 486,000 reconstructed ARR | 17/17 | 6 | 50.40 ms |
| Notion-inspired | Contradicted | 39.79% concentration | 12/12 | 6 | 87.41 ms |
| Linear-inspired | Supported | USD 330,000 reconstructed ARR | 12/12 | 6 | 57.13 ms |
| Missing seller claim | Insufficient evidence | Withheld | 12/12 | 6 | 53.13 ms |

Four of four target classifications matched, and all 53 displayed reference instances resolved to the same snapshot. Counts include citations that appear under more than one check. The harness withheld the requested comparison in the missing-evidence case. These measurements come from one local run. An LLM-only baseline comparison and live planner/reviewer timing remain unmeasured because authorized provider credentials were unavailable.
