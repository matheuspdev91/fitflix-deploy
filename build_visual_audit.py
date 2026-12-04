import json
import csv
import re
import sqlite3
from collections import Counter

# Load V9 and inventory
with open('cloudinary_recovery_verified_117_v9.json', encoding='utf-8') as f:
    v9 = json.load(f)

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

# Build current variations index
current_variations = {}
for v in variations:
    vid = v[0]
    current_variations[vid] = {
        'id': vid,
        'nome': v[1],
        'exercicio_id': v[2],
        'exercicio_nome': v[3],
        'grupo_muscular_id': v[4]
    }

# Get muscle groups
cursor.execute("SELECT id, nome FROM core_grupomuscular ORDER BY id")
groups = {row[0]: row[1] for row in cursor.fetchall()}

# Build exercise lookup
cursor.execute("SELECT id, nome FROM core_videoexercicio")
exercises = {row[0]: row[1] for row in cursor.fetchall()}

conn.close()

# Normalize function
def normalize(text):
    if text is None:
        return ''
    text = str(text).lower().strip()
    text = re.sub(r'[^a-z0-9s]', '', text)
    text = re.sub(r' ', ' ', text)
    return text.strip()

# Build the contextual mapping for all 117 records
reconciliation = []

for r in v9:
    rvid = r['variation_id']
    pid = r['public_id']
    rnome = r['nome_variacao']
    rkey = normalize(rnome)
    r_exercicio = r.get('id_exercicio', '')
    inv = inv_index.get(pid, {})

    # Determine contextual mapping
    context = {
        'variation_id_historico': rvid,
        'public_id': pid,
        'secure_url': inv.get('secure_url', ''),
        'format': inv.get('format', 'N/A'),
        'bytes': inv.get('bytes', 0),
        'created_at': inv.get('created_at', 'N/A'),
        'nome_variacao_historica': rnome,
        'id_exercicio_historico': r_exercicio,
        'equipamento': 'N/A',
        'movimento': 'N/A',
        'posicao_corporal': 'N/A',
        'pegada': 'N/A',
        'inclinacao': 'N/A',
        'unilateralidade': 'N/A',
    }

    # Analyze equipment
    equipment_map = {
        'cabo': 'Cabo',
        'halteres': 'Halteres',
        'barra': 'Barra',
        'maquina': 'Maquina',
        'smith': 'Smith',
        'anel': 'Anilha',
        'polia': 'Polia',
        'crossover': 'Crossover',
        'kettlebell': 'Kettlebell'
    }
    for word in rkey.split():
        if word in equipment_map:
            context['equipamento'] = equipment_map[word]

    # Analyze movement
    movement_map = {
        'supino': 'Supino',
        'flexao': 'Flexão de braço',
        'agachamento': 'Agachamento',
        'afundo': 'Afundo',
        'rosca': 'Rosca',
        'remada': 'Remada',
        'puxada': 'Puxada',
        'levantamento': 'Levantamento Terra',
        'stiff': 'Stiff',
        'wall sit': 'Wall Sit',
        'desenvolvimento': 'Desenvolvimento de ombro'
    }
    for word, movement in movement_map.items():
        if word in rkey:
            context['movimento'] = movement
            break

    # Analyze body position
    position_map = {
        'inclinado': 'Inclinado',
        'invertida': 'Invertida',
        'sentado': 'Sentado',
        'deitado': 'Deitado',
        'desalinhado': 'Desalinho',
        'unilateral': 'Unilateral',
        'bilateral': 'Bilateral'
    }
    for word, position in position_map.items():
        if word in rkey:
            context['posicao_corporal'] = position
            break

    # Analyze grip
    grip_map = {
        'invertida': 'Invertida',
        'pronada': 'Pronada',
        'supinada': 'Supinada',
        'neutral': 'Neutra',
        'fechada': 'Fechada',
        'abranda': 'Abranda'
    }
    for word, grip in grip_map.items():
        if word in rkey:
            context['pegada'] = grip
            break

    # Analyze inclination
    if 'inclinado' in rkey or 'declinado' in rkey:
        context['inclinacao'] = 'Inclinado/Desalinho'

    # Analyze unilateral
    if 'unilateral' in rkey:
        context['unilateralidade'] = 'Unilateral'
    elif 'bilateral' in rkey:
        context['unilateralidade'] = 'Bilateral'

    reconciliation.append(context)

# Save contextual mapping V1 JSON
with open('cloudinary_contextual_mapping_v1.json', 'w', encoding='utf-8') as f:
    json.dump(reconciliation, f, ensure_ascii=False, indent=2)

# Save contextual mapping V1 CSV
all_keys = set()
for rec in reconciliation:
    all_keys.update(rec.keys())
fieldnames = sorted(all_keys)

with open('cloudinary_contextual_mapping_v1.csv', 'w', encoding='utf-8', newline='') as f:
    writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction='ignore')
    writer.writeheader()
    for rec in reconciliation:
        writer.writerow(rec)

print("Contextual mapping: " + str(len(reconciliation)) + " records written")

# Save visual audit V1 JSON
visual_audit = []
for r in v9:
    pid = r['public_id']
    inv = inv_index.get(pid, {})

    record = {
        'variation_id': r['variation_id'],
        'nome_variacao': r['nome_variacao'],
        'public_id': pid,
        'secure_url': inv.get('secure_url', ''),
        'format': inv.get('format', 'N/A'),
        'bytes': inv.get('bytes', 0),
        'created_at': inv.get('created_at', 'N/A'),
        'metadata_disponivel': 'SIM',
        'inspecao_visual': 'NAO - impossivel no ambiente terminal',
        'classificacao': 'REVISÃO_HUMANA_NECESSÁRIA',
        'justificativa': 'Dados insuficientes - necessário revisao humana para confirmacao'
    }
    visual_audit.append(record)

with open('cloudinary_visual_audit_v1.json', 'w', encoding='utf-8') as f:
    json.dump(visual_audit, f, ensure_ascii=False, indent=2)

# Save visual audit V1 CSV
all_keys = set()
for rec in visual_audit:
    all_keys.update(rec.keys())
fieldnames = sorted(all_keys)

with open('cloudinary_visual_audit_v1.csv', 'w', encoding='utf-8', newline='') as f:
    writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction='ignore')
    writer.writeheader()
    for rec in visual_audit:
        writer.writerow(rec)

print("Visual audit: " + str(len(visual_audit)) + " records written")
print("Files generated successfully")
