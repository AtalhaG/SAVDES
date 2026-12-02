#!/usr/bin/env python3
"""
eval_sql.py — Text-to-SQL Pipeline Doğruluk Değerlendirmesi
===========================================================
tests.json dosyasını okur, üretilen SQL ile gold SQL'i salt-okunur DB'de
çalıştırarak sonuçları sıra bağımsız (sorted(map(str, rows))) karşılaştırır.

Kullanım:
    python eval_sql.py
    python eval_sql.py --model qwen2.5-coder:7b
    python eval_sql.py --model qwen3:8b
"""

import argparse
import json
import os
import sys
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)
import speech_sql as pipeline

DEFAULT_TESTS_FILE = os.path.join(BASE_DIR, "tests.json")


def evaluate(test_file: str = DEFAULT_TESTS_FILE, model_name: str | None = None):
    if model_name:
        pipeline.CODER_MODEL = model_name

    print(f"🔬 Değerlendirme Başlatılıyor...")
    print(f"🤖 Model: {pipeline.CODER_MODEL}")
    print(f"📁 Test Dosyası: {test_file}")
    print("=" * 70)

    if not os.path.exists(test_file):
        print(f"❌ Test dosyası bulunamadı: {test_file}")
        sys.exit(1)

    with open(test_file, "r", encoding="utf-8") as f:
        tests = json.load(f)

    total = len(tests)
    correct = 0

    for i, test in enumerate(tests, start=1):
        q = test["q"]
        gold_sql = test["gold"].strip()
        print(f"\n[{i}/{total}] Soru: {q}")

        # 1. Gold SQL çalıştır
        try:
            _, gold_rows = pipeline.run_query(gold_sql)
            gold_normalized = sorted(map(str, gold_rows))
        except Exception as e:
            print(f"  ❌ Gold SQL çalıştırma hatası: {e}")
            print(f"     Gold SQL: {gold_sql}")
            continue

        # 2. Modelden SQL üret
        try:
            pred_sql = pipeline.text_to_sql(q).strip()
            print(f"  🛠 Model SQL: {pred_sql}")
        except Exception as e:
            print(f"  ❌ SQL üretme hatası: {e}")
            pred_sql = ""

        # 3. Model SQL'i çalıştır ve karşılaştır
        if not pred_sql:
            is_match = False
            exec_err = "SQL üretilemedi"
        else:
            try:
                _, pred_rows = pipeline.run_query(pred_sql)
                pred_normalized = sorted(map(str, pred_rows))
                is_match = (gold_normalized == pred_normalized)
                exec_err = None
            except Exception as e:
                is_match = False
                exec_err = str(e)

        # 4. Değerlendir
        if is_match:
            correct += 1
            print("  ✅ BAŞARILI (Sonuçlar eşleşti)")
        else:
            print("  ❌ YANLIŞ")
            print(f"     Model SQL: {pred_sql}")
            print(f"     Gold SQL : {gold_sql}")
            if exec_err:
                print(f"     Hata     : {exec_err}")

    acc = (correct / total * 100.0) if total > 0 else 0.0
    print("\n" + "=" * 70)
    print(f"📊 ÖZET: {correct}/{total} Doğru  |  Doğruluk Oranı: %{acc:.1f}")
    print("=" * 70)
    return correct, total, acc


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Text-to-SQL Doğruluk Testi")
    parser.add_argument(
        "--model", type=str, default=None,
        help="Kullanılacak Ollama coder modeli (varsayılan: speech_sql.CODER_MODEL)"
    )
    parser.add_argument(
        "--file", type=str, default=DEFAULT_TESTS_FILE,
        help="Test verisi JSON dosyası (varsayılan: tests.json)"
    )
    args = parser.parse_args()

    evaluate(test_file=args.file, model_name=args.model)
