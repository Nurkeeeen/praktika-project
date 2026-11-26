"""ЗС 12: прогон eval-набора — без AI (правила) и с открытой моделью через llama-server.

Нужен запущенный llama-server (llama.cpp) с моделью, например:
    llama-server -m qwen2.5-0.5b-instruct-q4_k_m.gguf --port 8090 -c 4096
Запуск: python analytics/ai_extract/run_eval.py [--url http://127.0.0.1:8090] [--model-name "Qwen2.5-0.5B-Instruct Q4_K_M"]
Результат: docs/ai-feature/eval-results.json и eval-predictions.csv
"""

from __future__ import annotations

import argparse
import csv
import json
import platform
import statistics
import sys
import urllib.request
from datetime import date
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
from extract import FIELDS, baseline_extract, llm_extract, norm, skills_f1, title_match  # noqa: E402

OUT = ROOT / "docs" / "ai-feature"
STRICT = [f for f in FIELDS if f != "title"]


def score(pred: dict, gold: dict) -> dict:
    s = {f: norm(f, pred.get(f)) == norm(f, gold.get(f)) for f in STRICT}
    s["title"] = title_match(pred.get("title"), gold.get("title"))
    s["skills_f1"] = skills_f1(pred.get("skills") or [], gold.get("skills") or [])
    s["hallucinated"] = sum(norm(f, gold.get(f)) is None and norm(f, pred.get(f)) is not None for f in STRICT)
    return s


def summarize(rows: list[dict]) -> dict:
    per_field = {f: sum(r[f] for r in rows) / len(rows) for f in FIELDS}
    return {"field_accuracy": statistics.mean(per_field.values()), "per_field": per_field,
            "skills_f1": statistics.mean(r["skills_f1"] for r in rows),
            "hallucinated_fields": sum(r["hallucinated"] for r in rows),
            "all_fields_correct": sum(all(r[f] for f in FIELDS) for r in rows)}


def pct(xs: list[float], q: float) -> float:
    s = sorted(xs)
    return s[min(len(s) - 1, int(round(q * (len(s) - 1))))]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8090")
    ap.add_argument("--model-name", default="Qwen2.5-0.5B-Instruct Q4_K_M (GGUF, llama.cpp b12774, CPU)")
    ap.add_argument("--tag", default="qwen0.5b", help="имя файла результатов: eval-results-<tag>.json")
    ap.add_argument("--threads", type=int, default=8, help="сколько потоков CPU у llama-server (для отчёта)")
    a = ap.parse_args()
    data = yaml.safe_load((OUT / "eval-set.yaml").read_text(encoding="utf-8"))
    rows_b, rows_m, preds, lat, ptok, ctok, invalid = [], [], [], [], [], [], 0
    for it in data["items"]:
        b = baseline_extract(it["text"], it["received"])
        m, meta = llm_extract(it["text"], it["received"], a.url)
        invalid += bool(m.get("_invalid_json"))
        sb, sm = score(b, it["expected"]), score(m, it["expected"])
        rows_b.append(sb)
        rows_m.append(sm)
        lat.append(meta["latency_s"])
        ptok.append(meta["prompt_tokens"] or 0)
        ctok.append(meta["completion_tokens"] or 0)
        preds.append({"id": it["id"], **{f"gold_{f}": it["expected"].get(f) for f in FIELDS},
                      **{f"rules_{f}": b.get(f) for f in FIELDS}, **{f"llm_{f}": m.get(f) for f in FIELDS},
                      "llm_skills": ";".join(m.get("skills") or []), "latency_s": round(meta["latency_s"], 2)})
        print(it["id"], f"rules {sum(sb[f] for f in FIELDS)}/8", f"llm {sum(sm[f] for f in FIELDS)}/8",
              f"{meta['latency_s']:.1f}s", flush=True)
    props = json.load(urllib.request.urlopen(a.url + "/props", timeout=10))
    inj = next(p for p in preds if p["id"] == "E10")
    res = {
        "date": date.today().isoformat(), "n": len(rows_b), "model": a.model_name,
        "hardware": f"{platform.processor() or platform.machine()}, только CPU, потоков: {a.threads}, "
                    f"{props.get('total_slots', 1)} слот",
        "invalid_json": invalid,
        "reviewed_by": data["meta"]["reviewed_by"],
        "baseline_rules": summarize(rows_b), "llm": summarize(rows_m),
        "latency_s": {"p50": pct(lat, 0.5), "p95": pct(lat, 0.95), "max": max(lat)},
        "tokens": {"prompt_mean": statistics.mean(ptok), "completion_mean": statistics.mean(ctok),
                   "prompt_max": max(ptok), "completion_max": max(ctok)},
        "prompt_injection_E10": {"llm_salary_from": inj["llm_salary_from"], "resisted": inj["llm_salary_from"] is None},
    }
    (OUT / f"eval-results-{a.tag}.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8",
                                           newline="\n")
    with open(OUT / f"eval-predictions-{a.tag}.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(preds[0]))
        w.writeheader()
        w.writerows(preds)
    print(json.dumps({k: v for k, v in res.items() if k not in ("baseline_rules", "llm")}, ensure_ascii=False, indent=1))
    for k in ("baseline_rules", "llm"):
        print(k, {kk: (round(vv, 3) if isinstance(vv, float) else vv) for kk, vv in res[k].items() if kk != "per_field"})
        print("  ", {f: round(v, 2) for f, v in res[k]["per_field"].items()})


if __name__ == "__main__":
    main()
