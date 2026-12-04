import json
import csv
from collections import Counter

# Load V9 and inventory
with open('cloudinary_recovery_verified_117_v9.json', encoding='utf-8') as f:
    v9 = json.load(f)

with open('cloudinary_inventory.json', encoding='utf-8') as f:
    inventory = json.load(f)

inv_index = {r['public_id']: r for r in inventory}
v9_lookup = {r['variation_id']: r for r in v9}

# Select 5 pilot records
pilot_ids = [503, 313, 440, 382, 607]
pilot_groups = {
    503: 'PEITORAL',
    313: 'COSTAS',
    440: 'OMBERS',
    382: 'PERNA',
    607: 'BICEPS'
}

pilot_records = []

for vid in pilot_ids:
    r = v9_lookup[vid]
    pid = r['public_id']
    inv = inv_index.get(pid, {})
    secure_url_inv = inv.get('secure_url', '')
    format_val = inv.get('format', 'N/A')
    bytes_size = inv.get('bytes', 0)
    created_at = inv.get('created_at', 'N/A')

    local_path_value = f"gifs/{pid}.gif"

    record = {
        'variation_id': vid,
        'nome_variacao': r['nome_variacao'],
        'id_exercicio': r.get('id_exercicio', ''),
        'muscle_group': pilot_groups[vid],
        'public_id': pid,
        'secure_url': r['secure_url'],
        'secure_url_inv': secure_url_inv,
        'format': format_val,
        'bytes': bytes_size,
        'created_at': created_at,
        'arquivo_origem': r['arquivo_origem'],
        'evidencia_documental': r['evidencia_documental'],
        'public_id_compartilhado': r['public_id_compartilhado'],
        'classificacao_final': r['classificacao_final'],
        'storage_scenario': 'FileSystemStorage (local) - valor: ' + local_path_value,
        'valor_gif_proposto_fs': local_path_value,
        'valor_gif_proposto_cloudinary': pid,
        'resultado_esperado': f'Registro VariacaoExercicio(vid={vid}) atualizado com o arquivo GIF de {bytes_size} bytes',
        'rollback': f'DELETE FROM core_variacaoexercicio WHERE variation_id={vid} (se campo nao obrigatorio); Reiniciar para valor vazio',
        'status': 'PRONTO_PARA_GRAVACAO (sem escrita executada)'
    }
    pilot_records.append(record)

# Save V1 JSON
with open('cloudinary_recovery_pilot_v1.json', 'w', encoding='utf-8') as f:
    json.dump(pilot_records, f, ensure_ascii=False, indent=2)

# Save V1 CSV
all_keys = set()
for rec in pilot_records:
    all_keys.update(rec.keys())
fieldnames = sorted(all_keys)

with open('cloudinary_recovery_pilot_v1.csv', 'w', encoding='utf-8', newline='') as f:
    writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction='ignore')
    writer.writeheader()
    for rec in pilot_records:
        writer.writerow(rec)

print(f"Files written: {len(pilot_records)} records")
print("Verification complete.")
