"""Capacity, latency and cost model for the CGPRR single-GPU LLM platform.

Single source of truth for every number in the design note.

Each calculation is written ONCE, as an Excel-style formula over named cells.
This script evaluates those formulas in Python (so the note's numbers are
reproducible) and also writes them, unchanged, into an .xlsx workbook with live
formulas (so the panel can change one input in Excel and watch everything
re-plan).

Usage:
    python planning/capacity_model.py                      # print summary
    python planning/capacity_model.py --set in_vram_gb=96   # re-plan live
    python planning/capacity_model.py --xlsx ../02_Calculations.xlsx
"""
from __future__ import annotations

import argparse
import math
import re
import sys
from dataclasses import dataclass

# --------------------------------------------------------------------------
# 1. Inputs. (name, value, unit, source / assumption)
# --------------------------------------------------------------------------
INPUTS: list[tuple[str, float, str, str]] = [
    # --- GPU (Exhibit 1 + vendor datasheet) ---
    ("in_vram_gb", 48, "GB", "Exhibit 1: RTX 6000 Ada, 48 GB"),
    ("in_vram_alt_gb", 96, "GB", "What-if: 96 GB card"),
    ("in_overhead", 0.10, "fraction of VRAM", "B1: 10% runtime overhead (CUDA ctx, activations, fragmentation)"),
    ("in_tflops_fp16", 364, "TFLOPS", "Assumption: RTX 6000 Ada dense FP16 tensor peak (datasheet 1,457 FP8-sparse / 4). Verify."),
    ("in_mfu_prefill", 0.45, "fraction", "LEAST-SURE assumption: achieved prefill utilisation with 4-bit weight-only kernels. Measure in week 1."),
    ("in_bw_gbs", 960, "GB/s", "RTX 6000 Ada GDDR6 bandwidth (datasheet)"),
    ("in_bw_eff", 0.70, "fraction", "Calibrated: reproduces Exhibit 3 single-stream speeds within 10%"),
    ("in_attn_over", 0.05, "fraction", "Assumption: attention FLOPs on top of 2*params per token at ~2k context"),
    ("in_util_max", 0.85, "fraction", "Assumption: max planned GPU utilisation before queues blow up p95"),
    ("in_ttft_typ", 1.0, "s", "Assumption: typical TTFT budget inside the 9 s full-answer target"),
    ("in_full_target", 9.0, "s", "Exhibit 2: p95 full answer"),
    ("in_retrieval_s", 0.15, "s", "Assumption: hybrid retrieval + re-rank on CPU/GPU, order of magnitude"),
    # --- Models (Exhibit 3) ---
    ("m_S_params", 8, "B params", "Exhibit 3"), ("m_S_layers", 32, "", "Exhibit 3"), ("m_S_kvh", 8, "", "Exhibit 3"), ("m_S_hd", 128, "", "Exhibit 3"),
    ("m_S_w4", 5.2, "GB", "Exhibit 3"), ("m_S_tps", 118, "tok/s", "Exhibit 3"), ("m_S_q", 0.61, "", "Exhibit 3"),
    ("m_M_params", 14, "B params", "Exhibit 3"), ("m_M_layers", 40, "", "Exhibit 3"), ("m_M_kvh", 8, "", "Exhibit 3"), ("m_M_hd", 128, "", "Exhibit 3"),
    ("m_M_w4", 8.9, "GB", "Exhibit 3"), ("m_M_tps", 74, "tok/s", "Exhibit 3"), ("m_M_q", 0.72, "", "Exhibit 3"),
    ("m_L_params", 32, "B params", "Exhibit 3"), ("m_L_layers", 64, "", "Exhibit 3"), ("m_L_kvh", 8, "", "Exhibit 3"), ("m_L_hd", 128, "", "Exhibit 3"),
    ("m_L_w4", 19.0, "GB", "Exhibit 3"), ("m_L_tps", 36, "tok/s", "Exhibit 3"), ("m_L_q", 0.81, "", "Exhibit 3"),
    ("m_XL_params", 70, "B params", "Exhibit 3"), ("m_XL_layers", 80, "", "Exhibit 3"), ("m_XL_kvh", 8, "", "Exhibit 3"), ("m_XL_hd", 128, "", "Exhibit 3"),
    ("m_XL_w4", 40.5, "GB", "Exhibit 3"), ("m_XL_tps", 15, "tok/s", "Exhibit 3"), ("m_XL_q", 0.84, "", "Exhibit 3"),
    ("in_seq_tok", 3500, "tokens", "B1: chat sequence length"),
    # --- Traffic (Exhibit 2) ---
    ("in_chats_normal", 1500, "chats/day", "Exhibit 2"),
    ("in_chats_season", 22000, "chats/day", "Exhibit 2"),
    ("in_chats_result", 60000, "chats/day", "Exhibit 2"),
    ("in_evening_share", 0.70, "fraction", "Exhibit 2: 70% between 7 and 11 PM"),
    ("in_evening_hours", 4, "h", "Exhibit 2"),
    ("in_peak_factor", 1.30, "x", "Assumption: worst hour = 1.3 x the 7-11 PM average"),
    ("in_turns", 6, "requests/chat", "Exhibit 2"),
    ("in_prompt_tok", 3200, "tokens", "Exhibit 2 (consultant design)"),
    ("in_output_tok", 280, "tokens", "Exhibit 2"),
    ("in_days_normal", 243, "days/yr", "Oct-May"),
    ("in_days_season", 120, "days/yr", "Jun-Sep minus result days"),
    ("in_days_result", 2, "days/yr", "Assumption: UG + PG result days"),
    # --- Our serving design ---
    ("in_sys_tok", 500, "tokens", "Assumption: system prompt, prefix-cached"),
    ("in_ctx_tok", 1700, "tokens", "Assumption: our prompt (sys 500 + history 300 + 3 chunks x 250 + question 60 + slots 90)"),
    ("in_fresh_tok", 1200, "tokens", "Assumption: prefill not covered by prefix cache (new chunks + question + previous turn)"),
    ("in_cache_normal", 0.15, "fraction", "Assumption: verified-answer cache hit rate, normal day"),
    ("in_cache_season", 0.25, "fraction", "Assumption: cache hit rate in season"),
    ("in_cache_result", 0.40, "fraction", "Assumption: cache hit rate on result day (repetitive questions)"),
    ("in_lookup_share", 0.45, "fraction", "Assumption: share of uncached questions answered by fact-table template (fees, bonds, seats)"),
    ("in_router_fresh", 350, "tokens", "Assumption: router/slot-filler (Model S) fresh prefill"),
    ("in_router_out", 30, "tokens", "Assumption: router JSON output"),
    ("in_deg_out", 150, "tokens", "Assumption: result-day degrade mode answer cap"),
    ("in_aux_gb", 2.5, "GB", "Assumption: embedder + cross-encoder resident on GPU"),
    # --- Hirrx (Exhibit 2) ---
    ("in_backlog", 240000, "resumes", "Exhibit 2"),
    ("in_new_week", 4000, "resumes/week", "Exhibit 2"),
    ("in_jobs", 3500, "jobs", "Exhibit 2"),
    ("in_resume_tok", 1900, "tokens", "Exhibit 2"),
    ("in_jd_tok", 700, "tokens", "Exhibit 2"),
    ("in_extract_out", 300, "tokens", "Assumption: structured JSON profile per resume"),
    ("in_extract_batch", 128, "seqs", "Assumption: offline batch size for extraction decode"),
    ("in_profile_tok", 512, "tokens", "Assumption: normalised profile text that is embedded"),
    ("in_embed_params", 0.6, "B params", "Assumption: multilingual embedding model ~0.6B"),
    ("in_rerank_params", 0.57, "B params", "Assumption: cross-encoder re-ranker ~0.57B"),
    ("in_rerank_tok", 1024, "tokens", "Assumption: profile + JD pair length"),
    ("in_rerank_topk", 200, "pairs/job", "Assumption: cross-encode top-200 eligible per job"),
    ("in_explain_topk", 20, "per job", "Assumption: LLM explanation only for top-20 shown to recruiters"),
    ("in_explain_in", 700, "tokens", "Assumption: structured evidence prompt"),
    ("in_explain_out", 80, "tokens", "Assumption: two-line explanation"),
    ("in_new_pairs", 300, "jobs/resume", "Assumption: eligible jobs per new resume after rule filter"),
    ("in_batch_window_h", 7, "h/night", "Assumption: 11:30 PM - 6:30 AM usable window"),
    ("in_small_mfu", 0.35, "fraction", "Assumption: utilisation for small encoder models"),
    # --- Cost (Exhibit 1) ---
    ("in_kw_load", 1.2, "kW", "Exhibit 1"),
    ("in_kw_idle", 0.35, "kW", "Exhibit 1"),
    ("in_tariff", 9.80, "INR/kWh", "Exhibit 1"),
    ("in_ac_kw", 0.60, "kW avg", "Assumption: 1.5 t inverter AC, annual average draw (not in Exhibit 1)"),
    ("in_ups_loss", 0.06, "fraction", "Assumption: online UPS conversion loss"),
    ("in_load_util", 0.50, "fraction", "GPU busy-hours / hours drawing load power"),
    ("in_ws_cost", 1480000, "INR", "Exhibit 1 (sunk)"),
    ("in_ups_capex", 210000, "INR", "Exhibit 1"),
    ("in_upkeep_month", 6500, "INR/month", "Exhibit 1"),
    ("in_gpu2_cost", 890000, "INR", "Exhibit 1"),
    ("in_gpu2_kw_load", 0.30, "kW", "Assumption: extra load draw of 2nd card"),
    ("in_gpu2_kw_idle", 0.03, "kW", "Assumption"),
    ("in_fail_p", 0.05, "per yr", "Assumption: annual probability a GPU must be replaced out of warranty"),
    ("in_my_ctc", 1500000, "INR/yr", "PLACEHOLDER - replace with own CTC"),
    ("in_junior_month", 55000, "INR/month", "Exhibit 1"),
    ("in_junior_months", 32, "months", "Apr 2027 - Nov 2029"),
    ("in_years", 3, "years", "F1 horizon Dec 2026 - Nov 2029"),
    ("in_price_in", 42, "INR/M tok", "Exhibit 1"),
    ("in_price_out", 170, "INR/M tok", "Exhibit 1"),
    ("in_cloud_app_month", 15000, "INR/month", "Assumption: CPU VM for retrieval/app in cloud plan"),
]

# --------------------------------------------------------------------------
# 2. Formulas. (name, Excel formula over names, unit, label). Sheet = section.
# --------------------------------------------------------------------------
def _kv(m: str, nbytes: int) -> str:
    return f"2*m_{m}_layers*m_{m}_kvh*m_{m}_hd*{nbytes}"


SECTIONS: dict[str, list[tuple[str, str, str, str]]] = {}

b1: list[tuple[str, str, str, str]] = []
for m in ("S", "M", "L", "XL"):
    b1 += [
        (f"kv_{m}_16", _kv(m, 2), "bytes/token", f"Model {m} KV per token, 16-bit = 2 x layers x kv_heads x head_dim x 2 B"),
        (f"kv_{m}_8", _kv(m, 1), "bytes/token", f"Model {m} KV per token, 8-bit"),
    ]
for m in ("L", "XL"):
    b1 += [
        (f"seqgb_{m}_16", f"kv_{m}_16*in_seq_tok/1e9", "GB/seq", f"Model {m}: one 3,500-token sequence, 16-bit KV"),
        (f"seqgb_{m}_8", f"kv_{m}_8*in_seq_tok/1e9", "GB/seq", f"Model {m}: one 3,500-token sequence, 8-bit KV"),
        (f"free_{m}", f"in_vram_gb*(1-in_overhead)-m_{m}_w4", "GB", f"Model {m}: VRAM left for KV = VRAM x 0.9 - 4-bit weights"),
        (f"nseq_{m}_16", f"ROUNDDOWN(MAX(0,free_{m})/seqgb_{m}_16,0)", "sequences", f"Model {m}: concurrent 3,500-tok chats, 16-bit KV"),
        (f"nseq_{m}_8", f"ROUNDDOWN(MAX(0,free_{m})/seqgb_{m}_8,0)", "sequences", f"Model {m}: concurrent 3,500-tok chats, 8-bit KV"),
        (f"free96_{m}", f"in_vram_alt_gb*(1-in_overhead)-m_{m}_w4", "GB", f"Model {m}: KV room on 96 GB card"),
        (f"nseq96_{m}_8", f"ROUNDDOWN(MAX(0,free96_{m})/seqgb_{m}_8,0)", "sequences", f"Model {m}: concurrent chats on 96 GB card, 8-bit KV"),
    ]
SECTIONS["B1_KV_Memory"] = b1

b2: list[tuple[str, str, str, str]] = [
    ("lam_result_u", "in_chats_result*in_evening_share/in_evening_hours*in_turns/3600", "req/s", "Result day 7-11 PM average (uniform)"),
    ("lam_result", "lam_result_u*in_peak_factor", "req/s", "Result day WORST hour (x peak factor)"),
    ("lam_season", "in_chats_season*in_evening_share/in_evening_hours*in_peak_factor*in_turns/3600", "req/s", "Season worst hour"),
    ("lam_normal", "in_chats_normal*in_evening_share/in_evening_hours*in_peak_factor*in_turns/3600", "req/s", "Normal-day worst hour"),
    ("chats_result_hr", "in_chats_result*in_evening_share/in_evening_hours*in_peak_factor", "chats/h", "Result day worst-hour chats"),
    ("pf_tps_need", "lam_result*in_prompt_tok", "tok/s", "Prompt tokens/s to sustain (consultant 3,200-tok prompts)"),
    ("out_tps_need", "lam_result*in_output_tok", "tok/s", "Output tokens/s to sustain"),
    ("pf_tflops_need_L", "pf_tps_need*2*m_L_params*1e9*(1+in_attn_over)/1e12", "TFLOPS", "Compute needed for that prefill on Model L"),
    ("eff_bw", "in_bw_gbs*1e9*in_bw_eff", "B/s", "Effective memory bandwidth"),
    ("eff_tflops", "in_tflops_fp16*in_mfu_prefill", "TFLOPS", "Effective prefill compute"),
    ("step_max", "(in_full_target-in_ttft_typ)/in_output_tok", "s/token", "Max decode step time to finish 280 tokens inside 9 s"),
]
for m in ("S", "M", "L", "XL"):
    b2 += [
        (f"single_{m}", f"eff_bw/(m_{m}_w4*1e9)", "tok/s", f"Model {m}: modelled single-stream decode (check vs Exhibit 3)"),
        (f"pf_{m}", f"eff_tflops*1e12/(2*m_{m}_params*1e9*(1+in_attn_over))", "tok/s", f"Model {m}: prefill throughput of the card"),
    ]
# consultant design on Model L
b2 += [
    ("c_fresh", "in_prompt_tok-in_sys_tok", "tokens", "Consultant design: fresh prefill after system-prompt prefix cache"),
    ("c_kvseq_L", "kv_L_8*(in_prompt_tok+in_output_tok/2)", "bytes", "Consultant/L: KV per active sequence (8-bit, generous)"),
    ("c_cap_L", "ROUNDDOWN((in_vram_gb*(1-in_overhead)-m_L_w4)*1e9/c_kvseq_L,0)", "seqs", "Consultant/L: KV-limited batch"),
    ("c_B_L", "MAX(1,MIN(c_cap_L,ROUNDDOWN((step_max*eff_bw-m_L_w4*1e9)/c_kvseq_L,0)))", "seqs", "Consultant/L: latency-limited batch"),
    ("c_step_L", "(m_L_w4*1e9+c_B_L*c_kvseq_L)/eff_bw", "s", "Consultant/L: decode step time"),
    ("c_full_L", "in_ttft_typ+in_output_tok*c_step_L", "s", "Consultant/L: full answer time at that batch (target 9 s)"),
    ("c_Bthr_L", "c_cap_L", "seqs", "Consultant/L: batch if we ignore the 9 s target"),
    ("c_stepthr_L", "(m_L_w4*1e9+c_Bthr_L*c_kvseq_L)/eff_bw", "s", "Consultant/L: step at max batch"),
    ("c_decthr_L", "c_Bthr_L/c_stepthr_L", "tok/s", "Consultant/L: max aggregate decode tok/s"),
    ("c_gpus_L", "in_output_tok*c_stepthr_L/c_Bthr_L+c_fresh/pf_L", "GPU-s/req", "Consultant/L: GPU-seconds per request (prefill + decode share)"),
    ("c_util_result_L", "lam_result*c_gpus_L", "x one GPU", "Consultant/L: result-day load in GPUs"),
    ("c_util_season_L", "lam_season*c_gpus_L", "x one GPU", "Consultant/L: season load in GPUs"),
    ("c_util_normal_L", "lam_normal*c_gpus_L", "x one GPU", "Consultant/L: normal-day load in GPUs"),
]
# our design, answerer X with router S
for m in ("S", "M", "L"):
    resident = "m_S_w4+in_aux_gb" if m == "S" else f"m_{m}_w4+m_S_w4+in_aux_gb"
    b2 += [
        (f"o_kvseq_{m}", f"kv_{m}_8*(in_ctx_tok+in_output_tok/2)", "bytes", f"Ours/{m}: KV per active sequence (8-bit KV)"),
        (f"o_cap_{m}", f"ROUNDDOWN((in_vram_gb*(1-in_overhead)-({resident}))*1e9/o_kvseq_{m},0)", "seqs", f"Ours/{m}: KV-limited batch (router + encoders also resident)"),
        (f"o_B_{m}", f"MAX(1,MIN(o_cap_{m},ROUNDDOWN((step_max*eff_bw-m_{m}_w4*1e9)/o_kvseq_{m},0)))", "seqs", f"Ours/{m}: latency-limited batch"),
        (f"o_step_{m}", f"(m_{m}_w4*1e9+o_B_{m}*o_kvseq_{m})/eff_bw", "s", f"Ours/{m}: decode step"),
        (f"o_full_{m}", f"in_ttft_typ+in_output_tok*o_step_{m}", "s", f"Ours/{m}: full-answer time (target 9 s)"),
        (f"o_tpf_{m}", f"in_fresh_tok/pf_{m}", "s", f"Ours/{m}: prefill GPU-time per answer"),
        (f"o_tdec_{m}", f"in_output_tok*o_step_{m}/o_B_{m}", "s", f"Ours/{m}: decode GPU-time share per answer"),
        (f"o_gpus_{m}", f"o_tpf_{m}+o_tdec_{m}", "GPU-s", f"Ours/{m}: GPU-seconds per LLM answer"),
    ]
b2 += [
    ("o_trouter", "in_router_fresh/pf_S+in_router_out*o_step_S/o_B_S", "GPU-s", "Router/slot-filler (Model S) GPU-seconds per request"),
]
b2_tail: list[tuple[str, str, str, str]] = [
    ("o_ttft_season2_M", "in_retrieval_s+3*(o_trouter+o_tpf_M)/(1-MIN(0.95,o_util_season_M/2))", "s", "Ours/M on 2 GPUs: rough p95 TTFT in season (M/M/1, pessimistic)"),
    ("o_util_season2_M", "o_util_season_M/2", "per GPU", "Ours/M on 2 GPUs: season load per card"),
    ("deg_gpus", "in_fresh_tok/pf_S+in_deg_out*o_step_S/o_B_S", "GPU-s", "Result-day degrade mode: Model S answers non-lookup questions, answers capped"),
    ("deg_util_result", "lam_result*(1-in_cache_result)*(o_trouter+(1-in_lookup_share)*deg_gpus)", "x one GPU", "Result-day load in degrade mode"),
    ("deg_served_2gpu", "MIN(1,2*in_util_max/deg_util_result)", "fraction", "Share of worst-hour requests served: 2 GPUs + degrade mode"),
    ("deg_served_1gpu", "MIN(1,in_util_max/deg_util_result)", "fraction", "Share served: 1 GPU + degrade mode"),
]
for m in ("S", "M", "L"):
    for sc, lam, h in (("normal", "lam_normal", "in_cache_normal"), ("season", "lam_season", "in_cache_season"), ("result", "lam_result", "in_cache_result")):
        b2.append((f"o_util_{sc}_{m}", f"{lam}*(1-{h})*(o_trouter+(1-in_lookup_share)*o_gpus_{m})", "x one GPU", f"Ours/{m}: {sc} worst-hour load in GPUs"))
    b2 += [
        (f"o_gpus_needed_season_{m}", f"ROUNDUP(o_util_season_{m}/in_util_max,0)", "GPUs", f"Ours/{m}: GPUs for season at <=85% util"),
        (f"o_gpus_needed_result_{m}", f"ROUNDUP(o_util_result_{m}/in_util_max,0)", "GPUs", f"Ours/{m}: GPUs for result day at <=85% util"),
        (f"o_served_result_{m}", f"MIN(1,in_util_max/o_util_result_{m})", "fraction", f"Ours/{m}: share of result-day worst-hour requests served on 1 GPU"),
        (f"o_ttft_season_{m}", f"in_retrieval_s+3*(o_trouter+o_tpf_{m})/(1-MIN(0.95,o_util_season_{m}))", "s", f"Ours/{m}: rough p95 TTFT in season (M/M/1 tail, 3 = -ln 0.05)"),
    ]
SECTIONS["B2_Throughput"] = b2 + b2_tail

b3: list[tuple[str, str, str, str]] = [
    ("h_kvseq", "kv_S_8*(in_resume_tok+in_extract_out)", "bytes", "Extraction: KV per sequence (Model S, 8-bit)"),
    ("h_step", "(m_S_w4*1e9+in_extract_batch*h_kvseq)/eff_bw", "s", "Extraction: decode step at batch 128"),
    ("h_dec_tps", "in_extract_batch/h_step", "tok/s", "Extraction: aggregate decode tok/s"),
    ("h_ext_pf_h", "in_backlog*in_resume_tok/pf_S/3600", "GPU-h", "Backlog: extraction prefill"),
    ("h_ext_dec_h", "in_backlog*in_extract_out/h_dec_tps/3600", "GPU-h", "Backlog: extraction decode"),
    ("h_emb_h", "2*in_embed_params*1e9*(in_backlog*in_profile_tok+in_jobs*in_jd_tok)/(in_tflops_fp16*in_small_mfu*1e12)/3600", "GPU-h", "Backlog: embeddings (resumes + jobs)"),
    ("h_rr_pairs", "in_jobs*in_rerank_topk", "pairs", "Backlog: cross-encoder pairs"),
    ("h_rr_h", "2*in_rerank_params*1e9*h_rr_pairs*in_rerank_tok/(in_tflops_fp16*in_small_mfu*1e12)/3600", "GPU-h", "Backlog: cross-encoder re-rank"),
    ("h_expl_n", "in_jobs*in_explain_topk", "explanations", "Backlog: LLM explanations (top-20 per job)"),
    ("h_expl_h", "(h_expl_n*in_explain_in/pf_S+h_expl_n*in_explain_out/h_dec_tps)/3600", "GPU-h", "Backlog: explanations"),
    ("h_total_h", "h_ext_pf_h+h_ext_dec_h+h_emb_h+h_rr_h+h_expl_h", "GPU-h", "Backlog TOTAL"),
    ("h_nights", "ROUNDUP(h_total_h/in_batch_window_h,0)", "nights", "Nights of 7 h (if done after launch)"),
    ("h_new_day", "in_new_week/7", "resumes/day", "Steady-state new resumes per day"),
    ("h_day_h", "h_new_day/in_backlog*(h_ext_pf_h+h_ext_dec_h+h_emb_h)+2*in_rerank_params*1e9*h_new_day*in_new_pairs*in_rerank_tok/(in_tflops_fp16*in_small_mfu*1e12)/3600+h_new_day*in_jobs*in_explain_topk/in_backlog*(in_explain_in/pf_S+in_explain_out/h_dec_tps)/3600", "GPU-h/day", "Steady state: GPU-hours per night"),
]
SECTIONS["B3_Hirrx"] = b3

f1: list[tuple[str, str, str, str]] = [
    ("req_normal_yr", "in_chats_normal*in_days_normal*in_turns", "req/yr", "Normal-day requests per year"),
    ("req_season_yr", "in_chats_season*in_days_season*in_turns", "req/yr", "Season requests per year"),
    ("req_result_yr", "in_chats_result*in_days_result*in_turns", "req/yr", "Result-day requests per year"),
    ("req_yr", "req_normal_yr+req_season_yr+req_result_yr", "req/yr", "Total chat requests per year"),
    ("chats_yr", "req_yr/in_turns", "chats/yr", "Total chats per year"),
    ("gpuh_chat_yr", "(req_normal_yr*(1-in_cache_normal)+req_season_yr*(1-in_cache_season)+req_result_yr*(1-in_cache_result))*(o_trouter+(1-in_lookup_share)*o_gpus_M)/3600", "GPU-h/yr", "Chat GPU-hours (our design, Model M)"),
    ("gpuh_hirrx_yr", "h_day_h*365+h_total_h/in_years", "GPU-h/yr", "Hirrx GPU-hours (steady + backlog spread over 3 yrs)"),
    ("gpuh_yr", "gpuh_chat_yr+gpuh_hirrx_yr", "GPU-h/yr", "Total busy GPU-hours"),
    ("load_h_yr", "MIN(8760,gpuh_yr/in_load_util)", "h/yr", "Hours at load power"),
    ("kwh_yr", "(load_h_yr*in_kw_load+(8760-load_h_yr)*in_kw_idle)*(1+in_ups_loss)+8760*in_ac_kw", "kWh/yr", "Electricity incl. UPS loss + AC"),
    ("power_yr", "kwh_yr*in_tariff", "INR/yr", "Electricity cost"),
    ("kwh2_yr", "(load_h_yr*in_gpu2_kw_load+(8760-load_h_yr)*in_gpu2_kw_idle)*(1+in_ups_loss)", "kWh/yr", "Extra electricity for 2nd GPU"),
    ("op_people", "in_my_ctc*in_years+in_junior_month*in_junior_months", "INR", "People (3 yrs) - same in every plan"),
    ("op1_capex", "in_ws_cost+in_ups_capex", "INR", "On-prem 1 GPU: capex (workstation is sunk)"),
    ("op1_opex", "in_upkeep_month*12*in_years+power_yr*in_years+in_fail_p*in_gpu2_cost*in_years", "INR", "On-prem 1 GPU: upkeep + power + replacement risk (3 yrs)"),
    ("op1_total", "op1_capex+op1_opex+op_people", "INR", "On-prem 1 GPU: 3-yr TCO"),
    ("op1_nonpeople", "op1_capex+op1_opex", "INR", "On-prem 1 GPU: 3-yr TCO excl. people"),
    ("op2_total", "op1_total+in_gpu2_cost+kwh2_yr*in_tariff*in_years+in_fail_p*in_gpu2_cost*in_years", "INR", "On-prem 2 GPUs: 3-yr TCO"),
    ("op2_nonpeople", "op2_total-op_people", "INR", "On-prem 2 GPUs: 3-yr TCO excl. people"),
    ("cl_chat_per_req", "in_prompt_tok*in_price_in/1e6+in_output_tok*in_price_out/1e6", "INR/req", "Cloud: cost per request at Exhibit 2 token sizes"),
    ("cl_chat_yr", "req_yr*cl_chat_per_req", "INR/yr", "Cloud: chat tokens per year (Exhibit 2 sizes)"),
    ("cl_chat_opt_yr", "(req_normal_yr*(1-in_cache_normal)+req_season_yr*(1-in_cache_season)+req_result_yr*(1-in_cache_result))*((in_router_fresh+in_sys_tok)*in_price_in/1e6+in_router_out*in_price_out/1e6+(1-in_lookup_share)*(in_ctx_tok*in_price_in/1e6+in_output_tok*in_price_out/1e6))", "INR/yr", "Cloud: chat with OUR optimised pipeline (fair comparison)"),
    ("cl_res_cost", "in_resume_tok*in_price_in/1e6+in_extract_out*in_price_out/1e6+in_jobs*in_explain_topk/in_backlog*(in_explain_in*in_price_in/1e6+in_explain_out*in_price_out/1e6)", "INR/resume", "Cloud: per resume (LLM extraction + explanations; embed/re-rank on the CPU VM)"),
    ("cl_hirrx_3yr", "(in_backlog+in_new_week*52*in_years)*cl_res_cost", "INR", "Cloud: Hirrx 3 yrs"),
    ("cl_total", "cl_chat_yr*in_years+cl_hirrx_3yr+in_cloud_app_month*12*in_years+op_people", "INR", "Cloud (Exhibit sizes): 3-yr TCO"),
    ("cl_opt_total", "cl_chat_opt_yr*in_years+cl_hirrx_3yr+in_cloud_app_month*12*in_years+op_people", "INR", "Cloud (optimised pipeline): 3-yr TCO"),
    ("chat_share", "gpuh_chat_yr/gpuh_yr", "fraction", "Chat share of GPU-hours (cost allocation)"),
    ("op1_per_1k_chats", "op1_nonpeople*chat_share/(chats_yr*in_years)*1000", "INR/1k chats", "On-prem 1 GPU: cost per 1,000 chats (excl. people)"),
    ("op1_per_1k_chats_ppl", "op1_total*chat_share/(chats_yr*in_years)*1000", "INR/1k chats", "On-prem 1 GPU: cost per 1,000 chats (incl. people)"),
    ("cl_per_1k_chats", "cl_chat_yr/chats_yr*1000", "INR/1k chats", "Cloud (Exhibit sizes): per 1,000 chats"),
    ("cl_opt_per_1k_chats", "cl_chat_opt_yr/chats_yr*1000", "INR/1k chats", "Cloud (optimised): per 1,000 chats"),
    ("resumes_3yr", "in_backlog+in_new_week*52*in_years", "resumes", "Resumes ranked in 3 yrs"),
    ("op2_per_1k_chats", "op2_nonpeople*chat_share/(chats_yr*in_years)*1000", "INR/1k chats", "On-prem 2 GPUs: cost per 1,000 chats (excl. people)"),
    ("op1_per_resume", "op1_nonpeople*(1-chat_share)/resumes_3yr", "INR/resume", "On-prem: cost per resume ranked (excl. people)"),
    ("breakeven_chats_yr", "(op1_nonpeople/in_years-in_cloud_app_month*12)/(cl_chat_yr/chats_yr)", "chats/yr", "Break-even vs cloud (Exhibit sizes), excl. people"),
    ("breakeven_opt_chats_yr", "(op1_nonpeople/in_years-in_cloud_app_month*12)/(cl_chat_opt_yr/chats_yr)", "chats/yr", "Break-even vs cloud (optimised pipeline), excl. people"),
    ("breakeven2_opt_chats_yr", "(op2_nonpeople/in_years-in_cloud_app_month*12)/(cl_chat_opt_yr/chats_yr)", "chats/yr", "Break-even of the 2-GPU plan vs cloud (optimised), excl. people"),
    ("breakeven_ex_sunk", "((op1_nonpeople-in_ws_cost)/in_years-in_cloud_app_month*12)/(cl_chat_opt_yr/chats_yr)", "chats/yr", "Break-even ignoring the sunk workstation (decision-relevant)"),
    ("cl_result_day", "req_result_yr/in_days_result*(1-in_cache_result)*((in_router_fresh+in_sys_tok)*in_price_in/1e6+in_router_out*in_price_out/1e6+(1-in_lookup_share)*(in_ctx_tok*in_price_in/1e6+in_output_tok*in_price_out/1e6))", "INR/day", "Cloud cost if ALL of one result day went to cloud (anonymised)"),
]
SECTIONS["F1_TCO"] = f1

f2: list[tuple[str, str, str, str]] = [
    ("spare_h_night", "in_batch_window_h+1-h_day_h", "h/night", "Spare GPU-hours per night (8 h window minus Hirrx)"),
    ("spare_h_yr", "spare_h_night*(365-in_days_season-in_days_result)", "h/yr", "Spare night hours outside season (season nights reserved for re-index + headroom)"),
    ("rent_price", "70", "INR/GPU-h", "Proposed price (market for 48 GB Ada-class ~USD 0.7-1.0/h; verify)"),
    ("rent_rev_yr", "spare_h_yr*rent_price*0.4", "INR/yr", "Revenue at 40% occupancy"),
]
SECTIONS["F2_Rent"] = f2


# --------------------------------------------------------------------------
# 3. Tiny evaluator for the Excel subset we use.
# --------------------------------------------------------------------------
_FUNCS = {
    "MIN": min,
    "MAX": max,
    "ROUNDDOWN": lambda x, n=0: math.floor(x * 10 ** n) / 10 ** n,
    "ROUNDUP": lambda x, n=0: math.ceil(x * 10 ** n - 1e-12) / 10 ** n,
}
_NAME_RE = re.compile(r"\b[A-Za-z_][A-Za-z0-9_]*\b")


def evaluate(overrides: dict[str, float] | None = None) -> dict[str, float]:
    env: dict[str, float] = {n: float(v) for n, v, _, _ in INPUTS}
    for k, v in (overrides or {}).items():
        if k not in env:
            raise KeyError(f"unknown input {k}")
        env[k] = float(v)
    for rows in SECTIONS.values():
        for name, formula, _, _ in rows:
            expr = formula.replace("^", "**")
            for tok in set(_NAME_RE.findall(expr)):
                if tok not in env and tok not in _FUNCS and not re.fullmatch(r"\d+e\d+", tok):
                    raise NameError(f"{name}: unknown name {tok}")
            env[name] = float(eval(expr, {"__builtins__": {}}, {**_FUNCS, **env}))  # noqa: S307 - trusted local formulas
    return env


# --------------------------------------------------------------------------
# 4. Excel export (live formulas + Python value for cross-check).
# --------------------------------------------------------------------------
def write_xlsx(path: str, env: dict[str, float]) -> None:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.workbook.defined_name import DefinedName

    wb = Workbook()
    ws0 = wb.active
    ws0.title = "README"
    notes = [
        "CGPRR private LLM platform - calculations appendix",
        "Edit only the yellow cells on the 'Inputs' sheet. Every other sheet is live Excel formulas over named cells.",
        "Column D on each calc sheet is the value computed by planning/capacity_model.py with default inputs, for cross-checking.",
        "Units: GB = 1e9 bytes. INR includes GST (Exhibit 1). 'x one GPU' = utilisation; >0.85 means one card is not enough.",
        "Re-plan from the command line: python planning/capacity_model.py --set in_vram_gb=96 --set in_chats_result=80000",
    ]
    for i, t in enumerate(notes, 1):
        ws0.cell(row=i, column=1, value=t).font = Font(bold=(i == 1), size=12 if i == 1 else 10)
    ws0.column_dimensions["A"].width = 120

    hdr_fill = PatternFill("solid", fgColor="1F2A44")
    in_fill = PatternFill("solid", fgColor="FFF2CC")
    hdr_font = Font(bold=True, color="FFFFFF")

    ws = wb.create_sheet("Inputs")
    for c, h in enumerate(["Name", "Value", "Unit", "Source / assumption"], 1):
        cell = ws.cell(row=1, column=c, value=h)
        cell.fill, cell.font = hdr_fill, hdr_font
    for r, (n, v, u, s) in enumerate(INPUTS, 2):
        ws.cell(row=r, column=1, value=n)
        vc = ws.cell(row=r, column=2, value=v)
        vc.fill = in_fill
        ws.cell(row=r, column=3, value=u)
        ws.cell(row=r, column=4, value=s)
        wb.defined_names[n] = DefinedName(n, attr_text=f"Inputs!$B${r}")
    for col, w in zip("ABCD", (20, 14, 16, 100)):
        ws.column_dimensions[col].width = w

    for sheet, rows in SECTIONS.items():
        sh = wb.create_sheet(sheet)
        for c, h in enumerate(["Name", "Description", "Formula result (live)", "Python check", "Unit", "Formula"], 1):
            cell = sh.cell(row=1, column=c, value=h)
            cell.fill, cell.font = hdr_fill, hdr_font
        for r, (n, f, u, label) in enumerate(rows, 2):
            sh.cell(row=r, column=1, value=n)
            sh.cell(row=r, column=2, value=label)
            sh.cell(row=r, column=3, value="=" + f).number_format = "#,##0.000"
            sh.cell(row=r, column=4, value=env[n]).number_format = "#,##0.000"
            sh.cell(row=r, column=5, value=u)
            sh.cell(row=r, column=6, value=f).alignment = Alignment(wrap_text=False)
            wb.defined_names[n] = DefinedName(n, attr_text=f"'{sheet}'!$C${r}")
        for col, w in zip("ABCDEF", (22, 70, 20, 16, 14, 90)):
            sh.column_dimensions[col].width = w
    wb.save(path)


# --------------------------------------------------------------------------
# 5. Summary printout.
# --------------------------------------------------------------------------
def summary(e: dict[str, float]) -> str:
    def inr(x: float) -> str:
        return f"INR {x / 1e5:,.2f} L"

    lines = [
        "== B1 KV cache (per token) ==",
        f"  L: {e['kv_L_16']:,.0f} B (16-bit), {e['kv_L_8']:,.0f} B (8-bit); XL: {e['kv_XL_16']:,.0f} B, {e['kv_XL_8']:,.0f} B",
        f"  L : free {e['free_L']:.1f} GB -> {e['nseq_L_16']:.0f} seqs @16-bit, {e['nseq_L_8']:.0f} @8-bit  (96 GB: {e['nseq96_L_8']:.0f})",
        f"  XL: free {e['free_XL']:.1f} GB -> {e['nseq_XL_16']:.0f} seqs @16-bit, {e['nseq_XL_8']:.0f} @8-bit  (96 GB: {e['nseq96_XL_8']:.0f})",
        "== B2 result-day worst hour ==",
        f"  {e['chats_result_hr']:,.0f} chats/h, {e['lam_result']:.2f} req/s (uniform {e['lam_result_u']:.2f}); prompt {e['pf_tps_need']:,.0f} tok/s; output {e['out_tps_need']:,.0f} tok/s",
        f"  L prefill needs {e['pf_tflops_need_L']:,.0f} TFLOPS vs card effective {e['eff_tflops']:.0f}",
        f"  modelled single-stream: S {e['single_S']:.0f}, M {e['single_M']:.0f}, L {e['single_L']:.0f}, XL {e['single_XL']:.0f} tok/s",
        f"  prefill tok/s: S {e['pf_S']:,.0f}, M {e['pf_M']:,.0f}, L {e['pf_L']:,.0f}, XL {e['pf_XL']:,.0f}",
        f"  Consultant L: batch {e['c_B_L']:.0f}, full answer {e['c_full_L']:.1f}s, GPU-s/req {e['c_gpus_L']:.2f}; load result {e['c_util_result_L']:.1f}x, season {e['c_util_season_L']:.1f}x, normal {e['c_util_normal_L']:.2f}x",
    ]
    for m in ("S", "M", "L"):
        lines.append(
            f"  Ours/{m}: batch {e[f'o_B_{m}']:.0f}, full {e[f'o_full_{m}']:.1f}s, GPU-s/ans {e[f'o_gpus_{m}']:.3f}; util normal {e[f'o_util_normal_{m}']:.2f} season {e[f'o_util_season_{m}']:.2f} result {e[f'o_util_result_{m}']:.2f}; "
            f"GPUs season {e[f'o_gpus_needed_season_{m}']:.0f} result {e[f'o_gpus_needed_result_{m}']:.0f}; served@result {e[f'o_served_result_{m}']:.0%}; TTFTp95 season {e[f'o_ttft_season_{m}']:.2f}s"
        )
    lines += [
        f"  router GPU-s/req {e['o_trouter']:.3f}; M on 2 GPUs: season {e['o_util_season2_M']:.2f}/card, TTFT p95 {e['o_ttft_season2_M']:.2f}s",
        f"  degrade mode result day: util {e['deg_util_result']:.2f}, served 1 GPU {e['deg_served_1gpu']:.0%}, 2 GPU {e['deg_served_2gpu']:.0%}",
        "== B3 Hirrx ==",
        f"  extraction {e['h_ext_pf_h']:.1f}+{e['h_ext_dec_h']:.1f} h, embed {e['h_emb_h']:.2f} h, rerank {e['h_rr_h']:.2f} h, explain {e['h_expl_h']:.2f} h => {e['h_total_h']:.1f} GPU-h = {e['h_nights']:.0f} nights; steady {e['h_day_h']:.2f} GPU-h/night",
        "== F1 TCO (3 yrs) ==",
        f"  chats/yr {e['chats_yr']:,.0f}; GPU-h/yr chat {e['gpuh_chat_yr']:,.0f}, hirrx {e['gpuh_hirrx_yr']:,.0f}; kWh/yr {e['kwh_yr']:,.0f}; power {inr(e['power_yr'])}/yr",
        f"  on-prem 1 GPU {inr(e['op1_total'])} (excl people {inr(e['op1_nonpeople'])}); 2 GPU {inr(e['op2_total'])} (excl people {inr(e['op2_nonpeople'])})",
        f"  cloud exhibit {inr(e['cl_total'])}; cloud optimised {inr(e['cl_opt_total'])}; people {inr(e['op_people'])}",
        f"  per 1k chats: on-prem2 {e['op2_per_1k_chats']:.0f}; on-prem {e['op1_per_1k_chats']:.0f} (incl people {e['op1_per_1k_chats_ppl']:.0f}); cloud {e['cl_per_1k_chats']:.0f}; cloud-opt {e['cl_opt_per_1k_chats']:.0f}",
        f"  per resume: on-prem {e['op1_per_resume']:.2f}; cloud {e['cl_res_cost']:.2f}",
        f"  break-even chats/yr: exhibit {e['breakeven_chats_yr']:,.0f}; optimised {e['breakeven_opt_chats_yr']:,.0f}; ex-sunk {e['breakeven_ex_sunk']:,.0f}; 2GPU-opt {e['breakeven2_opt_chats_yr']:,.0f}",
        f"  cloud cost of a whole result day (anonymised): {inr(e['cl_result_day'])}",
        f"== F2 == spare {e['spare_h_night']:.1f} h/night, {e['spare_h_yr']:,.0f} h/yr, revenue {inr(e['rent_rev_yr'])}/yr",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--set", action="append", default=[], metavar="NAME=VALUE", help="override an input")
    ap.add_argument("--xlsx", help="write the live-formula workbook here")
    a = ap.parse_args(argv)
    overrides = {k: float(v) for k, v in (s.split("=", 1) for s in a.set)}
    env = evaluate(overrides)
    print(summary(env))
    if a.xlsx:
        write_xlsx(a.xlsx, env)
        print(f"wrote {a.xlsx}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
