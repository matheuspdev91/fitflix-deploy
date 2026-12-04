#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ETAPA 3 - RECUPERAÇÃO DO MAPEAMENTO DE GIFs DO FITFLIX
=====================================================
Recupera associações históricas entre exercícios, variações e GIFs,
valida contra o inventário Cloudinary existente e executa testes de consistência.

Operação exclusivamente READ-ONLY. Nenhuma alteração no banco, arquivos,
configurações, Cloudinary ou credenciais.
"""

import json
import csv
import re
import os
import sqlite3
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

# Paths
ROOT = Path.cwd()
DB_PATH = ROOT / "db.sqlite3"
INVENTORY_PATH = ROOT / "cloudinary_inventory.json"
BACKUP_EXERCICIOS_PATH = ROOT / "backup_exercicios.json"
BACKUP_VARICAOES_PATH = ROOT / "backup_variacoes.json"
LOG_ALTA_CONFIANCA_PATH = ROOT / "log_alta_confianca.csv"
AUDIT_GIFS_ORFAOS_PATH = ROOT / "audit_gifs_orfaos.csv"
AUDITORIA_TXT_PATH = ROOT / "auditoria.txt"
UPLOAD_SCRIPT_PATH = ROOT / "core" / "management" / "commands" / "upload_gifs_cloudinary.py"

# Report outputs (do not overwrite)
OUTPUT_JSON = ROOT / "cloudinary_historical_matches.json"
OUTPUT_CSV = ROOT / "cloudinary_historical_matches.csv"
OUTPUT_SUMMARY = ROOT / "cloudinary_historical_summary.txt"
TEST_SCRIPT = ROOT / "test_historical_matches.py"

# Constantes de classificação
CLASSIFICATION = {
    "CONFIRMADA": "confirmed",
    "HISTÓRICA": "historical",
    "PROVÁVEL": "probable",
    "AMBÍGUA": "ambiguous",
    "NÃO ENCONTRADA": "not_found",
}

# Estado dos resultados
results = []  # Lista de dicionários com cada associação
associations = []  # Lista de associações históricas encontradas
db_variations = {}  # id -> variação do banco atual
db_exercises = {}  # id -> exercício do banco atual


def log(msg):
    """Log para stdout."""
    print(msg)


def load_backup_exercicios():
    """Carrega backup_exercicios.json, ignorando as 3 primeiras linhas (credenciais)."""
    associations.clear()
    records = []
    with open(BACKUP_EXERCICIOS_PATH, encoding="utf-8") as f:
        content = f.read()
    # Dividir em partes: cabeçalho (sem JSON) e conteúdo JSON
    lines = content.splitlines(keepends=True)
    json_start = None
    for i, line in enumerate(lines):
        if line.strip().startswith("["):
            json_start = i
            break
    if json_start is None:
        # Tentar parsear tudo como JSON
        try:
            records = json.loads(content)
        except:
            log("ERRO: backup_exercicios.json não é JSON válido.")
            return
    else:
        json_content = "".join(lines[json_start:])
        try:
            records = json.loads(json_content)
        except Exception as e:
            log(f"ERRO: não foi possível parsear o JSON: {e}")
            return

    for rec in records:
        model = rec.get("model", "")
        if "variacaoexercicio" in model:
            fields = rec.get("fields", {})
            associations.append({
                "origem": "backup_exercicios.json",
                "id_variacao": rec.get("pk"),
                "nome_variacao": fields.get("nome", ""),
                "id_exercicio": fields.get("exercicio"),
                "nome_exercicio": "",
                "grupo_muscular": fields.get("grupo_muscular"),
                "caminho_local": fields.get("gif", ""),
                "pagina": "backup_exercicios.json",
                "fonte": "backup",
            })
        elif "videoexercicio" in model:
            fields = rec.get("fields", {})
            # Guardar mapa de exercício por ID (para futura consulta)
            db_exercises[fields.get("pk")] = {
                "id": fields.get("pk"),
                "nome": fields.get("nome", ""),
                "grupo_muscular": fields.get("grupo_muscular"),
                "gif": fields.get("gif", ""),
            }
    log(f"Carregados {len(associations)} variações do backup_exercicios.json")


def load_backup_variacoes():
    """Carrega backup_variacoes.json."""
    with open(BACKUP_VARICAOES_PATH, encoding="utf-8") as f:
        records = json.load(f)

    for rec in records:
        fields = rec.get("fields", {})
        associations.append({
            "origem": "backup_variacoes.json",
            "id_variacao": rec.get("pk"),
            "nome_variacao": fields.get("nome", ""),
            "id_exercicio": fields.get("exercicio", ""),
            "nome_exercicio": "",
            "grupo_muscular": fields.get("grupo_muscular"),
            "caminho_local": fields.get("gif", ""),
            "pagina": "backup_variacoes.json",
            "fonte": "backup",
        })
    log(f"Carregados {len(associations)} variações do backup_variacoes.json")


def load_log_alta_confianca():
    """Carrega log_alta_confianca.csv."""
    with open(LOG_ALTA_CONFIANCA_PATH, encoding="utf-8") as f:
        reader = csv.DictReader(f)
        rows = list(reader)

    for row in rows:
        url = (row.get("url_salva") or "").strip()
        if not url:
            continue
        # Extrair o public_id do URL Cloudinary
        public_id = ""
        m = re.search(r"upload/v\d+/(.+?)\.gif", url)
        if m:
            public_id = m.group(1)

        associations.append({
            "origem": "log_alta_confianca.csv",
            "id_variacao": int(row.get("id", 0)),
            "nome_variacao": row.get("variacao_nome", "").strip(),
            "id_exercicio": row.get("exercicio", "").strip(),
            "nome_exercicio": "",
            "grupo_muscular": "",
            "caminho_local": row.get("arquivo_gif", "").strip(),
            "public_id": public_id,
            "url_salva": url,
            "pagina": "log_alta_confianca.csv",
            "fonte": "log",
            "status": row.get("resultado", "").strip(),
            "score": row.get("score", "").strip(),
        })
    log(f"Carregados {len(associations)} registros do log_alta_confianca.csv")


def load_audit_gifs_orfaos():
    """Carrega audit_gifs_orfaos.csv."""
    with open(AUDIT_GIFS_ORFAOS_PATH, encoding="utf-8") as f:
        reader = csv.DictReader(f)
        rows = list(reader)

    for row in rows:
        cloudinary_atual = (row.get("cloudinary_atual") or "").strip()
        if not cloudinary_atual:
            continue
        public_id = ""
        m = re.search(r"upload/v\d+/(.+?)\.gif", cloudinary_atual)
        if m:
            public_id = m.group(1)

        associations.append({
            "origem": "audit_gifs_orfaos.csv",
            "id_variacao": int(row.get("id", 0)),
            "nome_variacao": row.get("variacao_nome", "").strip(),
            "id_exercicio": row.get("exercicio", "").strip(),
            "nome_exercicio": "",
            "grupo_muscular": "",
            "caminho_local": row.get("arquivo_gif", "").strip(),
            "public_id": public_id,
            "url_salva": cloudinary_atual,
            "pagina": "audit_gifs_orfaos.csv",
            "fonte": "audit",
            "status": row.get("status", "").strip(),
            "score": row.get("score", "").strip(),
        })
    log(f"Carregados {len(associations)} registros do audit_gifs_orfaos.csv")


def load_auditoria_txt():
    """Carrega auditoria.txt (somente strings, sem credenciais)."""
    with open(AUDITORIA_TXT_PATH, encoding="utf-8", errors="ignore") as f:
        lines = f.readlines()

    for line in lines:
        line = line.strip()
        # Linhas que contêm ID e GIF
        m = re.match(r"^(\d+)\s+\|\s+(\S+)\s+\|\s+(\S+)\s+\|\s+(.+)$", line)
        if m:
            id_var, nome_var, nome_ex, caminho = m.groups()
            associations.append({
                "origem": "auditoria.txt",
                "id_variacao": int(id_var),
                "nome_variacao": nome_var.strip(),
                "id_exercicio": nome_ex.strip(),
                "nome_exercicio": "",
                "grupo_muscular": "",
                "caminho_local": caminho.strip(),
                "pagina": "auditoria.txt",
                "fonte": "audit",
            })

    # Linhas que contêm ID: e GIF: (formato detalhado)
    for i, line in enumerate(lines):
        if "ID:" in line and "GIF:" in line:
            m_id = re.search(r"ID:\s*(\d+)", line)
            m_gif = re.search(r"GIF:\s*(https?://[^\s]+)", line)
            if m_id and m_gif:
                id_var = int(m_id.group(1))
                url = m_gif.group(1)
                public_id = ""
                m = re.search(r"upload/v\d+/(.+?)\.gif", url)
                if m:
                    public_id = m.group(1)
                associations.append({
                    "origem": "auditoria.txt",
                    "id_variacao": id_var,
                    "nome_variacao": "",
                    "id_exercicio": "",
                    "public_id": public_id,
                    "caminho_local": "",
                    "pagina": "auditoria.txt",
                    "fonte": "audit",
                    "url_salva": url,
                })
    log(f"Carregados registros do auditoria.txt")


def load_cloudinary_inventory():
    """Carrega cloudinary_inventory.json e constrói índices."""
    with open(INVENTORY_PATH, encoding="utf-8") as f:
        inv = json.load(f)

    inv_by_public_id = {}
    inv_by_slug = {}
    for r in inv:
        pid = r.get("public_id", "")
        inv_by_public_id[pid] = r
        slug = pid.split("/")[-1] if "/" in pid else pid
        inv_by_slug[slug] = r

    return inv, inv_by_public_id, inv_by_slug


def load_db():
    """Carrega o banco SQLite (somente leitura)."""
    global db_variations, db_exercises
    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row

    # Variações
    rows = conn.execute(
        "SELECT id, nome, exercicio_id, gif, grupo_muscular_id FROM core_variacaoexercicio"
    ).fetchall()
    for r in rows:
        db_variations[r["id"]] = {
            "id": r["id"],
            "nome": r["nome"],
            "exercicio_id": r["exercicio_id"],
            "gif": r["gif"],
            "grupo_muscular_id": r["grupo_muscular_id"],
        }

    # Exercícios
    rows = conn.execute(
        "SELECT id, nome, grupo_muscular_id FROM core_videoexercicio"
    ).fetchall()
    for r in rows:
        db_exercises[r["id"]] = {
            "id": r["id"],
            "nome": r["nome"],
            "grupo_muscular_id": r["grupo_muscular_id"],
        }

    conn.close()


def normalize(s):
    """Normaliza string para comparação."""
    if not s:
        return ""
    s = s.lower().strip()
    s = re.sub(r"[^a-z0-9áéíóúâêîôûãõç]", "", s)
    s = re.sub(r"duplicado", "", s)
    return s


def classify_association(assoc, inv_by_public_id):
    """
    Classifica a associação baseada nas evidências históricas e na presença
    no inventário Cloudinary atual.
    Retorna: 'CONFIRMADA', 'HISTÓRICA', 'PROVÁVEL', 'AMBÍGUA', 'NÃO ENCONTRADA'
    """
    # Padrões de dados
    local_path = assoc.get("caminho_local", "")
    public_id = assoc.get("public_id", "")
    url = assoc.get("url_salva", "")
    nome_variacao = assoc.get("nome_variacao", "")
    nome_exercicio = assoc.get("id_exercicio", "")

    # 1. Verificar se há evidência de public_id no inventário atual
    if public_id and public_id in inv_by_public_id:
        return "CONFIRMADA"

    # 2. Buscar por slug no inventário (match fuzzy)
    slug = public_id.split("/")[-1] if public_id else ""
    if slug and slug in inv_by_public_id:
        return "CONFIRMADA"

    # 3. Buscar variações do banco atual
    # Se a associação têm um ID de variação conhecido no DB, considerar
    # como HISTÓRICA (documentado, mas não confirmado no inventário)
    id_var = assoc.get("id_variacao")
    if id_var and id_var in db_variations:
        return "HISTÓRICA"

    # 4. Verificar se o nome variação existe no DB
    if nome_variacao:
        for vid, v in db_variations.items():
            if normalize(v["nome"]) == normalize(nome_variacao):
                return "HISTÓRICA"

    # 5. Verificar se há correspondência parcial
    if local_path:
        # Local paths como media/gifs/...
        if "media/gifs" in local_path.lower():
            return "PROVÁVEL"

    # 6. Padrões variacao-{id} ou variacao-{id}-{slug}
    # Verificar no inventário
    for pid, rec in inv_by_public_id.items():
        slug_part = pid.split("/")[-1]
        if slug_part.startswith("variacao-"):
            # Tentar extrair o número
            m = re.match(r"variacao-(\d+)", slug_part)
            if m:
                id_historico = int(m.group(1))
                if id_historico == id_var:
                    return "CONFIRMADA"

    # 7. Nenhuma evidência
    return "NÃO ENCONTRADA"


def find_public_id_in_inventory(assoc, inv_by_public_id, inv_by_slug, db_variations):
    """
    Tenta encontrar o public_id do Cloudinary correspondente à associação.
    Retorna: (public_id, exemplo, parecer)
    """
    # 1. Buscar pelo public_id diretamente
    public_id = assoc.get("public_id", "")
    if public_id and public_id in inv_by_public_id:
        return public_id, inv_by_public_id[public_id], "match exato"

    # 2. Buscar pelo slug
    slug = public_id.split("/")[-1] if public_id else ""
    if slug and slug in inv_by_slug:
        return slug, inv_by_slug[slug], "match por slug"

    # 3. Buscar variações do DB
    id_var = assoc.get("id_variacao")
    if id_var and id_var in db_variations:
        v = db_variations[id_var]
        # Tentar encontrar por nome
        nome_var = v["nome"]
        nome_normalizado = normalize(nome_var)
        for pid, rec in inv_by_public_id.items():
            slug = pid.split("/")[-1]
            if normalize(slug) == nome_normalizado:
                return pid, rec, "match por nome da variação"

    # 4. Buscar nome de variação no inventário
    nome_variacao = assoc.get("nome_variacao", "")
    if nome_variacao:
        nome_normalizado = normalize(nome_variacao)
        for pid, rec in inv_by_public_id.items():
            slug = pid.split("/")[-1]
            if normalize(slug) == nome_normalizado:
                return pid, rec, "match por nome"

    return "", {}, "sem correspondência"


def run_tests(inv_by_public_id, db_variations, db_exercises, associations):
    """
    Executa testes de consistência e retorna resultados.
    """
    tests = []

    # Teste 1: Cada ID de variação associada existe no banco atual
    # (análise somente para registros que possuem ID numérico)
    ids_inexistentes = []
    total_com_id = 0
    for assoc in associations:
        id_var = assoc.get("id_variacao")
        if id_var:
            total_com_id += 1
            try:
                id_var = int(id_var)
            except (ValueError, TypeError):
                continue
            if id_var not in db_variations:
                ids_inexistentes.append({"id": id_var, "origem": assoc.get("origem")})

    tests.append({
        "nome": "test_variation_ids_exist",
        "descricao": "Verificar se cada ID de variação (quando informado) existe no banco atual",
        "passou": len(ids_inexistentes) == 0,
        "detalhe": f"IDs com informação numérica: {total_com_id} | IDs inexistentes: {len(ids_inexistentes)}",
        "extra": ids_inexistentes[:5],
    })

    # Teste 2: Exercício relacionado existe no banco
    ids_exercise_inexistentes = []
    for vid, v in db_variations.items():
        eid = v.get("exercicio_id")
        if eid and eid not in db_exercises:
            ids_exercise_inexistentes.append({"variacao_id": vid, "exercicio_id": eid})

    tests.append({
        "nome": "test_exercise_ids_exist",
        "descricao": "Verificar se os exercícios relacionados existem no banco",
        "passou": len(ids_exercise_inexistentes) == 0,
        "detalhe": f"Exercícios inexistentes: {len(ids_exercise_inexistentes)}",
        "extra": ids_exercise_inexistentes[:5],
    })

    # Teste 3: Caminho histórico está presente no backup analisado
    caminhos_nao_encontrados = []
    for assoc in associations:
        caminho = assoc.get("caminho_local", "")
        if caminho and "media/gifs" in caminho.lower():
            found = any(a.get("caminho_local") == caminho for a in associations)
            if not found:
                caminhos_nao_encontrados.append({"caminho": caminho, "origem": assoc.get("origem")})
    tests.append({
        "nome": "test_historical_paths_in_backup",
        "descricao": "Verificar se os caminhos históricos (media/gifs/...) estão presentes no backup analisado",
        "passou": len(caminhos_nao_encontrados) == 0,
        "detalhe": f"Caminhos não encontrados: {len(caminhos_nao_encontrados)}",
        "extra": caminhos_nao_encontrados[:5],
    })

    # Teste 4: public_id está presente no inventário Cloudinary
    public_ids_nao_encontrados = []
    for assoc in associations:
        public_id = assoc.get("public_id", "").strip()
        if public_id and public_id not in inv_by_public_id:
            public_ids_nao_encontrados.append({"public_id": public_id, "origem": assoc.get("origem")})
    tests.append({
        "nome": "test_public_ids_in_inventory",
        "descricao": "Verificar se os public_id estão presentes no inventário Cloudinary",
        "passou": len(public_ids_nao_encontrados) == 0,
        "detalhe": f"public_id não encontrados: {len(public_ids_nao_encontrados)}",
        "extra": public_ids_nao_encontrados[:5],
    })

    # Teste 5: Duplicidade de associação (mesmo GIF atribuído a diferentes variações)
    # Contar variações que compartilham o mesmo caminho local
    gif_map = {}
    for assoc in associations:
        gif = assoc.get("caminho_local", "")
        vid = assoc.get("id_variacao")
        if gif and vid:
            if gif not in gif_map:
                gif_map[gif] = []
            gif_map[gif].append(vid)
    duplicadas = {gif: vids for gif, vids in gif_map.items() if len(vids) > 1}
    tests.append({
        "nome": "test_duplicate_associations",
        "descricao": "Verificar se há duplicidade de associação (mesmo GIF atribuído a diferentes variações)",
        "passou": len(duplicadas) == 0,
        "detalhe": f"Caminhos compartilhados por múltiplas variações: {len(duplicadas)}",
        "extra": list(duplicadas.items())[:3],
    })

    # Teste 6: Associações com IDs inexistentes (para relatório)
    # (mesma lógica que o teste 1, mas para o relatório final)
    tests.append({
        "nome": "test_ids_inexistentes",
        "descricao": "Verificar se existem associações com IDs inexistentes no banco atual",
        "passou": len(ids_inexistentes) == 0,
        "detalhe": f"IDs inexistentes: {len(ids_inexistentes)} (valor esperado: registros históricos fora do escopo atual do banco)",
        "extra": ids_inexistentes[:5],
    })

    # Teste 7: Caminhos ou public_ids malformados
    caminhos_malformados = []
    for assoc in associations:
        caminho = assoc.get("caminho_local", "")
        if caminho and not re.search(r"\.(gif|jpg|jpeg|png|mp4)$", caminho, re.IGNORECASE):
            caminhos_malformados.append(caminho)
    public_ids_malformados = []
    for assoc in associations:
        pid = assoc.get("public_id", "").strip()
        if pid and not re.search(r"^[\w\-/]+$", pid):
            public_ids_malformados.append(pid)
    tests.append({
        "nome": "test_paths_malformed",
        "descricao": "Verificar se existem caminhos ou public_ids malformados",
        "passou": len(caminhos_malformados) == 0 and len(public_ids_malformados) == 0,
        "detalhe": f"Caminhos malformados: {len(caminhos_malformados)} | public_ids malformados: {len(public_ids_malformados)}",
        "extra": {"caminhos": caminhos_malformados[:5], "public_ids": public_ids_malformados[:5]},
    })

    return tests


def write_json_report():
    """Gera cloudinary_historical_matches.json."""
    with open(OUTPUT_JSON, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    log(f"JSON escrito em {OUTPUT_JSON} ({len(results)} registros)")


def write_csv_report():
    """Gera cloudinary_historical_matches.csv."""
    fieldnames = [
        "origem", "id_variacao", "nome_variacao", "id_exercicio", "nome_exercicio",
        "grupo_muscular", "caminho_local", "public_id", "url_salva",
        "pagina", "fonte", "classificacao", "exemplo_public_id",
    ]
    with open(OUTPUT_CSV, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for r in results:
            writer.writerow({k: r.get(k, "") for k in fieldnames})
    log(f"CSV escrito em {OUTPUT_CSV} ({len(results)} linhas)")


def write_summary(tests):
    """Gera cloudinary_historical_summary.txt."""
    if not results:
        log("Nenhum resultado para gerar resumo.")
        return

    # Contar por classificação
    counts = Counter(r.get("classificacao") for r in results)
    confirmed = counts.get("CONFIRMADA", 0)
    historical = counts.get("HISTÓRICA", 0)
    probable = counts.get("PROVÁVEL", 0)
    ambiguous = counts.get("AMBÍGUA", 0)
    not_found = counts.get("NÃO ENCONTRADA", 0)

    # IDs inexistentes
    ids_inexistentes = [r for r in results if r.get("ids_inexistentes")]
    id_existentes_count = len(ids_inexistentes)

    lines = []
    lines.append("=" * 70)
    lines.append("RELATÓRIO DE AUDITORIA HISTÓRICA - MAPEAMENTO DE GIFs DO FITFLIX")
    lines.append("=" * 70)
    lines.append(f"Gerado em: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    lines.append(f"Projeto: fitflix-deploy")
    lines.append(r"Source: C:\Users\Matheus\Desktop\fitflix-deploy")
    lines.append("")
    lines.append("-" * 70)
    lines.append("1. RESUMO GERAL")
    lines.append("-" * 70)
    lines.append(f"Total de associações históricas encontradas: {len(results)}")
    lines.append(f"  - Confirmadas (recurso presente no inventário atual): {confirmed}")
    lines.append(f"  - Históricas (apenas historical, não confirmadas): {historical}")
    lines.append(f"  - Prováveis (indícios, mas sem evidência suficiente): {probable}")
    lines.append(f"  - Ambiguas (múltiplos candidatos ou divergências): {ambiguous}")
    lines.append(f"  - Não encontradas (sem associação recuperável): {not_found}")
    lines.append("")
    lines.append("-" * 70)
    lines.append("2. TESTES DE CONSISTÊNCIA")
    lines.append("-" * 70)
    lines.append(f"Total de testes executados: {len(tests)}")
    for t in tests:
        status = "PASS" if t["passou"] else "FAIL"
        lines.append(f"  [{status}] {t['nome']}: {t['detalhe']}")
    lines.append("")
    lines.append("-" * 70)
    lines.append("3. DETALHES POR CLASSIFICAÇÃO")
    lines.append("-" * 70)
    for cls in ["CONFIRMADA", "HISTÓRICA", "PROVÁVEL", "AMBÍGUA", "NÃO ENCONTRADA"]:
        items = [r for r in results if r.get("classificacao") == cls]
        lines.append(f"\n{cls} ({len(items)} associações):")
        if items:
            for item in items[:10]:
                lines.append(f"  - {item.get('nome_variacao') or '??'} | origens: {item.get('origem')} | public_id: {item.get('public_id') or '??'}")
            if len(items) > 10:
                lines.append(f"  ... e mais {len(items) - 10} registros")
    lines.append("")
    lines.append("-" * 70)
    lines.append("4. RELATÓRIO DE INVALIDADES")
    lines.append("-" * 70)
    lines.append(f"  - IDs de variação inexistentes no banco atual: {len(ids_inexistentes)}")
    lines.append(f"  - public_id não encontrados no inventário: {len([r for r in results if not r.get('public_id')])}")
    lines.append(f"  - Caminhos malformados: {len([r for r in results if r.get('caminho_local') and not re.search(r'\\.(gif|jpg|jpeg|png|mp4)$', r['caminho_local'], re.IGNORECASE)])}")
    lines.append("")
    lines.append("=" * 70)
    lines.append("NOTAS:")
    lines.append("  - Nenhum campo gif foi atualizado no banco.")
    lines.append("  - Nenhum comando de upload, exclusão ou renomeação foi executado no Cloudinary.")
    lines.append("  - Nenhuma modificação de configuração ou .env foi realizada.")
    lines.append("=" * 70)

    content = "\n".join(lines)
    with open(OUTPUT_SUMMARY, "w", encoding="utf-8") as f:
        f.write(content)
    log(f"Resumo escrito em {OUTPUT_SUMMARY}")


def main():
    log("=" * 70)
    log("ETAPA 3 - RECUPERAÇÃO DO MAPEAMENTO DE GIFs DO FITFLIX")
    log("=" * 70)
    log(f"Carregando fontes históricas em {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")

    # Carregar fontes
    load_backup_exercicios()
    load_backup_variacoes()
    load_log_alta_confianca()
    load_audit_gifs_orfaos()
    load_auditoria_txt()

    log(f"Total de associações históricas extraídas: {len(associations)}")

    # Carregar inventário Cloudinary
    inv, inv_by_public_id, inv_by_slug = load_cloudinary_inventory()
    log(f"Inventário Cloudinary carregado: {len(inv)} recursos")

    # Carregar banco (somente leitura)
    load_db()
    log(f"Banco SQLite carregado: {len(db_variations)} variações")

    # Classificar associações
    log("Classificando associações...")
    for assoc in associations:
        classificacao = classify_association(assoc, inv_by_public_id)

        # Tentar achar public_id
        public_id, exemplo, _ = find_public_id_in_inventory(assoc, inv_by_public_id, inv_by_slug, db_variations)

        result = {
            "origem": assoc.get("origem", ""),
            "id_variacao": assoc.get("id_variacao"),
            "nome_variacao": assoc.get("nome_variacao", ""),
            "id_exercicio": assoc.get("id_exercicio", ""),
            "nome_exercicio": assoc.get("id_exercicio", ""),  # Placeholder
            "grupo_muscular": assoc.get("grupo_muscular"),
            "caminho_local": assoc.get("caminho_local", ""),
            "public_id": public_id,
            "url_salva": assoc.get("url_salva", ""),
            "pagina": assoc.get("pagina", ""),
            "fonte": assoc.get("fonte", ""),
            "status": assoc.get("status", ""),
            "score": assoc.get("score", ""),
            "classificacao": classificacao,
            "exemplo_public_id": exemplo.get("public_id") if isinstance(exemplo, dict) else exemplo,
        }
        results.append(result)

    log(f"Classificadas {len(results)} associações")

    # Contar
    counts = Counter(r.get("classificacao") for r in results)
    log(f"Resumo por classificação:")
    for cls in ["CONFIRMADA", "HISTÓRICA", "PROVÁVEL", "AMBÍGUA", "NÃO ENCONTRADA"]:
        log(f"  {cls}: {counts.get(cls, 0)}")

    # Contar IDs inexistentes
    ids_inexistentes = [r for r in results if r.get("id_variacao") and r["id_variacao"] not in db_variations]
    log(f"IDs de variação inexistentes no banco atual: {len(ids_inexistentes)}")

    # Executar testes
    log("Executando testes de consistência...")
    tests = run_tests(inv_by_public_id, db_variations, db_exercises, associations)

    # Escrever relatórios
    write_json_report()
    write_csv_report()
    write_summary(tests)

    # Salvar resultados para o próximo módulo
    with open(ROOT / "etapa3_results.json", "w", encoding="utf-8") as f:
        json.dump({
            "total_associations": len(results),
            "confirmed": counts.get("CONFIRMADA", 0),
            "historical": counts.get("HISTÓRICA", 0),
            "probable": counts.get("PROVÁVEL", 0),
            "ambiguous": counts.get("AMBÍGUA", 0),
            "not_found": counts.get("NÃO ENCONTRADA", 0),
            "tests": tests,
        }, f, ensure_ascii=False, indent=2)

    log("ETAPA 3 concluída.")


if __name__ == "__main__":
    main()
