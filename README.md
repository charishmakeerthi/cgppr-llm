# CGPRR private LLM: Part E prototype

Counsellor Assist (grounded, cited Q&A with a numeric guard) and Hirrx Match (resume–job ranking with specialty gates and a fairness report). Runs offline on a laptop CPU with no model downloads and no external API calls.

## Requirements & Run (Windows PowerShell)

- **Python:** **Python 3.10+** required (uses PEP 604 `X | Y` unions; verified on Python 3.14.4).
- **Dependencies:** `numpy>=1.24`, `openpyxl>=3.1` ([requirements.txt](requirements.txt)).

```powershell
cd c:\Users\dell\Downloads\27-11\27-11\cgprr-private-llm
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python run_demo.py
```

Run tests alone: `python -m unittest discover tests -v`  
Re-plan capacity/TCO: `python planning/capacity_model.py --set in_vram_gb=96 --set in_chats_result=80000`  
Regenerate Excel workbook: `python planning/capacity_model.py --xlsx ..\02_Calculations.xlsx`  
*(All reports are written to `outputs/`. Note: `planning/capacity_model.py` uses `in_my_ctc = 1500000` as a clearly labelled `PLACEHOLDER`.)*

## Layout

| Path | What it is |
|---|---|
| `src/cgprr/text.py` | Query parsing: session year, multi-college/state/intent slots, city-state aliases (e.g. Kolkata → West Bengal), menu vs fee disambiguation, multi-year total detection, Roman Hindi/Bengali lexicon |
| `src/cgprr/retrieval.py` | BM25 + dense (char n-gram LSA), RRF fusion, metadata re-rank; filters for session, retired and unofficial sources |
| `src/cgprr/qa.py` | Grounded template generator, entity-scoped evidence, safe refusals (incl. multi-year total Q32), consultant-style naive baseline |
| `src/cgprr/numbers.py`, `guard.py` | Indian number normalisation (`10,00,000`, `dosh hajar`, `seven lakh fifty thousand`, `twenty five lakh`, `1.5 crore`) and sentence/citation-scoped numeric guard |
| `src/cgprr/evaluate.py` | Recall@5, MRR, citation precision, numeric faithfulness, refusal accuracy (uses each pipeline's own retrieval ranking) |
| `src/cgprr/matcher.py` | Rule eligibility (degree, specialty/area compatibility, years, teaching, publications), weighted scoring, 2-line explanations, fairness report, gap invariance |
| `planning/capacity_model.py` | Named Excel-formula model for B1–B3 & F1–F2; exports `../02_Calculations.xlsx` |
| `data/` | Synthetic data: 29 docs, 40 questions, 30 resumes, 5 jobs (`build_synthetic.py` regenerates) |

## Real vs stubbed

**Implemented (real):** BM25, char-LSA encoder, RRF fusion, active/official/session filters, metadata re-ranker, per-sentence/per-citation numeric guard, Indian word/digit normalisation, evaluation metrics, rule + specialty eligibility, weighted scoring, fairness metrics and capacity/TCO model.

**Stubbed (not real models/parsers):**
- **No LLM:** `CounsellorAssist` uses deterministic templates and regex extraction over retrieved chunks; production would plug Model M (14B) + Model S (8B) behind the same guard.
- **No neural dense embedder:** Uses offline char 3–5-gram LSA (`CharLSAEncoder`) rather than a neural multilingual model (e.g. `multilingual-e5-small`).
- **No OCR or PDF parsing:** Inputs are pre-structured JSON; `resume_audit_attrs.json` is synthetic and isolated from the ranker.

## Verified results & limitations

- **Unit tests:** **34/34 passing** (`test_guard.py`: 15 tests; `test_pipeline.py`: 19 tests covering Q&A, Q32 refusal, evaluation baseline MRR, specialty eligibility and counterfactual career-break fairness).
- **40-question evaluation (`outputs/eval_report.txt`):**
  - **Our pipeline:** `1.00` recall@5, `1.00` MRR, `1.00` citation precision, `1.00` numeric faithfulness, `1.00` refusal accuracy, `0` wrong figures served. Q32 (*"total tuition for all 5 years at HGMC"*) is now safely refused because official notices publish only per-year fees and not multi-year escalation.
  - **Consultant-style baseline (unfiltered, unguarded):** `1.00` recall@5, `0.78` MRR (`0.81` EN / `0.76` Roman hi/bn), `0.45` citation precision, `0.28` numeric faithfulness, `35` wrong figures served.
  - **Baseline + numeric guard only:** `1.00` numeric faithfulness, `0.58` citation precision, `7` wrong figures served (proving entity/session filters remain necessary).
- **Hirrx (`outputs/hirrx_rankings.txt`):** Maternity, illness and caregiving gaps leave scores identical (`R07` ranks #1 on `J1`), college skew drops (`0.89` vs `0.35`), while `audit_group` (`0.29` vs `0.38`, ratio `0.76`) triggers `<0.8` `FLAG` on this 30×5 synthetic sample (too small for significance).
- **Limitations:** Synthetic `recall@5` saturates at `1.00` (only Roman MRR separates `0.92` → `0.97` → `1.00`); derived arithmetic needs a logged calculator tool + policy once live models are connected; full 500-question golden set, neural embedder and DPDP erasure job remain future work.
