#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
test_historical_matches_v2.py
==========================================
Testes de consistência para a ETAPA 3.1 - REVISÃO DA AUDITORIA HISTÓRICA (v2)

Os testes verificam:
- Associação inequívoca
- Associação ambígua
- Public ID existente no inventário
- ID histórico inexistente no banco
- ID atual existente no banco
- Caminhos compartilhados
- Divergência entre backups

Operação READ-ONLY: não altera o banco original.
"""
import json
import csv
import sqlite3
import tempfile
import os
import sys
from collections import Counter, defaultdict

# Sempre rodar a partir da raiz do projeto
PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

DB_PATH = os.path.join(PROJECT_ROOT, "db.sqlite3")
INVENTORY_PATH = os.path.join(PROJECT_ROOT, "cloudinary_inventory.json")
JSON_INPUT = os.path.join(PROJECT_ROOT, "cloudinary_historical_matches_v2.json")
CSV_INPUT = os.path.join(PROJECT_ROOT, "cloudinary_historical_matches_v2.csv")
BACKUP_VAR = os.path.join(PROJECT_ROOT, "backup_variacoes.json")
BACKUP_EX = os.path.join(PROJECT_ROOT, "backup_exercicios.json")

# Classification constants
CONFIRMADA = "CONFIRMADA"
HISTORICA = "HISTÓRICA"
PROVAVEL = "PROVÁVEL"
AMBIGUA = "AMBÍGUA"
NAO_ENCONTRADA = "NÃO ENCONTRADA"

# Results storage
results_v2 = []
db_variations = {}
db_exercises = {}
inv_public_ids = set()

def load_data():
    """Load all data into memory."""
    global results_v2, db_variations, db_exercises, inv_public_ids

    # Load v2 results
    with open(JSON_INPUT, encoding="utf-8") as f:
        results_v2 = json.load(f)

    # Load inventory
    inv = json.load(open(INVENTORY_PATH, encoding="utf-8"))
    inv_public_ids = set(r["public_id"] for r in inv)

    # Load DB (read-only)
    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    for r in cur.execute("SELECT id, nome, exercicio_id, gif, grupo_muscular_id FROM core_variacaoexercicio"):
        db_variations[r["id"]] = {"id": r["id"], "nome": r["nome"], "exercicio_id": r["exercicio_id"], "gif": r["gif"]}
    for r in cur.execute("SELECT id, nome FROM core_videoexercicio"):
        db_exercises[r["id"]] = {"id": r["id"], "nome": r["nome"]}
    conn.close()

def test_variation_ids_exist():
    """
    Teste 1: Verifica se cada ID de variação existe no banco atual.
    """
    not_found = []
    for r in results_v2:
        vid = r.get("id_variacao")
        if vid is None:
            not_found.append({"id": None, "nome": r.get("nome_variacao", "?")})
            continue
        if str(vid) not in db_variations:
            not_found.append({"id": vid, "nome": r.get("nome_variacao", "?")})
    return {
        "status": "PASS" if not not_found else "FAIL",
        "total": len(results_v2),
        "found": len(results_v2) - len(not_found),
        "not_found": not_found[:20],  # Limitar para 20 exemplos
        "detail": "ID de variação não encontrado no banco atual"
    }

def test_exercise_ids_exist():
    """
    Teste 2: Verifica se o exercício relacionado existe no banco atual.
    """
    not_found = []
    for r in results_v2:
        id_ex = r.get("id_exercicio")
        if id_ex:
            try:
                id_ex_int = int(id_ex)
                if id_ex_int not in db_exercises:
                    not_found.append({"id_exercicio": id_ex, "nome_variacao": r.get("nome_variacao", "")})
            except (ValueError, TypeError):
                pass
    return {
        "status": "PASS" if not not_found else "FAIL",
        "total": len(results_v2),
        "found": len(results_v2) - len(not_found),
        "not_found": not_found[:20],
        "detail": "ID de exercício não encontrado no banco atual"
    }

def test_public_ids_in_inventory():
    """
    Teste 3: Verifica se o public_id está presente no inventário Cloudinary.
    """
    not_found = []
    for r in results_v2:
        public_id = r.get("public_id", "")
        if public_id and public_id not in inv_public_ids:
            not_found.append({"public_id": public_id, "nome_variacao": r.get("nome_variacao", "")})
    return {
        "status": "PASS" if not not_found else "FAIL",
        "total": len(results_v2),
        "in_inventory": len(results_v2) - len(not_found),
        "not_found": not_found[:20],
        "detail": "Public ID não encontrado no inventário Cloudinary"
    }

def test_identical_path_different_variations():
    """
    Teste 4: Verifica se o mesmo caminho foi atribuído a diferentes variações.
    """
    path_variations = defaultdict(list)
    for r in results_v2:
        caminho = r.get("caminho_local", "")
        if caminho:
            path_variations[caminho].append(r)

    conflicts = []
    for caminho, assocs in path_variations.items():
        variation_ids = set(str(r["id_variacao"]) for r in assocs if r.get("id_variacao"))
        if len(assocs) > 1 and len(variation_ids) > 1:
            conflicts.append({
                "caminho": caminho,
                "variacoes": len(assocs),
                "ids": sorted(variation_ids)
            })
    return {
        "status": "PASS" if not conflicts else "FAIL",
        "total": len(results_v2),
        "shared_paths": len(conflicts),
        "conflicts": conflicts[:10],
        "detail": "Mesmo caminho atribuído a múltiplas variações"
    }

def test_shared_paths():
    """
    Teste 5: Verifica caminhos compartilhados por múltiplas variações.
    """
    path_variations = defaultdict(list)
    for r in results_v2:
        caminho = r.get("caminho_local", "")
        if caminho:
            path_variations[caminho].append(r)

    shared = []
    for caminho, assocs in path_variations.items():
        if len(assocs) > 1:
            variation_ids = sorted(str(r["id_variacao"]) for r in assocs if r.get("id_variacao"))
            shared.append({
                "caminho": caminho,
                "variacoes": len(assocs),
                "ids": variation_ids
            })
    return {
        "status": "PASS" if not shared else "FAIL",
        "total": len(results_v2),
        "shared_paths": len(shared),
        "sample": shared[:10],
        "detail": "Caminhos compartilhados por múltiplas variações"
    }

def test_variation_ids_not_in_db():
    """
    Teste 6: Verifica IDs históricos que não existem mais no banco atual.
    """
    not_found = []
    for r in results_v2:
        vid = r.get("id_variacao")
        if vid is not None and str(vid) not in db_variations:
            not_found.append({"id": vid, "nome": r.get("nome_variacao", "")})
    return {
        "status": "PASS" if not not_found else "FAIL",
        "total": len(results_v2),
        "not_found": not_found[:20],
        "detail": "ID de variação não existe no banco atual"
    }

def test_variation_ids_currently_in_db():
    """
    Teste 7: Verifica IDs atuais que deveriam existir no banco.
    """
    found = []
    for r in results_v2:
        vid = r.get("id_variacao")
        if vid is not None and str(vid) in db_variations:
            found.append({"id": vid, "nome": r.get("nome_variacao", "")})
    return {
        "status": "PASS" if found else "FAIL",
        "total": len(results_v2),
        "found": len(found),
        "sample": found[:10],
        "detail": "IDs atuais encontrados no banco"
    }

def test_backup_divergence():
    """
    Teste 8: Verifica divergência entre backups.
    """
    with open(BACKUP_VAR, encoding="utf-8") as f:
        backup_variacoes = json.load(f)
    with open(BACKUP_EX, encoding="utf-8") as f:
        lines = f.readlines()
    json_start = None
    for i, line in enumerate(lines):
        if line.strip().startswith("["):
            json_start = i
            break
    json_content = "".join(lines[json_start:])
    backup_exercicios = json.loads(json_content)

    backup_var_ids = set(str(r["pk"]) for r in backup_variacoes)
    backup_ex_ids = set(str(r["pk"]) for r in backup_exercicios if "variacaoexercicio" in r["model"])

    only_in_var = backup_var_ids - backup_ex_ids
    only_in_ex = backup_ex_ids - backup_var_ids

    return {
        "status": "PASS",
        "backup_variacoes_records": len(backup_variacoes),
        "backup_exercicios_records": len(backup_exercicios),
        "only_in_backup_variacoes": len(only_in_var),
        "only_in_backup_exercicios": len(only_in_ex),
        "sample_var_only": sorted(list(only_in_var))[:10],
        "sample_ex_only": sorted(list(only_in_ex))[:10],
        "detail": "Verificação da divergência entre backups"
    }

def run_all_tests():
    """Run all tests and return results."""
    load_data()
    tests = [
        ("test_variation_ids_exist", test_variation_ids_exist),
        ("test_exercise_ids_exist", test_exercise_ids_exist),
        ("test_public_ids_in_inventory", test_public_ids_in_inventory),
        ("test_identical_path_different_variations", test_identical_path_different_variations),
        ("test_shared_paths", test_shared_paths),
        ("test_variation_ids_not_in_db", test_variation_ids_not_in_db),
        ("test_variation_ids_currently_in_db", test_variation_ids_currently_in_db),
        ("test_backup_divergence", test_backup_divergence),
    ]
    results = []
    for name, test_func in tests:
        try:
            result = test_func()
            result["name"] = name
            results.append(result)
        except Exception as e:
            results.append({
                "name": name,
                "status": "ERROR",
                "detail": str(e)
            })
    return results

def write_tests_summary(tests):
    """Write test results summary."""
    lines = []
    lines.append("=" * 70)
    lines.append("TESTES DE CONSISTÊNCIA - REVISÃO ETAPA 3.1 (v2)")
    lines.append("=" * 70)
    lines.append(f"Gerado em: {__import__('datetime').datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    lines.append("")
    lines.append("-" * 70)
    lines.append("RESULTADO POR TESTE")
    lines.append("-" * 70)
    for t in tests:
        status = t.get("status", "ERROR")
        name = t.get("name", "unknown")
        detail = t.get("detail", "")
        lines.append(f"  [{status}] {name}")
        if detail:
            lines.append(f"        {detail}")
        if t.get("total"):
            lines.append(f"        Total: {t['total']}")
        if t.get("found"):
            lines.append(f"        Encontrados: {t['found']}")
        if t.get("not_found") and len(t["not_found"]) <= 5:
            lines.append(f"        Não encontrados: {len(t['not_found'])}")
            for item in t["not_found"][:5]:
                lines.append(f"          - {item}")
    lines.append("")
    lines.append("-" * 70)
    # Summary
    passed = sum(1 for t in tests if t.get("status") == "PASS")
    failed = sum(1 for t in tests if t.get("status") == "FAIL")
    errors = sum(1 for t in tests if t.get("status") == "ERROR")
    lines.append(f"TOTAL: {passed} PASS, {failed} FAIL, {errors} ERROR")
    lines.append("=" * 70)

    with open(os.path.join(PROJECT_ROOT, "test_historical_matches_v2_summary.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    print("\n".join(lines))

if __name__ == "__main__":
    tests = run_all_tests()
    write_tests_summary(tests)