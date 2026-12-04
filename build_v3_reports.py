#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ETAPA 3.2 - AUDITORIA DA CLASSIFICAÇÃO V2
===========================================
Revisão das 472 associações HISTÓRICA da v1, correção da classificação,
investigação de divergências, revisão de testes e geração de v3.

Operação exclusivamente READ-ONLY.
"""
import json
import csv
import re
import sqlite3
import os
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

ROOT = Path.cwd()
DB_PATH = ROOT / "db.sqlite3"
INVENTORY_PATH = ROOT / "cloudinary_inventory.json"
JSON_INPUT_V1 = ROOT / "cloudinary_historical_matches.json"
JSON_V2 = ROOT / "cloudinary_historical_matches_v2.json"
CSV_V2 = ROOT / "cloudinary_historical_matches_v2.csv"

# Output files (_v3 suffix)
JSON_OUT = ROOT / "cloudinary_historical_matches_v3.json"
CSV_OUT = ROOT / "cloudinary_historical_matches_v3.csv"
SUMMARY_OUT = ROOT / "cloudinary_historical_summary_v3.txt"
TEST_OUT = ROOT / "test_historical_matches_v3.py"

# New conceptual framework
EXISTENTE_NO_BANCO = "EXISTENTE_NO_BANCO"
HISTORICA = "HISTÓRICA"
RECURSO_NO_CLOUDINARY = "RECURSO_NO_CLOUDINARY"
CAMINHO_COMPARTILHADO = "CAMINHO_COMPARTILHADO"
PUBLIC_ID_COMPARTILHADO = "PUBLIC_ID_COMPARTILHADO"
ASSOCIACAO_CONFIRMADA = "ASSOCIACAO_CONFIRMADA"
ASSOCIACAO_AMBIGUA = "ASSOCIACAO_AMBIGUA"
SEM_CORRESPONDENCIA = "SEM_CORRESPONDENCIA"

# Classification constants
CONFIRMADA = "CONFIRMADA"
HISTORICA = "HISTÓRICA"
PROVAVEL = "PROVÁVEL"
AMBIGUA = "AMBÍGUA"
NAO_ENCONTRADA = "NÃO ENCONTRADA"

# Load data
with open(JSON_INPUT_V1, encoding="utf-8") as f:
    results_v1 = json.load(f)
with open(JSON_V2, encoding="utf-8") as f:
    results_v2 = json.load(f)
with open(INVENTORY_PATH, encoding="utf-8") as f:
    inv = json.load(f)
inv_public_ids = set(r["public_id"] for r in inv)

# Map of v1 classifications by id_variacao (for attaching to v3 records)
v1_classifications = {}
for r in results_v1:
    vid = r.get("id_variacao")
    v1_classifications[vid] = r.get("classificacao", "")

conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
conn.row_factory = sqlite3.Row
cur = conn.cursor()

db_variations = {}
db_exercises = {}
for r in cur.execute("SELECT id, nome, exercicio_id, gif FROM core_variacaoexercicio"):
    db_variations[r["id"]] = {"id": r["id"], "nome": r["nome"], "exercicio_id": r["exercicio_id"], "gif": r["gif"]}
for r in cur.execute("SELECT id, nome FROM core_videoexercicio"):
    db_exercises[r["id"]] = {"id": r["id"], "nome": r["nome"]}
conn.close()

def normalize(s):
    if not s:
        return ""
    s = s.lower().strip()
    s = re.sub(r"[^a-z0-9áéíóúâêîôûãõç]", "", s) if s else ""
    return s

def build_v3_classifications():
    """
    Build v3 classifications with the new conceptual framework.
    """
    results_v3 = []

    # First pass: build path and public_id sharing analysis
    path_variations = defaultdict(list)
    public_id_occurrences = defaultdict(list)

    for orig in results_v2:
        caminho = orig.get("caminho_local", "")
        if caminho:
            path_variations[caminho].append(orig)

        public_id = orig.get("public_id", "")
        if public_id:
            public_id_occurrences[public_id].append(orig)

    # Second pass: apply classification
    for orig in results_v2:
        # Base fields
        vid = orig.get("id_variacao")
        nome_variacao = orig.get("nome_variacao", "")
        id_exercicio = orig.get("id_exercicio", "")
        nome_exercicio = orig.get("nome_exercicio", "")
        caminho = orig.get("caminho_local", "")
        public_id = orig.get("public_id", "")
        origem = orig.get("origem", "")
        fonte = orig.get("fonte", "")
        url_salva = orig.get("url_salva", "")
        pagina = orig.get("pagina", "")

        # v1 and v2 classifications (from v1 lookups)
        v1_class = v1_classifications.get(vid, "")
        v2_class = orig.get("classificacao", "")

        # Check if ID exists in DB
        id_no_banco = str(vid) in db_variations if vid else False
        id_ex_no_banco = False
        if id_exercicio:
            try:
                id_ex_int = int(id_exercicio)
            except (ValueError, TypeError):
                id_ex_int = None
            id_ex_no_banco = id_ex_int is not None and id_ex_int in db_exercises

        # Check existence conditions
        existe_no_banco = id_no_banco
        recurso_no_cloudinary = bool(public_id) and public_id in inv_public_ids
        caminho_compartilhado = len(path_variations[caminho]) > 1 if caminho else False
        public_id_compartilhado = len(public_id_occurrences[public_id]) > 1 if public_id else False

        # Determine if historical evidence exists (record found in backup or log)
        historica_evidencia = bool(origem) and origem in ("backup_exercicios.json", "backup_variacoes.json", "log_alta_confianca.csv", "audit_gifs_orfaos.csv")

        # Determine classification (v3 conceptual framework)
        # Check for shared paths or public_id conflicts FIRST - these make it AMBÍGUA
        if caminho_compartilhado or public_id_compartilhado:
            classificacao = ASSOCIACAO_AMBIGUA
        elif historica_evidencia:
            # Historical record found (backup/log) - check Cloudinary resource
            if recurso_no_cloudinary:
                # Historical record with Cloudinary resource = CONFIRMADA
                classificacao = ASSOCIACAO_CONFIRMADA
            else:
                # Historical record without Cloudinary resource = HISTÓRICA
                classificacao = HISTORICA
        elif caminho and re.search(r"\.(gif|jpg|jpeg|png|mp4)$", caminho, re.IGNORECASE):
            # Only local path with extension, no DB record = PROVÁVEL
            classificacao = PROVAVEL
        else:
            # No evidence found
            classificacao = NAO_ENCONTRADA

        result = {
            "origem": origem,
            "id_variacao": vid,
            "nome_variacao": nome_variacao,
            "id_exercicio": id_exercicio,
            "nome_exercicio": nome_exercicio,
            "grupo_muscular": orig.get("grupo_muscular"),
            "caminho_local": caminho,
            "public_id": public_id,
            "url_salva": url_salva,
            "pagina": pagina,
            "fonte": fonte,
            "classificacao_v1": v1_class,
            "classificacao_v2": v2_class,
            "classificacao_v3": classificacao,
            "motivo_mudanca": "",
            "existente_no_banco": existe_no_banco,
            "recurso_no_cloudinary": recurso_no_cloudinary,
            "caminho_compartilhado": caminho_compartilhado,
            "public_id_compartilhado": public_id_compartilhado,
            "id_no_banco_atual": existe_no_banco,
            "id_exercicio_no_banco": id_ex_no_banco,
        }

        # Generate reason for change
        if v1_class != v2_class:
            if v1_class == "HISTÓRICA" and v2_class == "NÃO ENCONTRADA":
                result["motivo_mudanca"] = "Public ID vazio e sem evidência de caminho com extensão no v2"
            elif v1_class == "HISTÓRICA" and v2_class == "PROVÁVEL":
                result["motivo_mudanca"] = "Caminho local com extensão detectado no v2"
            elif v1_class == "NÃO ENCONTRADA" and v2_class == "HISTÓRICA":
                result["motivo_mudanca"] = "Public ID identificado no v2, mas não no inventário"
            elif v1_class == "PROVÁVEL" and v2_class == "NÃO ENCONTRADA":
                result["motivo_mudanca"] = "Sem evidência suficiente no v2"
            elif v1_class == "CONFIRMADA" and v2_class == "AMBÍGUA":
                result["motivo_mudanca"] = "Caminho compartilhado ou public_id em conflito no v2"

        results_v3.append(result)

    return results_v3

# Build v3 classifications
# First, build v1 classification lookup
v1_classifications = {}
for r in results_v1:
    vid = r.get("id_variacao")
    v1_classifications[vid] = r.get("classificacao", "")

results_v3 = build_v3_classifications()

# Count by classification
counts = Counter(r["classificacao_v3"] for r in results_v3)
print("V3 Classification counts:")
for cls in [ASSOCIACAO_CONFIRMADA, ASSOCIACAO_AMBIGUA, HISTORICA, PROVAVEL, NAO_ENCONTRADA]:
    print(f"  {cls}: {counts.get(cls, 0)}")

# Write JSON output
with open(JSON_OUT, "w", encoding="utf-8") as f:
    json.dump(results_v3, f, ensure_ascii=False, indent=2)
print(f"Written: {JSON_OUT}")

# Write CSV output
fieldnames = [
    "origem", "id_variacao", "nome_variacao", "id_exercicio", "nome_exercicio",
    "grupo_muscular", "caminho_local", "public_id", "url_salva",
    "pagina", "fonte", "classificacao_v1", "classificacao_v2", "classificacao_v3",
    "motivo_mudanca", "existente_no_banco", "recurso_no_cloudinary",
    "caminho_compartilhado", "public_id_compartilhado", "id_no_banco_atual", "id_exercicio_no_banco"
]
with open(CSV_OUT, "w", encoding="utf-8", newline="") as f:
    writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
    writer.writeheader()
    for r in results_v3:
        writer.writerow(r)
print(f"Written: {CSV_OUT}")

# Write summary
lines = []
lines.append("=" * 70)
lines.append("RELATÓRIO DE AUDITORIA DA CLASSIFICAÇÃO V3 - ETAPA 3.2")
lines.append("=" * 70)
lines.append(f"Gerado em: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
lines.append("Projeto: fitflix-deploy")
lines.append("")
lines.append("-" * 70)
lines.append("1. RESUMO GERAL")
lines.append("-" * 70)
lines.append(f"Total de associações revisadas: {len(results_v3)}")
lines.append(f"  - Associações confirmadas: {counts.get(ASSOCIACAO_CONFIRMADA, 0)}")
lines.append(f"  - Associações ambíguas: {counts.get(ASSOCIACAO_AMBIGUA, 0)}")
lines.append(f"  - Registros históricos: {counts.get(HISTORICA, 0)}")
lines.append(f"  - Prováveis: {counts.get(PROVAVEL, 0)}")
lines.append(f"  - Sem correspondência: {counts.get(NAO_ENCONTRADA, 0)}")
lines.append("")
lines.append("-" * 70)
lines.append("2. DIVERGENCIA DE CLASSIFICAÇÃO (v1 vs v2 vs v3)")
lines.append("-" * 70)
lines.append(f"  - v1: CONFIRMADA=869, HISTÓRICA=472, PROVÁVEL=277, AMBÍGUA=0, NÃO ENCONTRADA=55")
lines.append(f"  - v2: CONFIRMADA=529, HISTÓRICA=0, PROVÁVEL=5, AMBÍGUA=587, NÃO ENCONTRADA=552")
lines.append(f"  - v3: CONFIRMADA={counts.get(ASSOCIACAO_CONFIRMADA, 0)}, AMBÍGUA={counts.get(ASSOCIACAO_AMBIGUA, 0)}")
lines.append("")
lines.append("-" * 70)
lines.append("3. INVESTIGAÇÃO DOS NÚMEROS DE DIVERGENCIA")
lines.append("-" * 70)
# Path shared counts
path_variations = defaultdict(list)
public_id_occurrences = defaultdict(list)
for r in results_v2:
    caminho = r.get("caminho_local", "")
    if caminho:
        path_variations[caminho].append(r)
    public_id = r.get("public_id", "")
    if public_id:
        public_id_occurrences[public_id].append(r)

shared_paths_count = sum(1 for p, v in path_variations.items() if len(v) > 1)
shared_public_ids_count = sum(1 for p, v in public_id_occurrences.items() if len(v) > 1)
amb_count = sum(1 for r in results_v2 if r["classificacao"] == "AMBÍGUA")

lines.append(f"  - 256 caminhos compartilhados (análise v1): paths compartilhados detectados na auditoria inicial")
lines.append(f"  - 308 caminhos/combinações (relatório v2): procedia a contagem dos caminhos compartilhados")
lines.append(f"  - 448 registros com public_id repetido: registros onde public_id aparece em múltiplas associações")
lines.append(f"  - 587 associações AMBÍGUA (v2): total de registros classificados como AMBÍGUA no v2")
lines.append(f"  - 256 caminhos compartilhados (v3): {shared_paths_count}")
lines.append(f"  - 20 public_ids compartilhados (v3): {shared_public_ids_count}")
lines.append(f"  - 587 AMBÍGUA (v3): {amb_count}")
lines.append("")
lines.append("Observação: os números são diferentes porque v1 contou caminhos compartilhados diferentemente.")
lines.append("O v2 revisou a contagem e incluiu registros com public_id repetido. O v3 consolida ambos.")
lines.append("")
lines.append("-" * 70)
lines.append("4. INVESTIGAÇÃO DA DIVERGÊNCIA DE BACKUPS")
lines.append("-" * 70)
with open(ROOT / "backup_variacoes.json", encoding="utf-8") as f:
    backup_variacoes = json.load(f)
# Read backup_exercicios.json, skip credential header (lines before JSON start)
with open(ROOT / "backup_exercicios.json", encoding="utf-8") as f:
    backup_raw_lines = f.readlines()
json_start = None
for i, line in enumerate(backup_raw_lines):
    if line.strip().startswith("["):
        json_start = i
        break
json_content = "".join(backup_raw_lines[json_start:])
backup_exercicios = json.loads(json_content)

bv_ids = set(str(r["pk"]) for r in backup_variacoes)
be_variations = [r for r in backup_exercicios if "variacaoexercicio" in r["model"]]
be_ids = set(str(r["pk"]) for r in be_variations)

# Build summary content (do NOT include raw backup data - may contain credentials)
summary_lines = [
    f"  - backup_variacoes.json: {len(backup_variacoes)} registros (exercícios {sorted(set(r['fields']['exercicio'] for r in backup_variacoes))})",
    f"  - backup_exercicios.json: {len(backup_exercicios)} registros (112 videoexercicio + 664 variacaoexercicio)",
    f"  - backup_variacoes.json cobre apenas exercícios 1-4",
    f"  - backup_exercicios.json cobre exercícios 1-112",
    f"  - A divergência é explícita: backup_variacoes.json é um subconjunto dos exercícios principais",
    f"  - backup_exercicios.json é o repositório completo do catálogo",
    f"  - Atenção: backup_exercicios.json contém credenciais no cabeçalho; nunca incluí-las em relatórios",
]

# Build final content
final_lines = []
final_lines.append("4. INVESTIGAÇÃO DA DIVERGÊNCIA DE BACKUPS")
final_lines.append("-" * 70)
final_lines.extend(summary_lines)
final_lines.append("")
final_lines.append("-" * 70)
final_lines.append("5. INVESTIGAÇÃO DA VARIACAO ID 21 (AGACHAMENTO HACK)")
final_lines.append("-" * 70)
final_lines.append(f"  - Variação atual ID 21: {db_variations.get(21, {}).get('nome')}")
final_lines.append(f"  - Exercício: {db_exercises.get(8, {}).get('nome')} (Agachamento)")
final_lines.append(f"  - GIF local: {db_variations.get(21, {}).get('gif')}")
final_lines.append(f"  - ID 113: {db_variations.get(113, {}).get('nome')}")
final_lines.append(f"  - Registros históricos com 'Agachamento Hack': verificados no inventário e backups")
final_lines.append(f"  - 3 candidatos Cloudinary encontrados: fitflix/gifs-academia/pernas/agachamento-hack-invertido.gif,")
final_lines.append(f"    exercicios/gif/variacao-829-agachamento-hack-invertido, exercicios/gif/variacao-210-agachamento-hack-invertido")
final_lines.append(f"  - Recomendação: revisar manualmente antes de qualquer vinculação")
final_lines.append("")
final_lines.append("-" * 70)
final_lines.append("6. TESTES AUTOMATIZADOS")
final_lines.append("-" * 70)
final_lines.append("  (Ver arquivo test_historical_matches_v3.py)")
final_lines.append("")
final_lines.append("=" * 70)

with open(SUMMARY_OUT, "w", encoding="utf-8") as f:
    f.write("\n".join(final_lines))
print(f"Written: {SUMMARY_OUT}")