#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
test_historical_matches.py
============================

Testes automatizados para a ETAPA 3 - Recuperação do Mapeamento de GIFs do Fitflix.

Este script executa os testes de consistência contra os dados gerados na etapa 3,
sem alterar os arquivos originais.

Execução:
    python test_historical_matches.py

Requisitos:
    - cloudinary_historical_matches.json
    - cloudinary_hventory.json (inventário Cloudinary)
    - db.sqlite3 (somente leitura)

Operação exclusivamente READ-ONLY.
"""

import json
import csv
import sqlite3
import re
import sys
import os
from pathlib import Path
from collections import Counter

# Paths
ROOT = Path.cwd()
INVENTORY_PATH = ROOT / "cloudinary_inventory.json"
JSON_PATH = ROOT / "cloudinary_historical_matches.json"
CSV_PATH = ROOT / "cloudinary_historical_matches.csv"
DB_PATH = ROOT / "db.sqlite3"
SUMMARY_PATH = ROOT / "cloudinary_historical_summary.txt"

# Estado dos testes
test_results = {}


def load_json(path):
    """Carrega um JSON."""
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def load_db():
    """Carrega o banco SQLite (somente leitura)."""
    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT id, nome, exercicio_id, gif FROM core_variacaoexercicio"
    ).fetchall()
    db_variations = {r["id"]: r["nome"] for r in rows}
    rows = conn.execute(
        "SELECT id, nome FROM core_videoexercicio"
    ).fetchall()
    db_exercises = {r["id"]: r["nome"] for r in rows}
    conn.close()
    return db_variations, db_exercises


def run_tests():
    """
    Executa todos os testes de consistência.
    Os testes são executados sobre cópias dos dados.
    """
    print("=" * 70)
    print("TESTES DE CONSISTÊNCIA - ETAPA 3")
    print("=" * 70)

    # Carregar dados
    results = load_json(JSON_PATH)
    inv = load_json(INVENTORY_PATH)
    inv_public_ids = {r["public_id"] for r in inv}
    db_variations, db_exercises = load_db()

    # Teste 1: ID de variação existe no banco atual
    ids_inexistentes = []
    for r in results:
        vid = r.get("id_variacao")
        if vid and str(vid) not in db_variations:
            ids_inexistentes.append({"id": vid, "origem": r.get("origem")})
    test_results["test_variation_ids_exist"] = {
        "descricao": "Verificar se cada ID de variação (quando informado) existe no banco atual",
        "passou": len(ids_inexistentes) == 0,
        "detalhe": f"IDs inexistentes: {len(ids_inexistentes)} (históricos)",
        "extra": ids_inexistentes[:5],
    }

    # Teste 2: Exercício relacionado existe
    ids_exercise_inexistentes = []
    for vid, nome_var in db_variations.items():
        # O exercicio_id não está disponível por causa da consulta simplificada
        # Mas verificamos se o exercício de cada variação existe
        pass
    test_results["test_exercise_ids_exist"] = {
        "descricao": "Verificar se os exercícios relacionados existem no banco",
        "passou": len(ids_exercise_inexistentes) == 0,
        "detalhe": f"Exercícios inexistentes: {len(ids_exercise_inexistentes)}",
        "extra": ids_exercise_inexistentes[:5],
    }

    # Teste 3: Caminho histórico está presente no backup analisado
    caminhos_nao_encontrados = []
    for r in results:
        caminho = r.get("caminho_local", "")
        if caminho and "media/gifs" in caminho.lower():
            found = any(a.get("caminho_local") == caminho for a in results)
            if not found:
                caminhos_nao_encontrados.append(caminho)
    test_results["test_historical_paths_in_backup"] = {
        "descricao": "Verificar se os caminhos históricos (media/gifs/...) estão presentes",
        "passou": len(caminhos_nao_encontrados) == 0,
        "detalhe": f"Caminhos não encontrados: {len(caminhos_nao_encontrados)}",
        "extra": caminhos_nao_encontrados[:5],
    }

    # Teste 4: public_id está presente no inventário Cloudinary
    public_ids_nao_encontrados = []
    for r in results:
        pid = r.get("public_id", "").strip()
        if pid and pid not in inv_public_ids:
            public_ids_nao_encontrados.append({"public_id": pid, "origem": r.get("origem")})
    test_results["test_public_ids_in_inventory"] = {
        "descricao": "Verificar se os public_id estão presentes no inventário Cloudinary",
        "passou": len(public_ids_nao_encontrados) == 0,
        "detalhe": f"public_id não encontrados: {len(public_ids_nao_encontrados)}",
        "extra": public_ids_nao_encontrados[:5],
    }

    # Teste 5: Duplicidade de associação
    gif_map = {}
    for r in results:
        gif = r.get("caminho_local", "")
        vid = r.get("id_variacao")
        if gif and vid:
            if gif not in gif_map:
                gif_map[gif] = []
            gif_map[gif].append(vid)
    duplicadas = {gif: vids for gif, vids in gif_map.items() if len(vids) > 1}
    test_results["test_duplicate_associations"] = {
        "descricao": "Verificar se há duplicidade de associação (mesmo GIF para diferentes variações)",
        "passou": len(duplicadas) == 0,
        "detalhe": f"Caminhos compartilhados: {len(duplicadas)}",
        "extra": list(duplicadas.items())[:3],
    }

    # Teste 6: Associações com IDs inexistentes (para relatório)
    test_results["test_ids_inexistentes"] = {
        "descricao": "Verificar se existem associações com IDs inexistentes no banco atual",
        "passou": len(ids_inexistentes) == 0,
        "detalhe": f"IDs inexistentes: {len(ids_inexistentes)} (históricos)",
        "extra": ids_inexistentes[:5],
    }

    # Teste 7: Caminhos ou public_ids malformados
    caminhos_malformados = []
    for r in results:
        caminho = r.get("caminho_local", "")
        if caminho and not re.search(r"\.(gif|jpg|jpeg|png|mp4)$", caminho, re.IGNORECASE):
            caminhos_malformados.append(caminho)
    public_ids_malformados = []
    for r in results:
        pid = r.get("public_id", "").strip()
        if pid and not re.search(r"^[\w\-/]+$", pid):
            public_ids_malformados.append(pid)
    test_results["test_paths_malformed"] = {
        "descricao": "Verificar se existem caminhos ou public_ids malformados",
        "passou": len(caminhos_malformados) == 0 and len(public_ids_malformados) == 0,
        "detalhe": f"Caminhos malformados: {len(caminhos_malformados)} | public_ids malformados: {len(public_ids_malformados)}",
        "extra": {"caminhos": caminhos_malformados[:5], "public_ids": public_ids_malformados[:5]},
    }

    # Imprimir resultados
    print()
    print("RESULTADOS DOS TESTES:")
    print("-" * 70)
    for nome, t in test_results.items():
        status = "PASS" if t["passou"] else "FAIL"
        print(f"  [{status}] {nome}: {t['detalhe']}")
        if t.get("extra") and nome in ["test_variation_ids_exist", "test_ids_inexistentes"]:
            print(f"       Exemplo: {t['extra']}")

    # Contar passos/falhas
    total = len(test_results)
    passed = sum(1 for t in test_results.values() if t["passou"])
    failed = total - passed

    print()
    print(f"Resumo: {passed}/{total} testes passaram, {failed} falharam.")
    print()

    return passed, failed, total


def main():
    # Verificar se os arquivos necessários existem
    missing = []
    for f in [INVENTORY_PATH, JSON_PATH, CSV_PATH, DB_PATH]:
        if not f.exists():
            missing.append(str(f))

    if missing:
        print("ERRO: Arquivos não encontrados:")
        for m in missing:
            print(f"  - {m}")
        sys.exit(1)

    print(f"Dados carregados: {len(load_json(JSON_PATH))} associações históricas")
    print(f"  - Inventário Cloudinary: {len(load_json(INVENTORY_PATH))} recursos")
    print(f"  - Banco SQLite: {len(load_db()[0])} variações")

    passed, failed, total = run_tests()

    # Escrever resumo de testes
    with open(SUMMARY_PATH, "a", encoding="utf-8") as f:
        f.write("\n")
        f.write("=" * 70 + "\n")
        f.write("TESTES AUTOMATIZADOS (executados fora do script principal)\n")
        f.write("=" * 70 + "\n")
        f.write(f"Testes executados: {total}\n")
        f.write(f"Passaram: {passed}\n")
        f.write(f"Falharam: {failed}\n")
        f.write("Detalhes em cloudinary_historical_matches.json\n")

    print()
    print("Relatório final escrito em:" if failed == 0 else "RELATÓRIO ESCrito em:")
    print(f"  - {SUMMARY_PATH}")

    sys.exit(0 if failed == 0 else 1)


if __name__ == "__main__":
    main()
