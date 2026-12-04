import json
import csv
import re
from collections import Counter

# Load the data files
with open('cloudinary_recovery_verified_117_v9.json', encoding='utf-8') as f:
    v9 = json.load(f)

with open('cloudinary_visual_audit_v1.json', encoding='utf-8') as f:
    visual_audit = json.load(f)

with open('cloudinary_contextual_mapping_v1.json', encoding='utf-8') as f:
    contextual = json.load(f)

with open('cloudinary_inventory.json', encoding='utf-8') as f:
    inventory = json.load(f)

# Load database
db_path = 'db.sqlite3'
conn = None
try:
    import sqlite3
    conn = sqlite3.connect(f'file:{db_path}?mode=ro', uri=True)
    cursor = conn.cursor()

    cursor.execute("""
        SELECT v.id, v.nome, v.exercicio_id, v.grupo_muscular_id,
               e.nome as exercicio_nome, e.descricao
        FROM core_variacaoexercicio v
        JOIN core_videoexercicio e ON v.exercicio_id = e.id
    """)
    variations = cursor.fetchall()

    current_variations = {}
    for v in variations:
        vid = v[0]
        current_variations[vid] = {
            'id': vid,
            'nome': v[1],
            'exercicio_id': v[2],
            'exercicio_nome': v[3],
            'grupo_muscular_id': v[4],
            'descricao': v[5]
        }

    cursor.execute("SELECT id, nome FROM core_videoexercicio")
    exercises = {row[0]: row[1] for row in cursor.fetchall()}

    cursor.execute("SELECT id, nome FROM core_grupomuscular ORDER BY id")
    groups = {row[0]: row[1] for row in cursor.fetchall()}

    conn.close()
except Exception as e:
    print(f"DB error: {e}")
    variations = []
    current_variations = {}
    exercises = {}
    groups = {}

# Normalize function
def normalize(text):
    if text is None:
        return ''
    text = str(text).lower().strip()
    text = re.sub(r'[^a-z0-9s]', '', text)
    text = re.sub(r' ', ' ', text)
    return text.strip()

# Build review preparation data with improved matching
review_prep = []

for v9_record in v9:
    vid_hist = v9_record['variation_id']
    pid = v9_record['public_id']
    rnome = v9_record['nome_variacao']
    rsecure_url = v9_record['secure_url']
    r_arquivo_origem = v9_record.get('arquivo_origem', 'N/A')

    # Find matching visual audit record
    visual_rec = next((r for r in visual_audit if r['variation_id'] == vid_hist), None)

    # Find matching contextual mapping record
    ctx_rec = next((r for r in contextual if r['variation_id_historico'] == vid_hist), None)

    # Look for similar variations by name using flexible matching
    rkey = normalize(rnome)
    rwords = set(rkey.split())
    candidates = []

    for cid, cv in current_variations.items():
        ckey = normalize(cv['nome'])
        cwords = set(ckey.split())
        common = rwords & cwords

        # Score:
        # - 3+ common words = strong
        # - 2 common words = possible
        # - 1 common word + same exercise = weak
        if len(common) >= 3:
            score = 'strong'
        elif len(common) == 2:
            score = 'possible'
        elif len(common) == 1:
            score = 'weak'
        else:
            score = None

        if score:
            candidates.append((score, cv, common))

    # Remove duplicates
    seen = set()
    unique_candidates = []
    for score, cv, common in candidates:
        if cv['id'] not in seen:
            seen.add(cv['id'])
            unique_candidates.append((score, cv, common))

    # Determine review state
    if len(unique_candidates) == 0:
        review_state = 'SEM_EQUIVALENTE'
        candidate_note = 'Nao encontrado'
    elif len(unique_candidates) == 1:
        review_state = 'PENDENTE'
        candidate_note = 'Aguardando revisao humana'
    else:
        review_state = 'CAMINHO_AMBIGUO'
        candidate_note = f'{len(unique_candidates)} candidatos identificados'

    # Sort by score (strong first)
    score_order = {'strong': 0, 'possible': 1, 'weak': 2}
    unique_candidates.sort(key=lambda x: score_order.get(x[0], 99))

    top_candidates = unique_candidates[:5]
    top_ids = [c[1]['id'] for c in top_candidates]
    top_nomes = [c[1]['nome'] for c in top_candidates]
    top_exercicios = [c[1]['exercicio_nome'] for c in top_candidates]
    top_grupos = [groups.get(c[1]['grupo_muscular_id'], f'ID {c[1]["grupo_muscular_id"]}') for c in top_candidates]

    # Get the best common words for the top candidates
    best_common = set()
    if top_candidates:
        best_common = top_candidates[0][2]

    # Determine strong match flag
    has_strong = len(best_common) >= 3

    record = {
        'id_historico': vid_hist,
        'nome_variacao_historica': rnome,
        'public_id': pid,
        'url_gif_historico': rsecure_url,
        'candidato_atual_id': top_ids,
        'candidato_atual_nome': top_nomes,
        'exercicio_pai_atual': top_exercicios,
        'grupo_muscular_atual': top_grupos,
        'equipamento_contextual': ctx_rec.get('equipamento', 'N/A') if ctx_rec else 'N/A',
        'movimento_contextual': ctx_rec.get('movimento', 'N/A') if ctx_rec else 'N/A',
        'pegada_contextual': ctx_rec.get('pegada', 'N/A') if ctx_rec else 'N/A',
        'inspecao_visual': 'NAO_EFETUADA',
        'justificativa_candidatura': candidate_note,
        'estado_revisao': review_state,
        'fonte_evidencia': r_arquivo_origem,
        'metadata_disponivel': 'SIM',
        'correlacao_nome': 'SIM' if best_common else 'NAO'
    }
    review_prep.append(record)

# Save V1 JSON
with open('cloudinary_review_preparation_v1.json', 'w', encoding='utf-8') as f:
    json.dump(review_prep, f, ensure_ascii=False, indent=2)

# Save V1 CSV
all_keys = set()
for rec in review_prep:
    all_keys.update(rec.keys())
fieldnames = sorted(all_keys)

with open('cloudinary_review_preparation_v1.csv', 'w', encoding='utf-8', newline='') as f:
    writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction='ignore')
    writer.writeheader()
    for rec in review_prep:
        writer.writerow(rec)

print(f"Review preparation: {len(review_prep)} records written")

# Show summary
states = Counter(r['estado_revisao'] for r in review_prep)
print(f"\nEstado de revisao:")
for state, count in states.most_common():
    print(f"  {state}: {count}")

# Show samples
print("\n=== AMOSTRAGEM DOS 5 PRIMEIROS REGISTROS ===")
for r in review_prep[:5]:
    print(f"\n[{r['id_historico']}] {r['nome_variacao_historica'][:40]}")
    print(f"  public_id: {r['public_id']}")
    print(f"  estado_revisao: {r['estado_revisao']}")
    print(f"  candidatos: {r['candidato_atual_id']}")
    print(f"  justificativa: {r['justificativa_candidatura']}")

# Check for the 5 pilot IDs
pilot_ids = [503, 313, 440, 382, 607]
print("\n=== 5 CANDIDATOS PILOTO ===")
for vid in pilot_ids:
    r = next((x for x in review_prep if x['id_historico'] == vid), None)
    if r:
        print(f"\n[{vid}] {r['nome_variacao_historica']}")
        print(f"  Estado: {r['estado_revisao']}")
        print(f"  Candidatos: {r['candidato_atual_id']}")
        print(f"  Justificativa: {r['justificativa_candidatura']}")

# Show strong matches
print("\n=== EXEMPLOS COM CANDIDATOS FORTE ===")
count_strong = 0
for r in review_prep:
    if r['candidato_atual_id']:
        cid = r['candidato_atual_id'][0]
        cv = current_variations.get(cid)
        if cv:
            ckey = normalize(cv['nome'])
            rkey = normalize(r['nome_variacao_historica'])
            common = set(rkey.split()) & set(ckey.split())
            if len(common) >= 3:
                print(f"  [{r['id_historico']}] {r['nome_variacao_historica']}")
                print(f"    Candidatos: {r['candidato_atual_id'][:5]}")
                print(f"    Correlacao: {sorted(common)}")
                count_strong += 1
                if count_strong >= 15:
                    break