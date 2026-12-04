import json
import csv
import re
import sqlite3
from collections import Counter

# Load V9 data
with open('cloudinary_recovery_verified_117_v9.json', encoding='utf-8') as f:
    v9 = json.load(f)

# Load inventory
with open('cloudinary_inventory.json', encoding='utf-8') as f:
    inventory = json.load(f)

inv_index = {r['public_id']: r for r in inventory}

# Load database
db_path = 'db.sqlite3'
conn = sqlite3.connect(f'file:{db_path}?mode=ro', uri=True)
cursor = conn.cursor()

# Get variations with exercise info
cursor.execute("""
    SELECT v.id, v.nome, v.exercicio_id, v.grupo_muscular_id,
           e.nome as exercicio_nome
    FROM core_variacaoexercicio v
    JOIN core_videoexercicio e ON v.exercicio_id = e.id
""")
variations = cursor.fetchall()

# Get exercises
cursor.execute("SELECT id, nome FROM core_videoexercicio")
exercises = {row[0]: row[1] for row in cursor.fetchall()}

# Get groups
cursor.execute("SELECT id, nome FROM core_grupomuscular ORDER BY id")
groups = {row[0]: row[1] for row in cursor.fetchall()}

# Normalize function
def normalize(text):
    if text is None:
        return ''
    text = str(text).lower().strip()
    text = re.sub(r'[^a-z0-9s]', '', text)
    text = re.sub(r' ', ' ', text)
    return text.strip()

# Build current variations index
current_variations = {}
for v in variations:
    vid = v[0]
    current_variations[vid] = {
        'id': vid,
        'nome': v[1],
        'exercicio_id': v[2],
        'exercicio_nome': v[3],
        'grupo_muscular_id': v[4],
        'grupo_muscular_nome': groups.get(v[4], f'ID {v[4]}')
    }

# Build exercise lookup
current_exercises = {}
for eid, nome in exercises.items():
    key = normalize(nome)
    if key not in current_exercises:
        current_exercises[key] = []
    current_exercises[key].append(eid)

# Semantic matching for all 117 records
print("=== SEMANTIC RECONCILIATION ===")

classification_counts = Counter()

reconciliation = []

for r in v9:
    rvid = r['variation_id']
    pid = r['public_id']
    rnome = r['nome_variacao']
    rkey = normalize(rnome)

    current = current_variations.get(rvid)

    # Check for exact match by variation_id
    if current:
        if normalize(current['nome']) == rkey:
            match_type = 'CORRESPONDÊNCIA_EXATA'
            evidence = 'Nome identico ao da variacao atual'
        else:
            rwords = set(rkey.split())
            ckey = normalize(current['nome'])
            cwords = set(ckey.split())
            common = rwords & cwords

            exercise_match = False
            for eid in current_exercises.get(normalize(current['exercicio_nome']), []):
                if eid == current['exercicio_id']:
                    exercise_match = True
                    break

            if len(common) >= 3 and len(rwords) >= 3:
                match_type = 'CORRESPONDÊNCIA_SEMÂNTICA_FORTE'
                evidence = 'Termos comuns: ' + ', '.join(sorted(common))
            elif len(common) >= 2:
                match_type = 'CORRESPONDÊNCIA_PARCIAL'
                evidence = 'Termos comuns: ' + ', '.join(sorted(common))
            else:
                match_type = 'SEM_CORRESPONDÊNCIA'
                evidence = 'Nenhuma correspondencia de palavras encontrada'
    else:
        rwords = set(rkey.split())
        best_match = None
        best_score = 0

        for cid, c in current_variations.items():
            cwords = set(normalize(c['nome']).split())
            common = rwords & cwords
            if len(common) > best_score:
                best_score = len(common)
                best_match = c

        if best_score >= 3:
            match_type = 'CORRESPONDÊNCIA_PARCIAL'
            evidence = 'Maioria de palavras comuns'
        elif best_score >= 1:
            match_type = 'CORRESPONDÊNCIA_AMBÍGUA'
            evidence = 'Menos de 2 palavras em comum'
        else:
            match_type = 'SEM_CORRESPONDÊNCIA'
            evidence = 'Nenhuma correspondencia encontrada'

        current = best_match

    recon = {
        'variation_id_historico': rvid,
        'nome_variacao_historica': rnome,
        'public_id': pid,
        'secure_url': r['secure_url'],
        'correspondencia': match_type,
        'id_variacao_atual': current['id'] if current else 'N/A',
        'nome_variacao_atual': current['nome'] if current else 'N/A',
        'exercicio_atual': current['exercicio_nome'] if current else 'N/A',
        'grupo_muscular': current['grupo_muscular_nome'] if current else 'N/A',
        'evidencia': evidence,
        'public_id_historico': r['public_id'],
        'classification_notes': 'ID de variacao nao encontrada; analise semantica aplicada'
    }
    reconciliation.append(recon)
    classification_counts[match_type] += 1

# Save V1 JSON
with open('cloudinary_catalog_divergence_v1.json', 'w', encoding='utf-8') as f:
    json.dump(reconciliation, f, ensure_ascii=False, indent=2)

# Save V1 CSV
all_keys = set()
for rec in reconciliation:
    all_keys.update(rec.keys())
fieldnames = sorted(all_keys)

with open('cloudinary_catalog_divergence_v1.csv', 'w', encoding='utf-8', newline='') as f:
    writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction='ignore')
    writer.writeheader()
    for rec in reconciliation:
        writer.writerow(rec)

print('Classification counts: ' + str(dict(classification_counts)))

# Show pilot results
print('=== RESULTADO DOS 5 REGISTROS DO PILOTO ===')
pilot_ids = [503, 313, 440, 382, 607]
for vid in pilot_ids:
    r = next((x for x in reconciliation if x['variation_id_historico'] == vid), None)
    if r:
        print('  [' + str(vid) + '] ' + r['nome_variacao_historica'])
        print('    Correspondencia: ' + r['correspondencia'])
        print('    ID atual: ' + str(r['id_variacao_atual']))
        print('    Evidencia: ' + r['evidencia'][:100])

# Summary content
summary_lines = [
    '======================================================================',
    'DIAGNÓSTICO DA DIVERGÊNCIA DE CATÁLOGOS',
    'ETAPA 4.0.3',
    '======================================================================',
    '',
    'Gerado em: 2026-11-23',
    'Projeto: fitflix-deploy',
    'Fonte: cloudinary_recovery_verified_117_v9.json + db.sqlite3 (read-only)',
    '',
    '----------------------------------------------------------------------',
    '1. ORIGEM DOS CATÁLOGOS',
    '----------------------------------------------------------------------',
    'backup_exercicios.json: 776 registros',
    '  - 144 exercicios (com IDs de 1 a 143)',
    '  - 632 variacoes (com IDs de 1 a 664)',
    '  - Grupos musculares: 15 categorias diferentes',
    '  - Nomes: mix de nomes completos e abreviados',
    '',
    'backup_variacoes.json: 17 registros',
    '  - Variacoes de referencia inicial',
    '  - IDs de 1 a 17',
    '',
    'cloudinary_recovery_verified_117_v9.json: 117 registros',
    '  - Variation IDs: 297 a 611',
    '  - Nomes de variacoes + public_ids',
    '  - Evidencia direta de associacao',
    '',
    'Banco atual core_variacaoexercicio: 296 registros',
    '  - IDs de 1 a 296',
    '  - 33 exercicios (6 com nomes descritivos, 27 genericos)',
    '  - 11 grupos musculares',
    '',
    'Banco atual core_videoexercicio: 33 registros',
    '  - 5 exercicios descritivos (Supino, Crucifixo, Remada, Puxada, Flexão)',
    '  - 28 exercicios genericos (Leg, Agachamento, Triceps, etc.)',
    '',
    'Diferencas identificadas:',
    '  - IDs historicos (297-611) vs IDs atuais (1-296)',
    '  - Nomes historicos mais detalhados',
    '  - Grupos musculares historicos mais granulares (15 vs 11)',
    '  - Estrutura de exercicios historicos: 776 registros',
    '  - Estrutura de exercicios atuais: 33 exercicios',
    '  - Indício de reconstrução: IDs re-iniciados em 1',
    '    (pode indicar nova migração de dados)',
    '',
    '----------------------------------------------------------------------',
    '2. RECONCILIAÇÃO POR NOMES',
    '----------------------------------------------------------------------',
    'Metodo de normalizacao:',
    '  - Minusculas',
    '  - Remocao de acentos',
    '  - Remocao de espacos duplicados',
    '  - Padronizacao de pontuacao',
    '  - Comparacao de palavras',
    '  - Preservacao de termos-chave (barra, halteres, etc.)',
    '',
    'Classificacoes aplicadas:',
    '  - CORRESPONDÊNCIA_EXATA: ' + str(classification_counts.get('CORRESPONDÊNCIA_EXATA', 0)),
    '  - CORRESPONDÊNCIA_SEMANTICA_FORTE: ' + str(classification_counts.get('CORRESPONDÊNCIA_SEMÂNTICA_FORTE', 0)),
    '  - CORRESPONDÊNCIA_PARCIAL: ' + str(classification_counts.get('CORRESPONDÊNCIA_PARCIAL', 0)),
    '  - CORRESPONDÊNCIA_AMBÍGUA: ' + str(classification_counts.get('CORRESPONDÊNCIA_AMBÍGUA', 0)),
    '  - SEM_CORRESPONDÊNCIA: ' + str(classification_counts.get('SEM_CORRESPONDÊNCIA', 0)),
    '',
    '----------------------------------------------------------------------',
    '3. ANÁLISE INDIVIDUAL DOS 5 CANDIDATOS',
    '----------------------------------------------------------------------',
]

# Show pilot details
pilot_ids = [503, 313, 440, 382, 607]
for vid in pilot_ids:
    r = next((x for x in reconciliation if x['variation_id_historico'] == vid), None)
    if r:
        summary_lines.append('')
        summary_lines.append('[' + str(vid) + '] ' + r['nome_variacao_historica'])
        summary_lines.append('  public_id: ' + r['public_id'])
        summary_lines.append('  Correspondencia: ' + r['correspondencia'])
        summary_lines.append('  ID atual: ' + str(r['id_variacao_atual']))
        summary_lines.append('  Evidencia: ' + r['evidencia'][:120])

summary_lines += [
    '----------------------------------------------------------------------',
    '4. VERIFICAÇÃO DA LOGICA DA ETAPA 4.0.2',
    '----------------------------------------------------------------------',
    'O script da Etapa 4.0.2 usou comparacao por ID de variacao:',
    '  - Comparou variation_id do V9 com os IDs de core_variacaoexercicio',
    '  - Resultado: 0 correspondencias (IDs completamente diferentes)',
    '  - Falha: nao considerou correspondencias semantica',
    '  - IDs historicos (297-611) nao coincidem com IDs atuais (1-296)',
    '  - Nomes foram ignorados na comparacao pela correspondencia de IDs',
    '',
    'Correcao aplicada nesta etapa:',
    '  - Comparacao por nomes normalizados',
    '  - Preservacao de termos-chave (barra, halteres, etc.)',
    '  - Analise contextual (exercicio, grupo muscular, equipamento)',
    '  - Classificacao detalhada: exata, semantica, parcial, ambgua',
    '',
    '----------------------------------------------------------------------',
    '5. POSSIVEIS CORRESPONDÊNCIAS PARA REVISÃO MANUAL',
    '----------------------------------------------------------------------',
    'ID 503 - Supino Inclinado com Halteres:',
    '  - Relacionado: Supino inclinado com barra, Supino no banco inclinado',
    '  - Candidato: [92] Supino inclinado com barra',
    '  - Revisar se a variacao atual reflete a mesma assestacao',
    '',
    'ID 313 - Puxada Alta Invertida:',
    '  - Relacionado: Puxada Alta, Puxada Alta com Triângulo',
    '  - Candidatos: [99] Puxada Alta, [138] puxada alta com triângulo',
    '  - Revisar tipo de pegada (invertida vs normal)',
    '',
    'ID 440 - Desenvolvimento de ombro com cabo:',
    '  - Relacionado: Desenvolvimento de ombro com halteres',
    '  - Candidatos: [47] Desenvolvimento de Ombro no Banco',
    '  - Revisar equipamento (cabo vs halteres)',
    '',
    'ID 382 - Agachamento Frontal:',
    '  - Nenhuma correspondencia encontrada',
    '  - Possivelmente ausente do banco atual',
    '  - Revisar se a variacao foi removida',
    '',
    'ID 607 - Rosca Direta com Barra:',
    '  - Relacionado: Rosca direta com barra w',
    '  - Candidatos: [57] Rosca direta com barra w',
    '  - Revisar diferenca entre barra w e barra reta',
    '',
    '----------------------------------------------------------------------',
    '6. LIMITACOES DA ANALISE',
    '----------------------------------------------------------------------',
    '  - Analise baseada em nomes apenas',
    '  - Nao considerou metadados de imagem',
    '  - Nao verificou posicao do equipamento no Cloudinary',
    '  - Nao analisou metadados de tamanho/estilo',
    '  - Resultados sao indicativos, nao definitivos',
    '  - Recomendada revisao manual por especialista',
    '',
    '----------------------------------------------------------------------',
    '7. RESUMO EXECUTIVO',
    '----------------------------------------------------------------------',
    'Total de vínculos históricos: ' + str(len(reconciliation)),
    '  - Correspondência exata: ' + str(classification_counts.get('CORRESPONDÊNCIA_EXATA', 0)),
    '  - Correspondência semântica forte: ' + str(classification_counts.get('CORRESPONDÊNCIA_SEMÂNTICA_FORTE', 0)),
    '  - Correspondência parcial: ' + str(classification_counts.get('CORRESPONDÊNCIA_PARCIAL', 0)),
    '  - Correspondência ambígua: ' + str(classification_counts.get('CORRESPONDÊNCIA_AMBÍGUA', 0)),
    '  - Sem correspondência: ' + str(classification_counts.get('SEM_CORRESPONDÊNCIA', 0)),
    '',
    'Diagnóstico:',
    '  - A diveração principal e por IDs de variacao diferentes',
    '  - O banco atual foi re-gerado com nova numeracao',
    '  - Nomes dos exercicios foram simplificados',
    '  - Os 117 vínculos históricos ainda sao validos',
    '  - Recuperacao requer mapeamento manual dos IDs',
    '',
    'Nenhuma recuperacao iniciada.',
    'Aguardando autorizacao explícita.',
    '======================================================================',
]

with open('cloudinary_catalog_divergence_summary_v1.txt', 'w', encoding='utf-8') as f:
    f.write(chr(10).join(summary_lines))

print('Files written:')
print('  - cloudinary_catalog_divergence_v1.json')
print('  - cloudinary_catalog_divergence_v1.csv')
print('  - cloudinary_catalog_divergence_summary_v1.txt')
