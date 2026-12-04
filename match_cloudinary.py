"""Etapa 2: cruzamento do inventário Cloudinary com exercícios/variações locais.
Lê cloudinary_inventory.json + db.sqlite3 (não acessa produção, não modifica
arquivos nem banco). Gera cloudinary_matches.json, cloudinary_matches.csv e
cloudinary_matches_summary.txt.
"""
import json
import re
import sqlite3
from collections import Counter

ROOT = "."  # run from project root; INVENTORY = "cloudinary_inventory.json"
INVENTORY = "cloudinary_inventory.json"

conn = sqlite3.connect("db.sqlite3")
conn.row_factory = sqlite3.Row
cur = conn.cursor()


def to_dict(r):
    return dict(r)


def norm(s):
    if not s:
        return ""
    s = s.lower()
    for a, b in [
        ("á", "a"), ("à", "a"), ("â", "a"), ("ã", "a"),
        ("é", "e"), ("ê", "e"), ("í", "i"), ("ó", "o"),
        ("ô", "o"), ("õ", "o"), ("ú", "u"), ("ü", "u"), ("ç", "c"),
    ]:
        s = s.replace(a, b)
    s = re.sub(r"[^a-z0-9]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def levenshtein(a, b):
    if a == b:
        return 0
    la, lb = len(a), len(b)
    if la == 0:
        return lb
    if lb == 0:
        return la
    prev = list(range(lb + 1))
    for i in range(1, la + 1):
        cur = [i] + [0] * lb
        for j in range(1, lb + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
        prev = cur
    return prev[lb]


def classify(slug_norm, local_names):
    """local_names: list of dicts with id, name, type('ex'/'var'), norm, gm."""
    exact = [n for n in local_names if n["norm"] == slug_norm]
    if exact:
        return "exata", exact

    # substring candidates (min 4 chars to avoid trivial matches)
    sub = [n for n in local_names
           if len(n["norm"]) >= 4 and (n["norm"] in slug_norm or slug_norm in n["norm"])]
    if sub:
        if len(sub) == 1:
            return "provável", sub
        return "ambígua", sub

    # fuzzy: normalized Levenshtein ratio >= 0.75
    fuz = []
    for n in local_names:
        if len(n["norm"]) < 3 or len(slug_norm) < 3:
            continue
        ratio = 1 - (levenshtein(n["norm"], slug_norm) / max(len(n["norm"]), len(slug_norm)))
        if ratio >= 0.75:
            fuz.append(n)
    if fuz:
        if len(fuz) == 1:
            return "provável", fuz
        return "ambígua", fuz

    return "sem_correspondencia", []


def main():
    # ---------- load inventory ----------
    with open(INVENTORY, encoding="utf-8") as f:
        inventory = json.load(f)
    total = len(inventory)

    # ---------- load local names ----------
    local_names = []
    for e in cur.execute(
        "SELECT id, nome, grupo_muscular_id FROM core_videoexercicio"
    ):
        d = to_dict(e)
        local_names.append({"id": d["id"], "name": d["nome"], "type": "ex",
                            "gm": d["grupo_muscular_id"], "norm": norm(d["nome"])})

    for r in cur.execute(
        "SELECT id, nome, exercicio_id, grupo_muscular_id FROM core_variacaoexercicio"
    ):
        d = to_dict(r)
        if d["nome"].strip():
            local_names.append({
                "id": d["id"], "name": d["nome"], "type": "var",
                "ex": d["exercicio_id"], "gm": d["grupo_muscular_id"],
                "norm": norm(d["nome"]),
            })

    # ---------- classify every resource ----------
    results = []
    counts = Counter()
    examples = {c: [] for c in ["exata", "provável", "ambígua", "sem_correspondencia"]}

    for rec in inventory:
        pid = rec.get("public_id") or ""
        slug = pid.rstrip("/").split("/")[-1]
        if slug.lower().endswith(".gif"):
            slug = slug.rsplit(".", 1)[0]

        matches = classify(norm(slug), local_names)
        classification, matched = matches
        counts[classification] += 1

        # store matched local info
        matched_info = []
        for m in matched:
            matched_info.append({
                "type": m["type"],
                "id": m["id"],
                "name": m["name"],
                "group_muscular_id": m["gm"],
            })

        results.append({
            "cloudinary_public_id": pid,
            "slug": slug,
            "resource_type": rec.get("resource_type"),
            "type": rec.get("type"),
            "format": rec.get("format"),
            "bytes": rec.get("bytes"),
            "created_at": rec.get("created_at"),
            "secure_url": rec.get("secure_url") or rec.get("url"),
            "folder": rec.get("folder"),
            "classification": classification,
            "matched_local": matched_info,
            "classification_reason": (
                "nome exato encontrado no catálogo local"
                if classification == "exata" else
                "similaridade de nome (substring/fuzzy)"
                if classification in ("provável", "ambígua") else
                "nenhum recurso compatível encontrado"
            ),
        })

        if len(examples[classification]) < 5:
            examples[classification].append({
                "public_id": pid,
                "classification": classification,
                "matched": matched_info,
            })

    # ---------- write JSON ----------
    out_json = {
        "total_resources_evaluados": total,
        "ocorrencias_por_classificacao": {
            "exata": counts["exata"],
            "provável": counts["provável"],
            "ambígua": counts["ambígua"],
            "sem_correspondencia": counts["sem_correspondencia"],
        },
        "recursos": results,
        "exemplos": examples,
    }
    with open("cloudinary_matches.json", "w", encoding="utf-8") as f:
        json.dump(out_json, f, ensure_ascii=False, indent=2)

    # ---------- write CSV ----------
    import csv
    with open("cloudinary_matches.csv", "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow([
            "public_id", "slug", "resource_type", "type", "format", "bytes",
            "created_at", "secure_url", "folder", "classification",
            "matched_type", "matched_id", "matched_name", "group_muscular_id",
        ])
        for r in results:
            for m in r["matched_local"]:
                writer.writerow([
                    r["cloudinary_public_id"], r["slug"], r["resource_type"],
                    r["type"], r["format"], r["bytes"], r["created_at"],
                    r["secure_url"], r["folder"], r["classification"],
                    m["type"], m["id"], m["name"], m["group_muscular_id"],
                ])

    # ---------- write summary ----------
    total_matched = counts["exata"] + counts["provável"] + counts["ambígua"]
    lines = [
        "CLOUDINARY MATCHES SUMMARY",
        "============================",
        f"Total de recursos avaliados: {total}",
        f"Recursos correspondidos: {total_matched}",
        f"  - Exata: {counts['exata']}",
        f"  - Provável: {counts['provável']}",
        f"  - Ambígua: {counts['ambígua']}",
        f"  - Sem correspondência: {counts['sem_correspondencia']}",
        "",
        "EXEMPLOS POR CLASSIFICAÇÃO",
        "---------------------------",
    ]
    for cls in ["exata", "provável", "ambígua", "sem_correspondencia"]:
        lines.append(f"\n[{cls.upper()}] ({counts[cls]} ocorrências)")
        for ex in examples[cls]:
            lines.append(f"  public_id={ex['public_id']} | class={ex['classification']} | matched={ex['matched']}")

    with open("cloudinary_matches_summary.txt", "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

    print("Total resources:", total)
    print("Classification:", dict(counts))
    print("Wrote cloudinary_matches.json, cloudinary_matches.csv, cloudinary_matches_summary.txt")


if __name__ == "__main__":
    main()
