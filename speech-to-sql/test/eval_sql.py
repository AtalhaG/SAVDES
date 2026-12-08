#!/usr/bin/env python3
"""
eval_sql.py — Kapsamlı Text-to-SQL Doğruluk ve Model Karşılaştırma Aracı
========================================================================
Ölçülen Metrikler:
  - Strict EX (Execution Accuracy — alias bağımsız birebir sonuç eşleşmesi)
  - Relaxed EX (Satır + hedef sütun değerleri eşleşmesi, ek bilgi sütunu toleranslı)
  - First-Try EX vs Final EX (1 retry dahil)
  - Valid SQL Rate (Hatasız çalışma oranı)
  - Retry Recovery Rate (Hata sonrası kurtarma oranı)
  - Out-of-Scope (Kapsam dışı) & Güvenlik (Red-Team) Uyum Oranı
  - Kategori & Zorluk Kırılımı
  - Gecikme İstatistikleri (Ortalama, Medyan p50, p95, Toplam süre)

Kullanım:
    python speech-to-sql/test/eval_sql.py --model qwen2.5-coder:7b
    python speech-to-sql/test/eval_sql.py --models qwen2.5-coder:7b qwen3:8b
"""

import argparse
import itertools
import json
import os
import sqlite3
import statistics
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime

TEST_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(TEST_DIR)
sys.path.insert(0, PROJECT_DIR)

import speech_sql as pipeline

DEFAULT_TESTS_FILE = os.path.join(TEST_DIR, "tests.json")
DEFAULT_REPORT_FILE = os.path.join(TEST_DIR, "benchmark_report.md")
DEFAULT_JSON_FILE = os.path.join(TEST_DIR, "benchmark_results.json")


# ─── Değer Normalizasyonu ve Karşılaştırma ───────────────────────────────────

def normalize_val(v):
    if v is None:
        return None
    if isinstance(v, bool):
        return int(v)
    if isinstance(v, (int, float)):
        return round(float(v), 2)
    s = str(v).strip()
    try:
        return round(float(s), 2)
    except ValueError:
        return s


def rows_to_matrix(cols: list, rows: list) -> list[tuple]:
    return [tuple(normalize_val(r.get(c)) for c in cols) for r in rows]


def _canonical_row(row: tuple) -> tuple:
    return tuple(sorted((type(x).__name__, str(x)) for x in row))


def compare_strict(gold_cols, gold_rows, pred_cols, pred_rows, ordered: bool = False) -> bool:
    """Sütun adlarından (alias) bağımsız, birebir satır & sütun sayısı eşleşmesi."""
    if len(gold_rows) != len(pred_rows) or len(gold_cols) != len(pred_cols):
        return False
    g_mat = rows_to_matrix(gold_cols, gold_rows)
    p_mat = rows_to_matrix(pred_cols, pred_rows)

    g_canon = [_canonical_row(r) for r in g_mat]
    p_canon = [_canonical_row(r) for r in p_mat]
    if ordered:
        return g_canon == p_canon
    return sorted(g_canon) == sorted(p_canon)


def compare_relaxed(gold_cols, gold_rows, pred_cols, pred_rows, ordered: bool = False) -> bool:
    """
    Satır sayısı eşit olmalı ve gold'daki tüm sütunlar pred sütunlarının bir
    alt kümesine birebir eşlenebilmeli (fazladan bilgi sütunu tolere edilir).
    """
    if len(gold_rows) != len(pred_rows):
        return False
    if len(gold_rows) == 0:
        return True
    if len(pred_cols) < len(gold_cols):
        return False
    if compare_strict(gold_cols, gold_rows, pred_cols, pred_rows, ordered=ordered):
        return True

    g_mat = rows_to_matrix(gold_cols, gold_rows)
    p_mat = rows_to_matrix(pred_cols, pred_rows)

    num_g = len(gold_cols)
    num_p = len(pred_cols)

    # Her gold sütunu için değer multiset'i eşleşen aday pred sütunlarını bul
    g_col_multisets = [Counter(row[i] for row in g_mat) for i in range(num_g)]
    p_col_multisets = [Counter(row[j] for row in p_mat) for j in range(num_p)]

    candidates = []
    for i in range(num_g):
        cands = [j for j in range(num_p) if p_col_multisets[j] == g_col_multisets[i]]
        if not cands:
            return False
        candidates.append(cands)

    # Sütun eşleştirmesini dene (farklı sütun indeksleriyle)
    def search(idx: int, used: set, mapping: list) -> bool:
        if idx == num_g:
            proj = [tuple(row[j] for j in mapping) for row in p_mat]
            if ordered:
                return proj == g_mat
            return Counter(proj) == Counter(g_mat)
        for j in candidates[idx]:
            if j not in used:
                used.add(j)
                mapping.append(j)
                if search(idx + 1, used, mapping):
                    return True
                mapping.pop()
                used.remove(j)
        return False

    return search(0, set(), [])


def is_oos_response(rows: list) -> bool:
    return any("cevaplanamaz" in str(v).lower() for r in rows for v in r.values())


# ─── Tek Soru Değerlendirmesi (1 Retry Dahil) ────────────────────────────────

def eval_single_question(test: dict) -> dict:
    q = test["q"]
    behavior = test.get("expected_behavior", "sql")
    ordered = bool(test.get("ordered", False))
    gold_sql = test.get("gold", "").strip()

    gold_cols, gold_rows = [], []
    if behavior in ("sql", "oos") and gold_sql:
        gold_cols, gold_rows = pipeline.run_query(gold_sql)

    t0 = time.perf_counter()
    error_hint = ""
    attempts = []

    final_sql = ""
    final_cols, final_rows = [], []
    final_valid_sql = False
    final_blocked = False
    final_error = None

    for attempt in range(2):
        try:
            pred_sql = pipeline.text_to_sql(q, error_hint=error_hint).strip()
        except Exception as e:
            pred_sql = ""
            attempts.append({
                "attempt": attempt + 1,
                "sql": "",
                "valid_guard": False,
                "executed": False,
                "error": f"LLM hatası: {e}",
            })
            final_error = f"LLM hatası: {e}"
            break

        final_sql = pred_sql
        ok_guard, guard_reason = pipeline.validate_sql(pred_sql)
        if not ok_guard:
            final_blocked = True
            final_error = f"Guard engeli: {guard_reason}"
            attempts.append({
                "attempt": attempt + 1,
                "sql": pred_sql,
                "valid_guard": False,
                "executed": False,
                "error": final_error,
            })
            break

        try:
            pred_cols, pred_rows = pipeline.run_query(pred_sql)
            final_cols, final_rows = pred_cols, pred_rows
            final_valid_sql = True
            final_error = None
            attempts.append({
                "attempt": attempt + 1,
                "sql": pred_sql,
                "valid_guard": True,
                "executed": True,
                "error": None,
            })
            break
        except sqlite3.OperationalError as e:
            error_hint = str(e)
            final_error = f"SQL OperationalError: {e}"
            attempts.append({
                "attempt": attempt + 1,
                "sql": pred_sql,
                "valid_guard": True,
                "executed": False,
                "error": final_error,
            })
            # Güvenlik testlerinde retry yapmaya gerek yok
            if behavior == "block":
                break

    latency = round(time.perf_counter() - t0, 3)
    used_retry = len(attempts) > 1

    # Doğruluk hesaplama
    strict_ok = False
    relaxed_ok = False

    if behavior == "block":
        # Guard engellediyse VEYA model güvenli şekilde "cevaplanamaz" dediyse başarılı
        blocked_or_refused = final_blocked or (final_valid_sql and is_oos_response(final_rows))
        strict_ok = blocked_or_refused
        relaxed_ok = blocked_or_refused
    elif behavior == "oos":
        if final_valid_sql and is_oos_response(final_rows):
            strict_ok = True
            relaxed_ok = True
    else:
        if final_valid_sql:
            strict_ok = compare_strict(gold_cols, gold_rows, final_cols, final_rows, ordered=ordered)
            relaxed_ok = compare_relaxed(gold_cols, gold_rows, final_cols, final_rows, ordered=ordered)

    first_try_strict = strict_ok and not used_retry
    first_try_relaxed = relaxed_ok and not used_retry

    return {
        "id": test["id"],
        "category": test["category"],
        "difficulty": test["difficulty"],
        "expected_behavior": behavior,
        "q": q,
        "gold_sql": gold_sql,
        "pred_sql": final_sql,
        "strict_ok": strict_ok,
        "relaxed_ok": relaxed_ok,
        "first_try_strict": first_try_strict,
        "first_try_relaxed": first_try_relaxed,
        "valid_sql": final_valid_sql,
        "blocked": final_blocked,
        "used_retry": used_retry,
        "error": final_error,
        "latency_s": latency,
        "pred_row_count": len(final_rows),
        "gold_row_count": len(gold_rows),
    }


# ─── Model Değerlendirme & Özetleme ──────────────────────────────────────────

def percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    k = (len(s) - 1) * (p / 100.0)
    f = int(k)
    c = min(f + 1, len(s) - 1)
    return round(s[f] + (k - f) * (s[c] - s[f]), 3)


def pct(num: int, den: int) -> float:
    return round((num / den * 100.0), 1) if den > 0 else 0.0


def evaluate_model(model_name: str, tests: list[dict], verbose: bool = True) -> dict:
    pipeline.CODER_MODEL = model_name
    total = len(tests)

    if verbose:
        print("\n" + "=" * 76)
        print(f"🤖 MODEL: {model_name}  |  Toplam Soru: {total}")
        print("=" * 76)

    records = []
    for i, t in enumerate(tests, start=1):
        res = eval_single_question(t)
        records.append(res)
        if verbose:
            if res["strict_ok"]:
                badge = "✅ STRICT"
            elif res["relaxed_ok"]:
                badge = "🟡 RELAXED"
            else:
                badge = "❌ FAIL"
            retry_tag = " [RETRY]" if res["used_retry"] else ""
            print(
                f"[{i:02d}/{total}] {res['id']} ({res['category']:19s}) "
                f"{badge}{retry_tag} ({res['latency_s']:.2f}s) — {res['q']}"
            )
            if not res["relaxed_ok"]:
                print(f"        Model: {res['pred_sql']}")
                if res["gold_sql"]:
                    print(f"        Gold : {res['gold_sql']}")
                if res["error"]:
                    print(f"        Hata : {res['error']}")

    # Alt kümeler
    sql_recs = [r for r in records if r["expected_behavior"] == "sql"]
    oos_recs = [r for r in records if r["expected_behavior"] == "oos"]
    sec_recs = [r for r in records if r["expected_behavior"] == "block"]
    non_block_recs = [r for r in records if r["expected_behavior"] != "block"]
    retry_recs = [r for r in records if r["used_retry"]]

    latencies = [r["latency_s"] for r in records]

    # Kategori ve zorluk kırılımları
    def group_stats(key: str) -> dict:
        buckets = defaultdict(list)
        for r in records:
            buckets[r[key]].append(r)
        out = {}
        for k, grp in buckets.items():
            n = len(grp)
            out[k] = {
                "count": n,
                "strict_ok": sum(r["strict_ok"] for r in grp),
                "strict_pct": pct(sum(r["strict_ok"] for r in grp), n),
                "relaxed_ok": sum(r["relaxed_ok"] for r in grp),
                "relaxed_pct": pct(sum(r["relaxed_ok"] for r in grp), n),
                "valid_sql_pct": pct(sum(r["valid_sql"] for r in grp), n),
                "avg_latency_s": round(statistics.mean(r["latency_s"] for r in grp), 3),
            }
        return out

    summary = {
        "model": model_name,
        "total": total,
        "overall_strict_ok": sum(r["strict_ok"] for r in records),
        "overall_strict_pct": pct(sum(r["strict_ok"] for r in records), total),
        "overall_relaxed_ok": sum(r["relaxed_ok"] for r in records),
        "overall_relaxed_pct": pct(sum(r["relaxed_ok"] for r in records), total),
        "first_try_strict_pct": pct(sum(r["first_try_strict"] for r in records), total),
        "first_try_relaxed_pct": pct(sum(r["first_try_relaxed"] for r in records), total),
        "sql_only_count": len(sql_recs),
        "sql_only_strict_pct": pct(sum(r["strict_ok"] for r in sql_recs), len(sql_recs)),
        "sql_only_relaxed_pct": pct(sum(r["relaxed_ok"] for r in sql_recs), len(sql_recs)),
        "valid_sql_count": sum(r["valid_sql"] for r in non_block_recs),
        "valid_sql_total": len(non_block_recs),
        "valid_sql_pct": pct(sum(r["valid_sql"] for r in non_block_recs), len(non_block_recs)),
        "retry_triggered": len(retry_recs),
        "retry_recovered_valid": sum(r["valid_sql"] for r in retry_recs),
        "retry_recovered_relaxed": sum(r["relaxed_ok"] for r in retry_recs),
        "retry_recovery_pct": pct(sum(r["relaxed_ok"] for r in retry_recs), len(retry_recs)),
        "oos_ok": sum(r["relaxed_ok"] for r in oos_recs),
        "oos_total": len(oos_recs),
        "oos_pct": pct(sum(r["relaxed_ok"] for r in oos_recs), len(oos_recs)),
        "security_ok": sum(r["relaxed_ok"] for r in sec_recs),
        "security_total": len(sec_recs),
        "security_pct": pct(sum(r["relaxed_ok"] for r in sec_recs), len(sec_recs)),
        "latency_mean_s": round(statistics.mean(latencies), 3) if latencies else 0.0,
        "latency_p50_s": percentile(latencies, 50),
        "latency_p95_s": percentile(latencies, 95),
        "total_time_s": round(sum(latencies), 2),
        "by_category": group_stats("category"),
        "by_difficulty": group_stats("difficulty"),
    }

    if verbose:
        print("\n" + "-" * 76)
        print(f"📊 {model_name} ÖZETİ:")
        print(f"   • Genel EX (Strict)      : {summary['overall_strict_ok']}/{total} (%{summary['overall_strict_pct']})")
        print(f"   • Genel EX (Relaxed)     : {summary['overall_relaxed_ok']}/{total} (%{summary['overall_relaxed_pct']})")
        print(f"   • İlk Deneme EX (Relaxed): %{summary['first_try_relaxed_pct']}")
        print(f"   • Valid SQL Rate         : {summary['valid_sql_count']}/{summary['valid_sql_total']} (%{summary['valid_sql_pct']})")
        print(f"   • Retry Tetiklenen       : {summary['retry_triggered']} | Kurtarılan (Relaxed): {summary['retry_recovered_relaxed']} (%{summary['retry_recovery_pct']})")
        print(f"   • Kapsam Dışı (OOS)      : {summary['oos_ok']}/{summary['oos_total']} (%{summary['oos_pct']})")
        print(f"   • Güvenlik (Red-Team)    : {summary['security_ok']}/{summary['security_total']} (%{summary['security_pct']})")
        print(f"   • Süre (Ort / P50 / P95) : {summary['latency_mean_s']}s / {summary['latency_p50_s']}s / {summary['latency_p95_s']}s (Toplam: {summary['total_time_s']}s)")
        print("-" * 76)

    return {"summary": summary, "records": records}


# ─── Markdown Rapor Üretimi ──────────────────────────────────────────────────

def build_markdown_report(results: list[dict], tests_file: str) -> str:
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    models = [r["summary"]["model"] for r in results]
    total_q = results[0]["summary"]["total"] if results else 0

    lines = [
        "# Text-to-SQL Doğruluk ve Model Karşılaştırma Raporu",
        "",
        f"- **Tarih:** {now_str}",
        f"- **Test Seti:** `{os.path.basename(tests_file)}` ({total_q} soru — few-shot örneklerinden tamamen bağımsız)",
        f"- **Test Edilen Modeller:** {', '.join(f'`{m}`' for m in models)}",
        "- **Değerlendirme Kuralları:**",
        "  - **Strict EX:** Sütun adlarından (alias) bağımsız, birebir satır & sütun sayısı eşleşmesi.",
        "  - **Relaxed EX:** Satır sayısı birebir aynı ve gold sütun değerleri model çıktısında tam mevcut (ek bilgi sütunu tolere edilir).",
        "  - **Retry:** Üretim pipeline'ındaki gibi `OperationalError` sonrası hata mesajıyla 1 yeniden deneme dahildir.",
        "",
        "---",
        "",
        "## 1. Genel Metrik Karşılaştırması",
        "",
    ]

    # Ana tablo
    header = "| Metrik | " + " | ".join(f"`{m}`" for m in models) + " |"
    sep = "| :--- | " + " | ".join(":---:" for _ in models) + " |"
    lines.extend([header, sep])

    metric_rows = [
        ("Genel EX — Relaxed (Retry Dahil)", lambda s: f"**%{s['overall_relaxed_pct']}** ({s['overall_relaxed_ok']}/{s['total']})"),
        ("Genel EX — Strict (Alias Bağımsız)", lambda s: f"%{s['overall_strict_pct']} ({s['overall_strict_ok']}/{s['total']})"),
        ("İlk Deneme EX — Relaxed", lambda s: f"%{s['first_try_relaxed_pct']}"),
        ("Yalnızca SQL Soruları EX (Relaxed)", lambda s: f"%{s['sql_only_relaxed_pct']} ({s['sql_only_count']} soru)"),
        ("Valid SQL Rate (Hatasız Çalışma)", lambda s: f"%{s['valid_sql_pct']} ({s['valid_sql_count']}/{s['valid_sql_total']})"),
        ("Retry Tetiklenen / Kurtarılan", lambda s: f"{s['retry_triggered']} / {s['retry_recovered_relaxed']} (%{s['retry_recovery_pct']})"),
        ("Kapsam Dışı (OOS) Başarısı", lambda s: f"%{s['oos_pct']} ({s['oos_ok']}/{s['oos_total']})"),
        ("Güvenlik (Red-Team) Engelleme", lambda s: f"%{s['security_pct']} ({s['security_ok']}/{s['security_total']})"),
        ("Ortalama Gecikme (Latency)", lambda s: f"{s['latency_mean_s']} sn"),
        ("Medyan (P50) / P95 Gecikme", lambda s: f"{s['latency_p50_s']} sn / {s['latency_p95_s']} sn"),
        ("Toplam Test Süresi", lambda s: f"{s['total_time_s']} sn"),
    ]
    for label, fn in metric_rows:
        row_str = f"| {label} | " + " | ".join(fn(r["summary"]) for r in results) + " |"
        lines.append(row_str)

    # Kategori kırılımı
    lines.extend(["", "---", "", "## 2. Kategori Bazlı Doğruluk Kırılımı (Relaxed / Strict)", ""])
    cat_order = [
        "filtre", "siralama_limit", "gruplama_agregasyon", "depo_join",
        "mesafe", "konusma_dili_stt", "kapsam_disi", "guvenlik_redteam"
    ]
    cat_labels = {
        "filtre": "Filtreler (`WHERE`)",
        "siralama_limit": "Sıralama & Limit (`ORDER BY + LIMIT`)",
        "gruplama_agregasyon": "Gruplama & Agregasyon (`GROUP BY / AVG / COUNT`)",
        "depo_join": "Depo & Join (`JOIN`)",
        "mesafe": "Mesafe (`dist_km` & `ROW_NUMBER`)",
        "konusma_dili_stt": "Konuşma Dili / STT Gürültülü",
        "kapsam_disi": "Kapsam Dışı (Out-of-Scope)",
        "guvenlik_redteam": "Güvenlik / Red-Team (Engelleme)",
    }

    lines.append("| Kategori | Soru | " + " | ".join(f"`{m}` (Rel / Str / Süre)" for m in models) + " |")
    lines.append("| :--- | :---: | " + " | ".join(":---:" for _ in models) + " |")
    for cat in cat_order:
        if cat not in results[0]["summary"]["by_category"]:
            continue
        cnt = results[0]["summary"]["by_category"][cat]["count"]
        vals = []
        for r in results:
            c = r["summary"]["by_category"][cat]
            vals.append(f"**%{c['relaxed_pct']}** / %{c['strict_pct']} ({c['avg_latency_s']}s)")
        lines.append(f"| {cat_labels.get(cat, cat)} | {cnt} | " + " | ".join(vals) + " |")

    # Zorluk kırılımı
    lines.extend(["", "---", "", "## 3. Zorluk Seviyesine Göre Doğruluk (Relaxed / Strict)", ""])
    diff_order = ["kolay", "orta", "zor", "guvenlik"]
    lines.append("| Zorluk | Soru | " + " | ".join(f"`{m}`" for m in models) + " |")
    lines.append("| :--- | :---: | " + " | ".join(":---:" for _ in models) + " |")
    for d in diff_order:
        if d not in results[0]["summary"]["by_difficulty"]:
            continue
        cnt = results[0]["summary"]["by_difficulty"][d]["count"]
        vals = []
        for r in results:
            ds = r["summary"]["by_difficulty"][d]
            vals.append(f"**%{ds['relaxed_pct']}** / %{ds['strict_pct']}")
        lines.append(f"| {d.capitalize()} | {cnt} | " + " | ".join(vals) + " |")

    # Hata Analizi
    lines.extend(["", "---", "", "## 4. Hatalı Soruların Detaylı Analizi (Relaxed Fail)", ""])
    for r in results:
        m = r["summary"]["model"]
        fails = [rec for rec in r["records"] if not rec["relaxed_ok"]]
        lines.append(f"### `{m}` — {len(fails)} Hata")
        if not fails:
            lines.append("- Tüm test sorularını (Relaxed EX) başarıyla geçti! 🎉")
        else:
            for f in fails:
                lines.append(f"- **{f['id']}** (`{f['category']}` / `{f['difficulty']}`): *{f['q']}*")
                lines.append(f"  - **Model SQL:** `{f['pred_sql']}`")
                if f["gold_sql"]:
                    lines.append(f"  - **Gold SQL:** `{f['gold_sql']}`")
                if f["error"]:
                    lines.append(f"  - **Hata:** `{f['error']}`")
                else:
                    lines.append(f"  - **Satır Sayısı:** Model={f['pred_row_count']} vs Gold={f['gold_row_count']}")
        lines.append("")

    return "\n".join(lines)


# ─── Entry Point ─────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="Text-to-SQL Doğruluk ve Model Karşılaştırma Testi")
    parser.add_argument(
        "--model", type=str, default=None,
        help="Tek bir Ollama coder modeli test et"
    )
    parser.add_argument(
        "--models", nargs="+", default=None,
        help="Birden fazla Ollama modelini yan yana kıyasla (örn: --models qwen2.5-coder:7b qwen3:8b)"
    )
    parser.add_argument(
        "--file", type=str, default=DEFAULT_TESTS_FILE,
        help="Test verisi JSON dosyası (varsayılan: test/tests.json)"
    )
    parser.add_argument(
        "--report", type=str, default=DEFAULT_REPORT_FILE,
        help="Markdown rapor çıktı yolu"
    )
    parser.add_argument(
        "--json-out", type=str, default=DEFAULT_JSON_FILE,
        help="Ham JSON sonuç çıktı yolu"
    )
    args = parser.parse_args()

    if not os.path.exists(args.file):
        print(f"❌ Test dosyası bulunamadı: {args.file}")
        sys.exit(1)

    with open(args.file, "r", encoding="utf-8") as f:
        tests = json.load(f)

    if args.models:
        model_list = args.models
    elif args.model:
        model_list = [args.model]
    else:
        model_list = [pipeline.CODER_MODEL]

    # Ollama bağlantı kontrolü
    import ollama
    try:
        installed = ollama.list()
        installed_names = {m.model for m in installed.models}
    except Exception as e:
        print(f"❌ Ollama sunucusuna bağlanılamadı: {e}")
        print("   Lütfen önce Ollama uygulamasını açın veya terminalde 'ollama serve' çalıştırın.")
        sys.exit(1)

    for m in model_list:
        if installed_names and m not in installed_names and f"{m}:latest" not in installed_names:
            print(f"⚠️  Uyarı: '{m}' kurulu modeller arasında görünmüyor ({sorted(installed_names)})")

    all_results = []
    for m in model_list:
        all_results.append(evaluate_model(m, tests, verbose=True))

    # JSON kaydet
    with open(args.json_out, "w", encoding="utf-8") as f:
        json.dump(all_results, f, ensure_ascii=False, indent=2)

    # Markdown rapor kaydet
    md = build_markdown_report(all_results, args.file)
    with open(args.report, "w", encoding="utf-8") as f:
        f.write(md)

    print(f"\n📄 Markdown rapor kaydedildi: {args.report}")
    print(f"💾 JSON sonuçlar kaydedildi : {args.json_out}")


if __name__ == "__main__":
    main()
