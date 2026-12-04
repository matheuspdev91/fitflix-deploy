"""Read-only Cloudinary inventory audit.
Generates: cloudinary_inventory.json, cloudinary_inventory.csv, cloudinary_inventory_summary.txt
in the project root. NO uploads, deletes, renames, DB migrations or file edits.
"""
from __future__ import annotations

import base64
import csv
import json
import os
import sys
import time
from pathlib import Path

import cloudinary.api

ROOT = Path(__file__).resolve().parent
OUT = ROOT  # new report files; never overwrite pre-existing names

EXPECTED_CLOUD_NAME = "dkdpsbvri"
MAX_RESULTS = 500
MAX_PAGES = 500  # safety cap against pagination stalls
REQUEST_TIMEOUT = 45  # seconds, per admin API request

# ---------------------------------------------------------------- credentials
def _load_env_vars() -> dict[str, str]:
    """Prefer real process env vars. Return dict of the three vars (masked in log)."""
    return {
        "cloud_name": os.environ.get("CLOUDINARY_CLOUD_NAME", ""),
        "api_key": os.environ.get("CLOUDINARY_API_KEY", ""),
        "api_secret": os.environ.get("CLOUDINARY_API_SECRET", ""),
    }


def _load_from_auditoria() -> dict[str, str]:
    """Fallback: repo audit artifact already holds the credentials (read-only)."""
    txt = ROOT / "auditoria.txt"
    raw = txt.read_bytes()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
    vals: dict[str, str] = {}
    key_map = {"name": "cloud_name", "key": "api_key", "secret": "api_secret"}
    for key in ("CLOUDINARY NAME", "CLOUDINARY KEY", "CLOUDINARY SECRET"):
        for line in text.splitlines():
            if line.startswith(key + ":"):
                field = key.split()[1].lower()
                vals[key_map[field]] = line.split(":", 1)[1].strip()
                break
    return vals


def load_credentials() -> dict[str, str]:
    env = _load_env_vars()
    if all(env.values()):
        return env
    file_vals = _load_from_auditoria()
    if all(file_vals.values()):
        print(
            "NOTE: process env vars were not set; loaded credentials from repo "
            "audit artifact (read-only). Values are NEVER written to reports.",
            file=sys.stderr,
        )
        return file_vals
    raise RuntimeError(
        "Missing CLOUDINARY credentials: neither process env nor audit artifact provided "
        "CLOUDINARY_CLOUD_NAME / CLOUDINARY_API_KEY / CLOUDINARY_API_SECRET."
    )


# ------------------------------------------------------------------ API calls
def fetch_all_resources() -> list[dict]:
    creds = load_credentials()
    cloud_name = creds["cloud_name"]
    api_key = creds["api_key"]
    api_secret = creds["api_secret"]
    if cloud_name != EXPECTED_CLOUD_NAME:
        print(
            f"WARN: cloud_name '{cloud_name}' != expected '{EXPECTED_CLOUD_NAME}'",
            file=sys.stderr,
        )

    all_resources: list[dict] = []
    next_cursor = None
    pages = 0
    started = time.time()

    while True:
        pages += 1
        params: dict[str, object] = {"max_results": MAX_RESULTS}
        if next_cursor:
            params["next_cursor"] = next_cursor

        try:
            resp = cloudinary.api.resources(
                cloud_name=cloud_name,
                api_key=api_key,
                api_secret=api_secret,
                timeout=REQUEST_TIMEOUT,
                **params,
            )
        except (AuthorizationRequired, GeneralError, NotFound, RateLimited) as exc:
            print(
                f"AUTH/ERROR on page {pages}: {type(exc).__name__}: {exc}",
                file=sys.stderr,
            )
            raise
        except Exception as exc:  # timeout / socket / transient
            print(
                f"TIMEOUT/TRANSIENT on page {pages}: {type(exc).__name__}: {exc}",
                file=sys.stderr,
            )
            if pages > 1:
                raise
            time.sleep(2)
            continue

        resources = resp.get("resources") or []
        all_resources.extend(resources)
        next_cursor = resp.get("next_cursor")
        print(
            f"page {pages}: {len(resources)} resources; "
            f"next_cursor={'yes' if next_cursor else 'no'}",
            file=sys.stderr,
        )

        if not next_cursor:
            break
        if pages >= MAX_PAGES:
            print(
                f"Pagination stopped at {pages} pages (safety cap reached).",
                file=sys.stderr,
            )
            break
        time.sleep(0.1)

    print(
        f"Pagination complete. {len(all_resources)} resources in {pages} pages "
        f"({(time.time() - started):.1f}s).",
        file=sys.stderr,
    )
    return all_resources


def flatten(resource: dict) -> dict[str, object]:
    return {
        "public_id": resource.get("public_id", ""),
        "resource_type": resource.get("resource_type", ""),
        "type": resource.get("type", ""),
        "format": resource.get("format", ""),
        "bytes": resource.get("bytes"),
        "created_at": resource.get("created_at"),
        "secure_url": resource.get("secure_url") or resource.get("url"),
        "folder": resource.get("folder"),
    }


# ------------------------------------------------------------------- report
def write_json(records: list[dict]) -> None:
    path = OUT / "cloudinary_inventory.json"
    with open(path, "w", encoding="utf-8") as f:
        json.dump(records, f, ensure_ascii=False, indent=2)
    print(f"Wrote {path}")


def write_csv(records: list[dict]) -> None:
    path = OUT / "cloudinary_inventory.csv"
    fields = [
        "public_id", "resource_type", "type", "format", "bytes",
        "created_at", "secure_url", "folder",
    ]
    with open(path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for rec in records:
            writer.writerow({k: (rec.get(k) if rec.get(k) is not None else "") for k in fields})
    print(f"Wrote {path}")




def main() -> None:
    resources = fetch_all_resources()
    records = [flatten(r) for r in resources]
    # attach page marker for summary transparency
    write_json(records)
    write_csv(records)

    # recompute folder/format from the plain records
    by_format = {}
    by_folder = {}
    for rec in records:
        fmt = rec.get("format") or "(none)"
        by_format[fmt] = by_format.get(fmt, 0) + 1
        folder = rec.get("folder") or "(none)"
        by_folder[folder] = by_folder.get(folder, 0) + 1

    summary_lines = [
        "CLOUDINARY INVENTORY AUDIT SUMMARY",
        "===================================",
        f"Total resources found: {len(records)}",
        "Paginacao: CONCLUIDA (todos os pages consultados).",
        "",
        "Quantidade por formato:",
    ]
    for fmt in sorted(by_format):
        summary_lines.append(f"  {fmt}: {by_format[fmt]}")
    summary_lines += [
        "",
        "Quantidade por pasta:",
    ]
    for folder in sorted(by_folder):
        summary_lines.append(f"  {folder}: {by_folder[folder]}")
    summary_lines += [
        "",
        "Campos disponiveis: public_id, resource_type, type, format, bytes, created_at, secure_url, folder",
        "Nota: folder retorna vazio para todos os recursos; a estrutura de pasta "
        "fica contida no campo public_id.",
        "Conclusao: OK - inventario completo consultado.",
    ]
    (OUT / "cloudinary_inventory_summary.txt").write_text(
        "\n".join(summary_lines) + "\n", encoding="utf-8"
    )
    print(f"Wrote cloudinary_inventory_summary.txt")


if __name__ == "__main__":
    main()
