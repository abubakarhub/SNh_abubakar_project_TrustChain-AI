# TrustChain AI

**Author: Abubakar Siddiqui**

SNH'26 hackathon, AI track, problem statement SNH-AI-05 (TrustChain AI: Self-Auditing AI Decision Engine).

**Live demo:** https://s-nh-abubakar-project-trust-chain-a.vercel.app/ (hosted on Vercel; it starts from the committed demo state and returns to it on a restart)

TrustChain AI is a decision engine whose product is an audit trail, not just a verdict. It reviews loan applications on **simulated** applicant files. For every case it returns approve, reject or refer-to-a-human, together with the evidence it used, where each piece came from, where sources disagree, what is missing, how confident it is, and a machine-readable decision trace. When the real outcome arrives it updates how much it trusts each source type, recalibrates its confidence, and explains its wrong decisions. Every trust update is itself written into the trace, so the learning step is audited like the decision.

In the committed run it finds the planted unreliable document on its own: the employer letter, which inflates income in about 40% of cases, drops from 0.80 to 0.57 reliability while the honest sources rise to 0.89, and after feedback every held-out income conflict is resolved in favour of a true value (5/5, up from 1/5).

**Core principle:** the LLM only reads documents (extraction) and words explanations. Conflicts, scoring, confidence, decisions, feedback and attribution are plain deterministic Python, so every verdict can be reproduced and re-derived by hand from its trace.

All applicant data is simulated.

## The six required outputs

| Required output | Module | Where it shows in the app |
| --- | --- | --- |
| 1. Decision engine | `trustchain/scoring.py`, `trustchain/pipeline.py` | Verdict tab: approve / reject / refer card |
| 2. Evidence graph | `trustchain/graph.py` | Evidence graph tab |
| 3. Confidence mechanism | `trustchain/confidence.py` | Confidence bar on the Verdict tab, calibration note |
| 4. Audit trail | `trustchain/trace.py`, `trustchain/extractor.py`, `trustchain/conflicts.py` | Audit trail tab and the JSON download |
| 5. Outcome feedback loop | `trustchain/feedback.py`, `trustchain/evaluate.py` | "Record outcome" button, Feedback tab |
| 6. Error attribution | `trustchain/attribution.py` | Error attribution tab |

The audit trail (output 4) holds: evidence (claims with exact quotes), source provenance (source id, type, date, extractor), conflicts and how each was resolved, confidence (raw and calibrated), missing information, the policy constraints that were checked, and the full decision trace as JSON.

The problem statement's chain maps onto the trace fields like this:

| Step in the statement | Field in the decision trace |
| --- | --- |
| Evidence used | `claims` (with `quote` and `quote_verified`), `sources` |
| Reasoning path | `factors` (each with `based_on` claim ids), `score`, `p_approve`, `explanation` |
| Uncertainty | `raw_confidence`, `calibrated_confidence`, `calibration`, `missing` |
| Conflicting evidence | `conflicts` |
| Policy constraints | `policy` (every cut-off, each check with its actual value, and the rule applied) |
| Decision | `decision` |
| Post-decision outcome | `outcome` (with `reliability_updates`: what this outcome taught the system), `attribution` |

## Architecture

```mermaid
flowchart LR
    subgraph decide ["Decision path (runs for every case)"]
        A["Case file: up to 4 documents"] --> B["Extractor: regex or LLM, every quote checked against the source"]
        B --> C["Conflicts and missing information"]
        C --> D["Scoring policy: 4 weighted factors"]
        D --> E["Confidence: raw, then Platt calibration"]
        E --> F["Decision trace (JSON) and explanation"]
        F --> G["Evidence graph"]
    end
    subgraph learn ["Feedback loop (runs when the real outcome arrives)"]
        H["Outcome recorded: repaid or defaulted"] --> I["Agreement check: Beta reliability update per source type"]
        H --> J["Confidence recalibrated"]
        H --> K["Error attribution, if the decision was wrong"]
    end
    F --> H
    I -->|"whom to trust in a conflict"| C
    I -->|"evidence quality"| E
    J --> E
    S[("SQLite: cases, traces, outcomes, reliability history")] --- F
    S --- I
```

## Tech stack

| Layer | Technology |
| --- | --- |
| Decision engine | Python 3.11, Pydantic v2, scikit-learn (calibration only), networkx (evidence graph) |
| Storage | SQLite, through the Python standard library |
| API | FastAPI, served by uvicorn |
| Web interface | React 19 with TypeScript, built by Vite; Motion for animation; plain CSS with a light and a dark theme |
| LLM (optional) | Any OpenAI-compatible chat API, through the `openai` client |
| Packaging | One Docker image; one process serves both the API and the web interface |

The web interface holds no logic. It calls the API in `trustchain/api.py`, which calls the same pipeline, store and experiment functions as the command line.

## How to run

Set up once. You need Python 3.11 and Node.js (built and tested with Node 24).

```
python -m venv .venv
.venv\Scripts\activate            # Windows.  macOS / Linux: source .venv/bin/activate
pip install -r requirements-dev.txt

cd web
npm install
npm run build                     # builds the web interface into web/dist
cd ..
```

Then three commands:

```
python -m trustchain.simulator --n 40 --seed 7     # generate the simulated cases
python -m trustchain.evaluate                      # run the before/after experiment, write results/metrics.json
uvicorn trustchain.api:app                         # open http://127.0.0.1:8000
```

No API key is needed. To use an LLM for extraction and explanations, copy `.env.example` to `.env`, set `EXTRACTOR=llm` and fill in `LLM_BASE_URL`, `LLM_API_KEY` and `LLM_MODEL` (any OpenAI-compatible API). LLM answers are cached in `data/cache/`, so a demo never waits on the API twice. If the LLM fails or returns invalid JSON twice, the regex extractor takes over and the trace says so.

Run the tests with `python -m pytest`, with the virtual environment active (a global Python without scikit-learn fails the calibration tests).

To work on the web interface with live reload, run the API in one terminal (`uvicorn trustchain.api:app --reload`) and `npm run dev` inside `web/` in another, then open the address Vite prints. Vite forwards `/api` to the API.

## Deploy

The whole app is one container: the `Dockerfile` builds the web interface, installs the Python packages, runs the experiment once so the demo opens with every case decided, and starts one server.

```
docker build -t trustchain-ai .
docker run -p 8000:8000 trustchain-ai              # open http://localhost:8000
```

Any host that builds from a Dockerfile can run it. The server listens on the port given in the `PORT` environment variable, or 8000 if there is none. `/api/health` answers `{"status": "ok"}` for health checks.

**On Vercel** (no Docker): import the repository and choose the FastAPI app at the root (`app.py`). Vercel's disk is read-only apart from `/tmp`, so on Vercel the app writes its database, traces and cache to `/tmp/trustchain` (or to `TRUSTCHAIN_STATE_DIR` on any host) and, on a cold start, copies in the ready-made state in `data/demo/`: the regex experiment of `results/metrics.json` plus the cached LLM answers. The built interface in `web/dist/` is committed for the same reason; rebuild it (`cd web && npm run build`) after changing `web/src/`. Each Vercel instance keeps its own copy of the state, and a cold start returns it to the demo state.

Things to know before sharing a public link:

- **State lives inside the container.** The SQLite file is not on a persistent disk, so a restart or redeploy returns the app to the state built into the image.
- **There is no login.** Anyone with the link can run cases, record outcomes, run the experiment and reset the learned state.
- **An LLM key is optional.** Without one the app uses the regex extractor. If you set `LLM_API_KEY`, `LLM_BASE_URL` and `LLM_MODEL` on the host, visitors who choose the LLM extractor spend that key; answers are cached per document, which bounds the number of calls.

## How a case is decided

1. **Extraction.** Each document becomes claims: `field`, `value`, `source_id` and the exact `quote`. A quote that is not a substring of its source marks the claim unverified: it stays in the trace but is never used.
2. **Conflicts.** For each field with two or more claims, `gap_pct = |a - b| / max(a, b) * 100` between the lowest and highest value. Above 15 it is a conflict. The claim from the source type with the highest current reliability is trusted. A document more than 120 days older than the newest one is stale and counts at half its reliability. If reliabilities tie, the newest document wins.
3. **Missing information.** Required fields that no verified claim covers: `monthly_income`, `monthly_debt_payments`, `credit_score`, `employment_months`, `loan_amount`, `existing_defaults`.
4. **Scoring.** `score = sum(weight x signal)` and `p_approve = 1 / (1 + exp(-score))`. Every signal is clipped to [-1, 1] and every factor lists the claim ids it used. Without a conflict, a field's value is the reliability-weighted mean of its claims.

   | Factor | Signal | Weight |
   | --- | --- | --- |
   | `debt_to_income` | `(0.40 - debt / income) / 0.40` | 3.0 |
   | `credit_score` | `(score - 680) / 200` | 2.5 |
   | `employment_stability` | `(min(months, 120) - 36) / 84` | 1.0 |
   | `verification_strength` | share of the six fields confirmed by 2+ agreeing sources | 0.8 |

5. **Confidence.** `raw = |p_approve - 0.5| x 2 x evidence quality`, where `evidence quality = coverage x mean source reliability x (1 - 0.15 x conflicts)`, clipped to [0, 1]. Once 10 outcomes exist, Platt scaling maps raw confidence to the measured chance of being right.
6. **Decision.** Approve if `p_approve >= 0.65` and confidence `>= 0.60`. Reject if `p_approve <= 0.35` and confidence `>= 0.60`. Otherwise refer to a human. The trace records each of these constraints, the value it was tested against, whether it held, and which rule produced the verdict.
7. **Explanation.** Three or four sentences that cite claim ids, written from the trace only: by the LLM if configured (rejected if it cites a claim that is not in the trace), otherwise by a template.

All of these numbers live in `trustchain/config.py`.

## How it learns

- **Reliability (the agreement rule).** Each source type starts at Beta(8, 2), a reliability of 0.80, and reliability is the Beta mean, `alpha / (alpha + beta)`. When a case's outcome is recorded, every field that three or more documents state is checked claim by claim. If the *other* documents agree with each other (within the 15% conflict gap), a claim that agrees with them adds 1 to its source type's alpha, and a claim more than 15% away from them adds 1 to its beta. With only two documents on a field, or when the others disagree among themselves, there is no consensus and nothing is judged. A stale document is not judged (it is expected to show older numbers) but still counts as a witness for the others. The rule runs for referred cases too, and needs no ground truth: it judges who told the truth, not who happened to back a lucky verdict.
- **Every update is recorded.** Each update (claim, source type, rule, up or down, and why) is saved in the trace as `outcome.reliability_updates` and shown in the Audit trail tab under "What this outcome taught the system". Held-out cases have none, because their outcomes never feed the learning.
- **Why not reward claims by outcome?** An earlier version updated reliability by asking whether each claim pushed the score towards the verdict that turned out right. It is still in the code (`config.OUTCOME_UPDATES`, off in policy v1) and can be compared with `python -m trustchain.evaluate --outcome-rule`. Most simulated loans are repaid and an inflated income pushes towards approve, so that rule *rewards* the inflating source. In a 200-case run it left the employer letter as the most trusted source (0.77) and trusted the true income in only 4 of 33 held-out income conflicts. The agreement rule on the same 200 cases: employer letter 0.66 against 0.97 for the honest sources, and 33 of 33.
- **Calibration (where the outcome itself teaches).** A logistic regression of raw confidence against "was the side the score leaned to right?", refitted after every outcome on all cases with a known outcome. Those cases are re-scored with the current reliabilities first, so the calibrator learns on the scale new cases will be scored on.
- **Error attribution.** For a wrong decision, claims are ranked by how far they pushed the score the wrong way. The main cause is the first rule that applies: `unreliable_source` (the top misleading claim's source type is below 0.60), `conflict_resolved_wrongly` (a conflict on that field trusted a claim the other sources agreed against), `missing_information` (an input of one of the two heaviest factors was missing), `policy_threshold` (`p_approve` within 0.10 of a cut-off), else `policy_weights`.

## Results

The block below is written by `python -m trustchain.evaluate` from `results/metrics.json`. Nothing in it is typed by hand.

<!-- RESULTS:START -->
Simulated data. Seed 7, extractor `regex`, policy v1, 40 cases: 25 used for feedback, 15 held out. Reliability rules: agreement. Generated 2026-12-07T23:44:52+05:30 by `python -m trustchain.evaluate`.

| Metric | Before feedback | After feedback |
| --- | --- | --- |
| Held-out cases | 15 | 15 |
| Decided automatically (approve or reject) | 3 | 8 |
| Accuracy on decided cases | 1.000 (3/3) | 0.750 (6/8) |
| Refer rate | 0.800 | 0.467 |
| Brier score of confidence (lower is better) | 0.401 | 0.222 |
| Mean confidence | 0.331 | 0.655 |
| Share of cases where the score leaned the right way | 0.733 | 0.800 |
| Income conflicts where the trusted claim was the true one | 1/5 | 5/5 |
| Reliability: application_form | 0.800 | 0.889 |
| Reliability: credit_report | 0.800 | 0.800 |
| Reliability: bank_statement | 0.800 | 0.889 |
| Reliability: employer_letter | 0.800 | 0.571 |

Planted in the 40 cases: employer letter inflates income in 19, one document is missing in 11, the bank statement is stale in 2. 12 of the loans defaulted.

The planted unreliable source type, `employer_letter`, went from 0.800 to 0.571. Lowest reliability after feedback: `employer_letter` (0.571).

Feedback phase: 12 of 25 cases were decided automatically (13 referred), and 1 of those decisions was wrong.

Error attribution over the 3 wrong decisions (feedback phase plus held-out after feedback): policy_threshold 1, policy_weights 2. Share given a cause more specific than the `policy_weights` fallback: 33%.
<!-- RESULTS:END -->

The experiment splits the cases once by seed, runs the held-out cases before any feedback, feeds the outcomes of the feedback cases in one at a time, then runs the same held-out cases again. The held-out cases never give feedback.

### What these results do and do not show

This section describes the committed run (regex extractor, seed 7). It is deliberately frank.

- **The planted unreliable source is singled out.** The employer letter falls from 0.80 to 0.57 while the application form and bank statement rise to 0.89, without the system ever seeing which documents were inflated. The agreement rule catches the letter whenever it contradicts two documents that agree with each other.
- **That learned trust fixes the conflicts.** Before feedback every source is at 0.80, ties go to the newest document, and the newest document is usually the employer letter, so only 1 of the 5 held-out income conflicts trusted a true value. After feedback all 5 did. On 200 fresh cases (below) it was 4/33 before and 33/33 after.
- **Calibration works.** After feedback the confidence score is closer to how often the engine is actually right (lower Brier score), and fewer cases are sent to a human.
- **Accuracy on decided cases is lower after feedback.** Before feedback the engine only decides the 3 easiest held-out cases. After calibration it decides 8, and gets 2 of the harder ones wrong. The share of cases where the score leans the right way does improve (0.73 to 0.80).
- **The decisions themselves change little.** Fixing income conflicts changes debt-to-income, but on most cases not by enough to cross a cut-off. Better evidence shows up mainly in the conflicts and the confidence, less in accuracy.
- **Error attribution mostly falls back to the policy causes.** Several wrong decisions are plain chance: a low-risk applicant who defaulted anyway, or a high-risk one who repaid. No rule can attribute those to a source. In all three wrong decisions of this run the most misleading claim was a credit score or an employment length that the documents did not dispute, not an inflated income, so `unreliable_source` does not appear.

Robustness check and rule comparison. Both save nothing and leave the results above untouched:

```
python -m trustchain.evaluate --sensitivity 200     # the same experiment on 200 fresh simulated cases
python -m trustchain.evaluate --outcome-rule        # add the older outcome rule, for comparison
```

### The same experiment with the LLM extractor

The table above uses the regex extractor. The experiment was also run once with the LLM extractor against a live API (`openai/gpt-oss-120b` served by Groq, run on 2026-12-08; same 40 cases, seed 7 and split). The full output is in `results/metrics_llm.json`. These numbers were copied from that file by hand, so unlike the table above they are not refreshed automatically.

| Metric | Before feedback | After feedback |
| --- | --- | --- |
| Decided automatically (approve or reject) | 2 of 15 | 8 of 15 |
| Accuracy on decided cases | 1.000 (2/2) | 0.750 (6/8) |
| Refer rate | 0.867 | 0.467 |
| Brier score of confidence (lower is better) | 0.407 | 0.234 |
| Share of cases where the score leaned the right way | 0.733 | 0.800 |
| Income conflicts where the trusted claim was the true one | 1/5 | 5/5 |
| Reliability: employer_letter | 0.800 | 0.571 |
| Reliability: application_form, bank_statement | 0.800 | 0.889 |

What the LLM run shows:

- **The LLM read the documents as accurately as the regex extractor.** Of 411 claims, 409 had exactly the value the regex extractor reads. The learned reliabilities and every "after feedback" decision match the regex run; confidence values differ slightly, because the calibration was fitted on slightly different evidence.
- **The quote check caught the LLM's mistakes.** The other 2 claims (both `loan_amount`) had the right number but a paraphrased quote, so they were marked unverified and not used.
- **The fallbacks worked.** 143 of the 149 documents were read by the LLM. For the other 6 the API call failed and the regex extractor took over, as designed; the trace says so for each one. 37 of the 40 final explanations were written by the LLM, and 3 fell back to the template.
- **The one changed decision follows from that.** Before feedback, 2 held-out cases were decided instead of 3. In case_0035 the unverified loan amount counted as missing information, which lowered confidence from 0.63 to 0.52, below the 0.60 needed, so the case was referred to a human instead of rejected. Refusing to use an unverified claim, and becoming less sure because of it, is the intended behaviour.
- **This is not a test of real-world reading.** The documents come from the simulator's templates, which the regex extractor was written for. The LLM's advantage on messy real documents is not measured here.

## Limitations

- **Simulated data.** Cases, documents and outcomes come from `trustchain/simulator.py`. The outcome is sampled from a simple logistic function of debt-to-income, credit score and employment months. Nothing here says anything about real lending.
- **Small experiment.** 40 cases, 15 held out. Differences of one or two cases move every percentage a lot.
- **The agreement rule assumes an honest majority.** It works when one document lies and the others agree. If two sources inflated income the same way, the honest one would be the outlier and would lose trust.
- **Not every source can be judged.** The rule needs three documents stating the same field. The credit report never shares a field with two other documents here (credit score appears only in it), so its reliability stays at the prior. Debt is stated by just two documents, so a wrong debt figure is not caught either.
- **Trust is per source type, not per document.** One honest employer letter pays for the sins of the inflated ones, and vice versa.
- **The setup favours the unreliable source before feedback, on purpose.** In the simulator the employer letter is usually the newest document, and ties in reliability go to the newest document, so the untrained system often trusts an inflated letter.
- **The regex extractor is written for the simulator's document templates.** It reads back every value in every generated document (there is a test for this), but it would not survive real documents. That is the LLM extractor's job.
- **The LLM path was run once, not repeatedly.** The main results table uses the regex extractor. The LLM run above is a single run with one model; the automated tests cover the LLM path with a stubbed API (valid answer, retry, fallback, cache, invented quotes).
- **The quote check proves the quote exists, not that the value matches it.** An LLM could copy a real sentence and still report a wrong number.
- **Two extracted fields are audited but not scored.** `loan_amount` and `existing_defaults` count for coverage and verification, and are not factors in policy v1.
- **Calibration is fitted on 25 points.** One change was made after the first run of the experiment: the calibration fit first used scikit-learn's default penalty, which flattened the fitted curve so that almost every case got the same confidence. It now uses an effectively unpenalised fit, which is what Platt scaling is. Policy weights and thresholds were not changed after seeing results.
- **Two later changes, made after seeing results, and why.** (1) Source reliability now comes from the agreement rule instead of the outcome rule, because the outcome rule demonstrably rewarded the inflating source (see "How it learns"; both can still be run). (2) The metric "income conflicts where the trusted claim was the true one" used to count a conflict as right only if the trusted claim was the single closest to the true income. Honest documents carry about 1% noise, so choosing between two honest documents could count as wrong. It now counts the trusted claim as true when it is within the 15% conflict gap of the true income. Under the old metric the committed run had reported 1/5 before and 3/5 after.

## Disclosures

- **Data:** fully simulated by this repository. No real applicant data, no external dataset.
- **LLM provider and model:** none for the main results table (regex extractor). The LLM run in "The same experiment with the LLM extractor" used `openai/gpt-oss-120b` served by Groq, through its OpenAI-compatible API. The code can call any OpenAI-compatible chat API through the `openai` Python client; the provider and model are whatever `LLM_BASE_URL` and `LLM_MODEL` in `.env` say. No API key is included in this repository; copy `.env.example` to `.env` and add your own.
- **Python libraries:** pydantic, python-dotenv, openai, networkx, scikit-learn, fastapi, uvicorn; pytest and httpx for the tests (exact versions in `requirements.txt` and `requirements-dev.txt`). SQLite through the Python standard library.
- **Web libraries:** React, Motion, Vite, TypeScript (exact versions in `web/package-lock.json`).
- **Fonts:** IBM Plex Sans and IBM Plex Mono, bundled with the app from the Fontsource packages. Nothing is loaded from another site at run time.
- **AI coding tool:** the code was written with an AI coding assistant (Claude, in Cursor).
- **No pretrained model** is bundled or trained. The only fitted model is a one-variable logistic regression for calibration.

## Module guide

| File | What it does |
| --- | --- |
| `trustchain/api.py` | The HTTP API (FastAPI) and the server for the built web interface. Eight endpoints: overview, one case, trace download, run a case, record an outcome, run the experiment, reset, health. It adds no logic of its own. |
| `web/src/App.tsx` | The page: loads the overview and the selected case from the API, runs the actions, shows one of five views. The selected case and view are kept in the address, like `#/case_0007/audit`. |
| `web/src/api.ts` | The API calls and the TypeScript types that mirror the Pydantic models. |
| `web/src/components/` | The left rail (case list, source reliability, Run experiment, Reset), the case header (extractor, Run case, Record outcome), the tabs, and small shared pieces such as the table and the meter. |
| `web/src/tabs/` | The five views: Verdict, Audit trail, Evidence graph (drawn as SVG), Feedback (reliability chart and the before/after table), Error attribution. |
| `web/src/styles.css` | The look and most of the animation. The colour tokens at the top are the only place the light and dark themes differ; the rest covers type, layout, entrance and meter animations, and a reduced-motion variant. |
| `web/src/theme.ts` | Light and dark theme: follows the device setting unless the visitor picks one, and remembers the choice in the browser. `web/index.html` applies it before the first paint. |
| `Dockerfile` | Builds the web interface, installs the Python packages, runs the experiment once and starts the server. |
| `trustchain/config.py` | Paths and every tunable number (weights, thresholds, priors) in one place. |
| `trustchain/schemas.py` | Pydantic models: `Source`, `Claim`, `Conflict`, `FactorContribution`, `DecisionTrace` and friends. `CaseFile` is the pipeline's input and has no ground truth field. |
| `trustchain/simulator.py` | Generates cases: a hidden true profile, a sampled outcome, four documents in varied wordings, and planted problems (inflated employer letter, missing document, stale bank statement). |
| `trustchain/llm.py` | One function, `complete_json`: asks an OpenAI-compatible API for JSON, validates it with Pydantic, retries once, then raises so the caller can fall back. |
| `trustchain/extractor.py` | Document to claims, by regex or by LLM (cached), and the quote check. |
| `trustchain/conflicts.py` | Finds conflicts, picks the trusted claim, lists missing fields, and resolves one value per field. |
| `trustchain/scoring.py` | The four factors, the score, `p_approve` and the approve / reject / refer rule. |
| `trustchain/confidence.py` | Raw confidence and Platt calibration. |
| `trustchain/trace.py` | Builds the `DecisionTrace`, gives it a content-hash id, saves it as JSON, writes the explanation. |
| `trustchain/graph.py` | Evidence graph with networkx, handed to the web interface as a list of nodes and edges. |
| `trustchain/feedback.py` | Beta reliability updates when an outcome is recorded: the agreement rule (on) and the outcome rule (off in policy v1). Every update is returned as a `ReliabilityUpdate` and saved in the trace. `claim_pushes` is shared with attribution. |
| `trustchain/attribution.py` | Ranks misleading claims and names the cause of a wrong decision. |
| `trustchain/store.py` | SQLite: cases, traces, outcomes, reliability and its history, the calibrator. |
| `trustchain/pipeline.py` | `run_case(case) -> DecisionTrace`, `record_outcome`, `recalibrate`. |
| `trustchain/evaluate.py` | The before/after experiment, `results/metrics.json`, the table above, the robustness check. |
| `tests/` | pytest for the extractor, conflicts, scoring and confidence, feedback, attribution, the pipeline, the experiment and the API. |

## Verify each part

```
python -m trustchain.simulator --n 40 --seed 7 --show 1    # C1: prints one generated case
python -m pytest tests/test_extractor.py tests/test_conflicts.py    # C2
python -m trustchain.pipeline case_0001                    # C3: prints one full decision trace
python -m trustchain.evaluate                              # C4: prints the metrics table
uvicorn trustchain.api:app                                 # C5: the app, at http://127.0.0.1:8000
python -m pytest                                           # C6: everything
```
