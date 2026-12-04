#!/usr/bin/env python3
import json
import csv
from collections import Counter

# Load data
with open('cloudinary_historical_matches_v3.json', encoding='utf-8') as f:
    v3_data = json.load(f)

with open('cloudinary_historical_validation_v4.json', encoding='utf-8') as f:
    v4_data = json.load(f)

with open('cloudinary_recovery_candidates_v5.json', encoding='utf-8') as f:
    v5_candidates = json.load(f)

# ============ 1. DIVERGÊNCIA 111 vs 117 ============
v4_direct = [r for r in v4_data if r.get('tier_evidencia') == 'Diretamente (backup + inventário)']
v4_direct_ids = set(r['id_variacao'] for r in v4_direct)
v5_direct_ids = set(int(c['variation_id']) for c in v5_candidates if 'evidência direta' in c['grau_confianca'])
v4_only = v4_direct_ids - v5_direct_ids
v5_only = v5_direct_ids - v4_direct_ids
both = v4_direct_ids & v5_direct_ids
v5_direct = [c for c in v5_candidates if 'evidência direta' in c['grau_confianca']]

divergence_pairs = []
for vid in sorted(both):
    v4_rec = [r for r in v4_direct if r['id_variacao'] == vid][0]
    v5_rec = [c for c in v5_direct if int(c['variation_id']) == vid][0]
    divergence_pairs.append({
        'id_variacao': vid,
        'origem': v4_rec.get('origem', ''),
        'classificacao_v3': v4_rec.get('classificacao_v3', ''),
        'public_id': v4_rec.get('public_id', ''),
        'classificacao_v4': 'Diretamente (backup + inventário)',
        'classificacao_v5': 'Alta (evidência direta)',
        'motivo_mudanca': 'Correção de lógica de classificação'
    })

for vid in sorted(v5_only):
    v3_rec = [r for r in v3_data if r['id_variacao'] == vid][0]
    divergence_pairs.append({
        'id_variacao': vid,
        'origem': v3_rec.get('origem', ''),
        'classificacao_v3': v3_rec.get('classificacao_v3', ''),
        'public_id': v3_rec.get('public_id', ''),
        'classificacao_v4': 'N/A (não classificado)',
        'classificacao_v5': 'Alta (evidência direta)',
        'motivo_mudanca': 'Inclusão por evidência de backup + public_id no inventário'
    })

# ============ 2. AUDITORIA HISTÓRICA ============
historical = [r for r in v3_data if r['classificacao_v3'] == 'HISTÓRICA']
unique_hist_ids = set(r['id_variacao'] for r in historical)
backup_ex = [r for r in historical if r.get('origem') == 'backup_exercicios.json']
backup_var = [r for r in historical if r.get('origem') == 'backup_variacoes.json']
audit = [r for r in historical if r.get('origem') == 'audit_gifs_orfaos.csv']
has_local = [r for r in historical if r.get('caminho_local')]
hist_backup_local = [r for r in historical if r.get('origem') in ['backup_exercicios.json', 'backup_variacoes.json'] and r.get('caminho_local')]

# ============ 3. CANDIDATOS V5 ============
cats = {
    'Evidência direta e vínculo demonstrado': 0,
    'Existência no inventário sem vínculo demonstrado': 0,
    'Public_id compartilhado': 0,
    'Outros': 0
}
for c in v5_candidates:
    if 'evidência direta' in c['grau_confianca']:
        cats['Evidência direta e vínculo demonstrado'] += 1
    elif 'compartilhado' in c['grau_confianca']:
        cats['Public_id compartilhado'] += 1
    elif 'sem vínculo' in c['grau_confianca']:
        cats['Existência no inventário sem vínculo demonstrado'] += 1
    else:
        cats['Outros'] += 1

# ============ 4. 26 IDS DUPLICADOS ============
id_counts = Counter(r['id_variacao'] for r in v3_data)
duplicated_ids = {vid: count for vid, count in id_counts.items() if count > 1}

# ============ 5. AGACHAMENTO HACK ============
agachamento_records = [r for r in v3_data if r.get('id_variacao') in [21, 113, 829, 210, 387]]

# ============ BUILD V6 ============
v6_records = []

# Section 1: Divergência 111 vs 117
for rec in divergence_pairs:
    v6_records.append({
        'tipo': 'divergencia_111_117',
        'id_variacao': rec['id_variacao'],
        'origem': rec['origem'],
        'public_id': rec['public_id'],
        'classificacao_v4': rec['classificacao_v4'],
        'classificacao_v5': rec['classificacao_v5'],
        'motivo_mudanca': rec['motivo_mudanca']
    })

# Section 2: Históricos
for r in historical:
    v6_records.append({
        'tipo': 'historico',
        'id_variacao': r['id_variacao'],
        'origem': r.get('origem', ''),
        'caminho_local': r.get('caminho_local', ''),
        'public_id': r.get('public_id', ''),
        'presenca_backup': r.get('origem') in ['backup_exercicios.json', 'backup_variacoes.json'],
        'presenca_local': bool(r.get('caminho_local')),
        'presenca_audit': r.get('origem') == 'audit_gifs_orfaos.csv',
        'unico': r['id_variacao'] in unique_hist_ids
    })

# Section 3: Candidatos V5
for c in v5_candidates:
    v6_records.append({
        'tipo': 'candidato',
        'variation_id': c['variation_id'],
        'exercicio': c['exercicio'],
        'variacao': c['variacao'],
        'public_id': c['public_id'],
        'origem_evidencia': c['origem_evidencia'],
        'grau_confianca': c['grau_confianca'],
        'justificativa': c['justificativa'],
        'necessidade_revisao_manual': c['necessidade_revisao_manual']
    })

# Section 4: 26 IDs duplicados
for vid in sorted(duplicated_ids.keys()):
    records = [r for r in v3_data if r['id_variacao'] == vid]
    exercises = set(r.get('id_exercicio') for r in records)
    paths = set(r.get('caminho_local') for r in records)
    origens = set(r.get('origem') for r in records)
    nome = records[0].get('nome_variacao', '')
    v6_records.append({
        'tipo': 'duplicado',
        'id_variacao': vid,
        'quantidade_ocorrencias': duplicated_ids[vid],
        'nome_variacao': nome,
        'exercicio': list(exercises)[0] if len(exercises) == 1 else list(exercises),
        'caminhos': list(paths),
        'origens': list(origens),
        'justificativa': 'Duplicata de backup files' if len(origens) >= 2 else 'Duplicata de audit'
    })

# Section 5: Agachamento Hack
for r in agachamento_records:
    v6_records.append({
        'tipo': 'agachamento_hack',
        'id_variacao': r['id_variacao'],
        'nome': r.get('nome_variacao', ''),
        'caminho': r.get('caminho_local', ''),
        'public_id': r.get('public_id', ''),
        'obs': 'Caso especial' if r['id_variacao'] == 387 else 'Registro atual'
    })

# Save V6 JSON
with open('cloudinary_recovery_audit_v6.json', 'w', encoding='utf-8') as f:
    json.dump(v6_records, f, ensure_ascii=False, indent=2)

# Save V6 CSV
all_keys = set()
for rec in v6_records:
    all_keys.update(rec.keys())
fieldnames = sorted(all_keys)

with open('cloudinary_recovery_audit_v6.csv', 'w', encoding='utf-8', newline='') as f:
    writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction='ignore')
    writer.writeheader()
    for rec in v6_records:
        writer.writerow(rec)

print('V6 written successfully')
print(f'Total records: {len(v6_records)}')
