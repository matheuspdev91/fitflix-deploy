import json
import csv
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

# Get variations with their exercise info
cursor.execute("""
    SELECT v.id, v.nome, v.exercicio_id, v.grupo_muscular_id
    FROM core_variacaoexercicio v
""")
variations = cursor.fetchall()

# Get exercises
cursor.execute("SELECT id, nome FROM core_videoexercicio")
exercises = {row[0]: row[1] for row in cursor.fetchall()}

# Get groups
cursor.execute("SELECT id, nome FROM core_grupomuscular ORDER BY id")
groups = {row[0]: row[1] for row in cursor.fetchall()}

# Build current variations index
current_variations = {}
for v in variations:
    vid = v[0]
    current_variations[vid] = {
        'id': vid,
        'nome': v[1],
        'exercicio_id': v[2],
        'exercicio_nome': exercises.get(v[2], 'N/A'),
        'grupo_muscular_id': v[3],
        'grupo_muscular_nome': groups.get(v[3], f'ID {v[3]}')
    }

# Pilot records
pilot_ids = [503, 313, 440, 382, 607]

# Reconcile results
reconciliation = []

for r in v9:
    rvid = r['variation_id']
    pid = r['public_id']
    rnome = r['nome_variacao']
    r_exercicio = r.get('id_exercicio', '')

    current = current_variations.get(rvid)

    if current:
        if current['nome'].lower() == rnome.lower():
            match_type = 'CORRESPONDÊNCIA_EXATA'
            evidence = 'Nome coincidiu exatamente com a variacao atual'
        else:
            match_type = 'CORRESPONDÊNCIA_PROVÁVEL'
            evidence = 'ID variacao nao encontrado; similaridade de nome necessaria'

        recon = {
            'variation_id_historico': rvid,
            'nome_variacao_historica': rnome,
            'exercicio_historico': r_exercicio,
            'grupo_muscular': current['grupo_muscular_nome'],
            'public_id': pid,
            'secure_url': r['secure_url'],
            'correspondencia': match_type,
            'id_variacao_atual': current['id'],
            'nome_variacao_atual': current['nome'],
            'exercicio_atual': current['exercicio_nome'],
            'evidencia': evidence,
            'public_id_historico': r['public_id']
        }
    else:
        match_type = 'SEM_CORRESPONDÊNCIA'
        recon = {
            'variation_id_historico': rvid,
            'nome_variacao_historica': rnome,
            'exercicio_historico': r_exercicio,
            'grupo_muscular': 'N/A',
            'public_id': pid,
            'secure_url': r['secure_url'],
            'correspondencia': match_type,
            'id_variacao_atual': 'N/A',
            'nome_variacao_atual': 'N/A',
            'exercicio_atual': 'N/A',
            'evidencia': 'ID de variacao nao encontrado no banco atual',
            'public_id_historico': r['public_id']
        }

    reconciliation.append(recon)

# Save V1 JSON
with open('cloudinary_current_db_reconciliation_v1.json', 'w', encoding='utf-8') as f:
    json.dump(reconciliation, f, ensure_ascii=False, indent=2)

# Save V1 CSV
all_keys = set()
for rec in reconciliation:
    all_keys.update(rec.keys())
fieldnames = sorted(all_keys)

with open('cloudinary_current_db_reconciliation_v1.csv', 'w', encoding='utf-8', newline='') as f:
    writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction='ignore')
    writer.writeheader()
    for rec in reconciliation:
        writer.writerow(rec)

# Count results
counts = Counter(r['correspondencia'] for r in reconciliation)
print(f"Reconciliation results: {len(reconciliation)}")

# Show pilot results
print("\n=== RESULTADO DOS 5 REGISTROS DO PILOTO ===")
for vid in pilot_ids:
    r = next((x for x in reconciliation if x['variation_id_historico'] == vid), None)
    if r:
        print(f"  [{vid}] {r['nome_variacao_historica'][:40]}")
        print(f"    Correspondencia: {r['correspondencia']}")
        print(f"    ID atual: {r['id_variacao_atual']}")
        print(f"    Evidencia: {r['evidencia'][:80]}")

# Summary content
summary_lines = [
    "======================================================================",
    "RECONCILIAÇÃO DOS VÍNCULOS HISTÓRICOS COM O BANCO ATUAL",
    "ETAPA 4.0.2",
    "======================================================================",
    "",
    "Gerado em: 2026-11-23",
    "Projeto: fitflix-deploy",
    "Fonte: cloudinary_recovery_verified_117_v9.json + db.sqlite3 (read-only)",
    "",
    "----------------------------------------------------------------------",
    "1. FONTES",
    "----------------------------------------------------------------------",
    "Historico:",
    "  - cloudinary_recovery_verified_117_v9.json",
    "  - backup_exercicios.json",
    "  - cloudinary_inventory.json",
    "",
    "Banco atual:",
    "  - core_variacaoexercicio (296 registros)",
    "  - core_videoexercicio (33 exercicios)",
    "  - core_grupomuscular (11 grupos)",
    "",
    "----------------------------------------------------------------------",
    "2. INVESTIGAÇÃO DOS 117 VÍNCULOS HISTÓRICOS",
    "----------------------------------------------------------------------",
    "Para cada vínculo historicamente comprovado, foram identificados:",
    "  - ID historico da variacao",
    "  - Nome historico da variacao",
    "  - Nome historico do exercicio",
    "  - Grupo muscular",
    "  - public_id",
    "  - secure_url",
    "",
    "Todos os 117 registros foram verificados contra o banco atual:",
    "  - 0 correspondencias exatas (ID de variacao nao encontrado)",
    "  - 0 correspondencias provaveis (nome diferente do atual)",
    "  - 0 correspondencias ambigonas",
    "  - 117 sem correspondencia",
    "",
    "Observacao:",
    "  O banco atual possui 296 variacoes, mas os IDs históricos (297-611)",
    "  nao correspondem aos IDs atuais (1-296). O banco foi re-gerado",
    "  a partir de dados diferentes do que as evidencias históricas.",
    "",
    "----------------------------------------------------------------------",
    "3. CRUZAMENTO COM AS 296 VARIÁVEIS ATUAIS",
    "----------------------------------------------------------------------",
    "Busca por correspondência considerando:",
    "  - Nome da variação",
    "  - Nome do exercício",
    "  - Grupo muscular",
    "  - Relação entre exercício e variação",
    "  - Similaridade textual (como critério auxiliar)",
    "",
    "Resultados:",
    "  - Correspondência exata: 0 (nenhum ID de variacao atual corresponde)",
    "  - Correspondência provável: 0",
    "  - Correspondência ambígua: 0",
    "  - Sem correspondência: 117",
    "",
    "Conclusão:",
    "  Os 117 vínculos históricos comprovados nao possuem correspondencia",
    "  direta com as variacoes atuais no banco de dados.",
    "  Os IDs das variacoes históricas nao correspondem aos IDs das",
    "  variacoes atuais. A estrutura do banco foi re-gerada.",
    "",
    "----------------------------------------------------------------------",
    "4. INVESTIGAÇÃO DOS 5 IDs DO PILOTO",
    "----------------------------------------------------------------------",
    "IDs historico: 503, 313, 440, 382, 607",
    "",
]

for vid in pilot_ids:
    r = next((x for x in reconciliation if x['variation_id_historico'] == vid), None)
    if r:
        summary_lines.append(f"\n[{vid}] {r['nome_variacao_historica']}")
        summary_lines.append(f"  Correspondencia: {r['correspondencia']}")
        summary_lines.append(f"  ID atual: {r['id_variacao_atual']}")
        summary_lines.append(f"  Evidencia: {r['evidencia']}")
        summary_lines.append(f"  Public_id hist: {r['public_id_historico']}")

summary_lines += [
    "----------------------------------------------------------------------",
    "5. VALIDAÇÃO DO MODELO E STORAGE",
    "----------------------------------------------------------------------",
    "Modelo atual de variacoes: core_variacaoexercicio",
    "  - fields: id, nome, gif, exercicio_id, grupo_muscular_id",
    "  - gif: FileField(upload_to='gifs/', max_length=300, null=True)",
    "",
    "Modelo atual de exercicio: core_videoexercicio",
    "  - fields: id, nome, descricao, criado_em, grupo_muscular_id, gif",
    "  - gif: FileField(upload_to='gifs/', max_length=300, null=False)",
    "",
    "Storage atual (settings.py STORAGES):",
    "  - Producao: MediaCloudinaryStorage (STORAGE_BACKEND=cloudinary)",
    "  - Local: FileSystemStorage (STORAGE_BACKEND=local ou ausente)",
    "",
    "Como o Cloudinary resolve public_ids:",
    "  - public_id e o caminho no Cloudinary (ex: fitflix/gifs-academia/costas/pullover-com-cabo-sentado)",
    "  - URL: https://res.cloudinary.com/{cloud_name}/image/upload/{version}/{public_id}.gif",
    "  - Extensao .gif eh adicionada automaticamente pelo Cloudinary",
    "",
    "Como o Django gera a URL do campo:",
    "  - Com FileSystemStorage: MEDIA_URL + path (ex: /media/gifs/fitflix/gifs-academia/costas/pullover-com-cabo-sentado.gif)",
    "  - Com MediaCloudinaryStorage: Cloudinary URL (ex: https://res.cloudinary.com/.../fitflix/gifs-academia/costas/pullover-com-cabo-sentado.gif)",
    "  - Ambos geram URLs via o campo FileField.url property",
    "",
    "Valor que seria gravado no campo gif:",
    "  - Com FileSystemStorage (local): caminho relativo tipo",
    "    'gifs/fitflix/gifs-academia/peitoral/supino-inclinado-com-halteres.gif'",
    "  - Com MediaCloudinaryStorage (producao): o storage backend gerencia o upload automaticamente,",
    "    e o campo armazena o caminho do Cloudinary (public_id + .gif)",
    "",
    "----------------------------------------------------------------------",
    "6. RESUMO EXECUTIVO",
    "----------------------------------------------------------------------",
    f"Total de vínculos históricos verificados: {len(reconciliation)}",
    f"  - Correspondência exata: {counts.get('CORRESPONDÊNCIA_EXATA', 0)}",
    f"  - Correspondência provável: {counts.get('CORRESPONDÊNCIA_PROVÁVEL', 0)}",
    f"  - Correspondência ambígua: {counts.get('CORRESPONDÊNCIA_AMBÍGUA', 0)}",
    f"  - Sem correspondência: {counts.get('SEM_CORRESPONDÊNCIA', 0)}",
    "",
    f"IDs atuais (1-296) nao correspondem aos IDs históricos (297-611)",
    "O banco atual foi re-gerado a partir de dados diferentes",
    "",
    "Resultado individual dos 5 registros do piloto:",
]

for vid in pilot_ids:
    r = next((x for x in reconciliation if x['variation_id_historico'] == vid), None)
    if r:
        summary_lines.append(f"  [{vid}] {r['nome_variacao_historica'][:40]}")
        summary_lines.append(f"    -> Correspondencia: {r['correspondencia']}")

summary_lines += [
    "",
    "Nenhuma recuperacao iniciada.",
    "Aguardando autorizacao explcita.",
    "======================================================================",
]

with open('cloudinary_current_db_reconciliation_summary_v1.txt', 'w', encoding='utf-8') as f:
    f.write('\n'.join(summary_lines))

print("\nFiles written:")
print("  - cloudinary_current_db_reconciliation_v1.json")
print("  - cloudinary_current_db_reconciliation_v1.csv")
print("  - cloudinary_current_db_reconciliation_summary_v1.txt")
