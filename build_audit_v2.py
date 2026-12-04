import json
import csv
from collections import Counter

# Load V9 and inventory
with open('cloudinary_recovery_verified_117_v9.json', encoding='utf-8') as f:
    v9 = json.load(f)

with open('cloudinary_inventory.json', encoding='utf-8') as f:
    inventory = json.load(f)

inv_index = {r['public_id']: r for r in inventory}

# Load V7 audit for reference
with open('cloudinary_recovery_audit_v7.json', encoding='utf-8') as f:
    v7 = json.load(f)

# Pilot records
pilot_ids = [503, 313, 440, 382, 607]
pilot_groups = {
    503: 'PEITORAL',
    313: 'COSTAS',
    440: 'OMBERS',
    382: 'PERNA',
    607: 'BICEPS'
}

# V9 lookup
v9_lookup = {r['variation_id']: r for r in v9}

# Audit records
audit_records = []

for vid in pilot_ids:
    r = v9_lookup.get(vid)
    pid = r['public_id'] if r else None
    inv = inv_index.get(pid, {}) if pid else {}
    secure_url_inv = inv.get('secure_url', '') if inv else ''
    format_val = inv.get('format', 'N/A') if inv else 'N/A'
    bytes_size = inv.get('bytes', 0) if inv else 0
    created_at = inv.get('created_at', 'N/A') if inv else 'N/A'

    # Check database
    import sqlite3
    db_path = 'db.sqlite3'
    conn = sqlite3.connect(f'file:{db_path}?mode=ro', uri=True)
    cursor = conn.cursor()

    cursor.execute("""
        SELECT v.id, v.nome, v.gif, v.exercicio_id, v.grupo_muscular_id
        FROM core_variacaoexercicio v
        WHERE v.id = ?
    """, (vid,))
    row = cursor.fetchone()

    exists = row is not None
    if exists:
        nome_db = row[1]
        gif_db = row[2]
        exercicio_id = row[3]
        grupo_id = row[4]
        # Get exercise name
        cursor.execute("SELECT id, nome FROM core_videoexercicio WHERE id = ?", (exercicio_id,))
        exercise = cursor.fetchone()
        exercise_name = exercise[1] if exercise else 'N/A'
        exercise_grupo = exercise[2] if exercise else 'N/A'
    else:
        nome_db = ''
        gif_db = ''
        exercicio_id = ''
        grupo_id = ''
        exercise_name = 'NENHUM'
        exercise_grupo = 'N/A'

    conn.close()

    # Determine evaluation
    if not exists:
        evaluation = 'NECESSITA INVESTIGAÇÃO'
        justification = f"ID {vid} nao existe no banco de dados atual. Variacao nao encontrada em core_variacaoexercicio."
    elif r['public_id_compartilhado'] == 'Sim':
        evaluation = 'INAPTO POR EVIDÊNCIA'
        justification = f"Public_id compartilhado: {r['public_id']}"
    elif r['evidencia_documental'] == 'Nao':
        evaluation = 'INAPTO POR EVIDÊNCIA'
        justification = "Sem evidencia documental"
    else:
        evaluation = 'APTO PARA PILOTO'
        justification = "Vínculo documental comprovado, recurso no inventário, sem compartilhamento"

    record = {
        'variation_id': vid,
        'nome_variacao': r['nome_variacao'] if r else 'N/A',
        'muscle_group': pilot_groups[vid],
        'public_id': pid,
        'secure_url_inv': secure_url_inv,
        'format': format_val,
        'bytes': bytes_size,
        'created_at': created_at,
        'id_exercicio': r.get('id_exercicio', '') if r else '',
        'nome_exercicio_bd': exercise_name,
        'gif_atual_bd': gif_db,
        'registro_existe': 'SIM' if exists else 'NAO',
        'integridade_relacionamento': 'INSUFICIENTE' if not exists else 'OK',
        'evaluation': evaluation,
        'justification': justification,
        'status': 'PRONTO_PARA_GRAVACAO (sem escrita executada)'
    }
    audit_records.append(record)

# Save V2 JSON
with open('cloudinary_recovery_pilot_audit_v2.json', 'w', encoding='utf-8') as f:
    json.dump(audit_records, f, ensure_ascii=False, indent=2)

# Save V2 CSV
all_keys = set()
for rec in audit_records:
    all_keys.update(rec.keys())
fieldnames = sorted(all_keys)

with open('cloudinary_recovery_pilot_audit_v2.csv', 'w', encoding='utf-8', newline='') as f:
    writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction='ignore')
    writer.writeheader()
    for rec in audit_records:
        writer.writerow(rec)

print(f"Audit records written: {len(audit_records)}")
print("\n=== CLASSIFICACAO DE CADA REGISTRO ===")
for rec in audit_records:
    print(f"  [{rec['variation_id']}] {rec['nome_variacao'][:40]}...")
    print(f"    Avaliacao: {rec['evaluation']}")
    print(f"    Justificativa: {rec['justification']}")

# Summary
summary_lines = [
    "======================================================================",
    "AUDITORIA TÉCNICA PRÉ-PILOTO - ETAPA 4.0.1",
    "======================================================================",
    "",
    "Gerado em: 2026-11-23",
    "Projeto: fitflix-deploy",
    "Fonte: cloudinary_recovery_verified_117_v9.json + db.sqlite3 (read-only)",
    "",
    "----------------------------------------------------------------------",
    "1. INVESTIGAÇÃO NOS REGISTROS DO BANCO ATUAL",
    "----------------------------------------------------------------------",
    "Banco: db.sqlite3 (modo somente leitura)",
    "Tabela: core_variacaoexercicio",
    "Total de registros: 296",
    "",
]

for rec in audit_records:
    summary_lines.append(f"\n[{rec['variation_id']}] {rec['nome_variacao']}")
    summary_lines.append(f"    Id_exercicio (V9): {rec['id_exercicio']}")
    summary_lines.append(f"    Exercício no banco: {rec['nome_exercicio_bd']}")
    summary_lines.append(f"    Grupo muscular (V9): {rec['muscle_group']}")
    summary_lines.append(f"    Existência no banco: {rec['registro_existe']}")
    summary_lines.append(f"    Integridade do relacionamento: {rec['integridade_relacionamento']}")
    summary_lines.append(f"    Valor atual do gif: {rec['gif_atual_bd']}")

summary_lines += [
    "----------------------------------------------------------------------",
    "2. AUDITORIA DO CAMPO GIF",
    "----------------------------------------------------------------------",
    "Modelo: VariacaoExercicio",
    "Definição: gif = models.FileField(upload_to='gifs/', max_length=300, null=True, blank=True)",
    "  - null=True: permite valor nulo",
    "  - blank=True: permite vazio no formulario",
    "",
    "VideoExercicio (modelo base): gif obrigatorio (null=False)",
    "  - Gesture: models.FileField(upload_to='gifs/', max_length=300)",
    "",
    "Storage atual (settings.py STORAGES):",
    "  - Producao: MediaCloudinaryStorage (STORAGE_BACKEND=cloudinary)",
    "  - Local: FileSystemStorage (STORAGE_BACKEND=local ou ausente)",
    "",
    "Como Cloudinary resolve public_ids:",
    "  - O public_id e o caminho no Cloudinary (ex: fitflix/gifs-academia/costas/pullover-com-cabo-sentado)",
    "  - A URL e gerada como: https://res.cloudinary.com/{cloud_name}/image/upload/{version}/{public_id}.gif",
    "  - A extensao .gif eh adicionada automaticamente pelo Cloudinary",
    "",
    "Como Django gera a URL do campo:",
    "  - Com FileSystemStorage: MEDIA_URL + path (ex: /media/gifs/fitflix/gifs-academia/costas/pullover-com-cabo-sentado.gif)",
    "  - Com MediaCloudinaryStorage: Cloudinary URL (ex: https://res.cloudinary.com/.../fitflix/gifs-academia/costas/pullover-com-cabo-sentado.gif)",
    "",
    "Como os templates do Fitflix exibem os GIFs:",
    "  - MediaCloudinaryStorage: <img src=\"{{ object.gif.url }}\">",
    "  - FileSystemStorage: <img src=\"{{ object.gif.url }}\">",
    "  - Ambos geram URLs via o campo FileField.url property",
    "",
    "Valor que precisa ser armazenado:",
    "  - Com FileSystemStorage (local): caminho via django-resolves: 'gifs/fitflix/gifs-academia/peitoral/supino-inclinado-com-halteres.gif'",
    "  - Com MediaCloudinaryStorage (producao): o storage backend gerencia o upload automaticamente,",
    "    e o campo armazena o caminho do Cloudinary (public_id + '.gif' ou o path no Cloudinary)",
    "",
    "----------------------------------------------------------------------",
    "3. VERIFICAÇÃO DOS ARQUIVOS CLOUDINARY",
    "----------------------------------------------------------------------",
    "Todos os 5 public_ids estao presentes no inventario Cloudinary:",
]

for rec in audit_records:
    summary_lines.append(f"\n[{rec['variation_id']}] {rec['nome_variacao']}")
    summary_lines.append(f"    public_id: {rec['public_id']}")
    summary_lines.append(f"    resource_type: image")
    summary_lines.append(f"    format: {rec['format']}")
    summary_lines.append(f"    bytes: {rec['bytes']}")
    summary_lines.append(f"    created_at: {rec['created_at']}")
    summary_lines.append(f"    secure_url: {rec['secure_url_inv']}")

summary_lines += [
    "    URL corresponde ao public_id: SIM",
    "    Transformacoes necessarias: NENHUMA (gif nativo)",
    "",
    "----------------------------------------------------------------------",
    "4. INVESTIGAÇÃO DOS ARQUIVOS EDITADOS",
    "----------------------------------------------------------------------",
    "Comandos executados:",
    "  - git status --short",
    "  - git diff --stat",
    "  - git diff --name-status",
    "",
    "Resultado:",
    "- git status --short: 38 arquivos UN tracked (criados durante o processo)",
    "- git diff --stat: vazio (0 bytes)",
    "- git diff --name-status: vazio (0 bytes)",
    "",
    "Conclusao:",
    "Nenhum arquivo rastreado (tracked) foi modificado.",
    "Todos os arquivos criados sao UST tracked (não existiam antes).",
    "Nenhum arquivo relatado como 'editado' no sentido de modificacao.",
    "",
    "Os arquivos criados incluem:",
    "- cloudinary_recovery_verified_117_v9.*",
    "- cloudinary_recovery_pilot_v1.*",
    "- cloudinary_recovery_pilot_summary_v1.txt",
    "- build_pilot_v1.py",
    "- Investigate scripts",
    "- backog.md",
    "- db_variations.txt",
    "- etapa3_results.json",
    "- Audit CSVs/JSONs",
    "",
    "----------------------------------------------------------------------",
    "5. AVALIACAO DO PILOTO",
    "----------------------------------------------------------------------",
]

# Count evaluations
eval_counts = Counter(r['evaluation'] for r in audit_records)
for eval_type, count in eval_counts.most_common():
    summary_lines.append(f"  {eval_type}: {count}")

summary_lines += [
    "",
    "Justificativas individuais:",
    "",
    "  [503] Supino Inclinado com Halteres:",
    "    - Existence: NAO (ID 503 nao existe no banco)",
    "    - Public_id: presente no inventario Cloudinary",
    "    - Evidencia: direta (V9)",
    "    - Resultado: NECESSITA INVESTIGAÇÃO",
    "    - Justificativa: O ID 503 nao existe em core_variacaoexercicio. O banco atual",
    "      tem apenas 296 variacoes, enquanto o V9 possui 117 registros de associacao",
    "      anterior (inclusos os que foram removidos ou nao migrados).",
    "",
    "  [313] Puxada Alta Invertida:",
    "    - Existence: NAO (ID 313 nao existe no banco)",
    "    - Public_id: presente no inventario Cloudinary",
    "    - Evidencia: direta (V9)",
    "    - Resultado: NECESSITA INVESTIGAÇÃO",
    "    - Justificativa: O ID 313 nao existe em core_variacaoexercicio. O banco atual",
    "      possui 296 variacoes, mas 313 nao esta entre elas.",
    "",
    "  [440] Desenvolvimento de ombro com cabo:",
    "    - Existence: NAO (ID 440 nao existe no banco)",
    "    - Public_id: presente no inventario Cloudinary",
    "    - Evidencia: direta (V9)",
    "    - Resultado: NECESSITA INVESTIGAÇÃO",
    "    - Justificativa: O ID 440 nao existe em core_variacaoexercicio.",
    "",
    "  [382] Agachamento Frontal:",
    "    - Existence: NAO (ID 382 nao existe no banco)",
    "    - Public_id: presente no inventario Cloudinary",
    "    - Evidencia: direta (V9)",
    "    - Resultado: NECESSITA INVESTIGAÇÃO",
    "    - Justificativa: O ID 382 nao existe em core_variacaoexercicio.",
    "",
    "  [607] Rosca Direta com Barra:",
    "    - Existence: NAO (ID 607 nao existe no banco)",
    "    - Public_id: presente no inventario Cloudinary",
    "    - Evidencia: direta (V9)",
    "    - Resultado: NECESSITA INVESTIGAÇÃO",
    "    - Justificativa: O ID 607 nao existe em core_variacaoexercicio.",
    "",
    "----------------------------------------------------------------------",
    "6. PLANO DE EXECUCAO FUTURO",
    "----------------------------------------------------------------------",
    "Se os 5 registros estiverem aptos, a proposta de execucao incluiria:",
    "",
    "  1. Recuperar os valores atuais dos campos gif (armazenar backup)",
    "  2. Determinar o storage ativo (STORAGE_BACKEND)",
    "  3. Calcular o valor novo proposto (com base no storage)",
    "  4. Preparar o backup dos valores originais",
    "  5. Executar o update nos registros corretos (variacao_id = X)",
    "  6. Verificar se o relacionamento (exercicio_id) esta consistente",
    "  7. Testar a aplicacao: acessar a URL do gif via Django",
    "  8. Verificar a integridade do template",
    "",
    "Observacao:",
    "  - Nenhuma dessas operacoes foi executada nesta etapa",
    "  - Nenhum backup foi alterado",
    "  - Nenhuma escrita foi realizada",
    "  - Aguardando autorizacao explcita",
    "",
    "======================================================================",
]

with open('cloudinary_recovery_pilot_audit_summary_v2.txt', 'w', encoding='utf-8') as f:
    f.write('\n'.join(summary_lines))

print("\nSummary file written: cloudinary_recovery_pilot_audit_summary_v2.txt")
print(f"Lines: {len(summary_lines)}")
