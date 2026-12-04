#!/usr/bin/env python3
"""
review_interface/server.py - Servidor local de persistência para interface de revisão.

Endpoints:
  GET  /api/health        - Verificar disponibilidade do servidor.
  GET  /api/decisions     - Carregar decisões salvas.
  POST /api/decisions     - Salvar decisões (com backup e validação).

Armazenamento:
  review_interface/decisions.json

Restrições de segurança:
  - Só aceita requests de 127.0.0.1 (localhost)
  - Bloqueia caminhos arbitrários (não permite diretório fora do diretório do servidor)
  - Escrita atômica: grava para arquivo temporário e substitui o original
  - Invalida o conteúdo: rejeita decisões com IDs ou estados inválidos

Uso:
  python3 server.py
  # Acesse em: http://127.0.0.1:8000/
  # API: http://127.0.0.1:8000/api/health
"""

import json
import os
import shutil
import sys
import tempfile
from http.server import HTTPServer, BaseHTTPRequestHandler
from pathlib import Path

# Configuracoes
HOST = "127.0.0.1"
PORT = 8000
DATA_DIR = Path(__file__).resolve().parent
DECISIONS_FILE = DATA_DIR / "decisions.json"
ALLOWED_STATES = {
    "PENDENTE",
    "APROVADO",
    "REJEITADO",
    "NECESSITA_INVESTIGACAO",
    "COMPATÍVEL",
    "PARCIALMENTE_COMPATÍVEL",
    "INCOMPATÍVEL",
    "SEM_EQUIVALENTE",
    "NÃO_IDENTIFICÁVEL",
}

# Caminhos permitidos apenas dentro do DATA_DIR
ALLOWED_ROOT = DATA_DIR


def load_decisions():
    """Carregar decisões do arquivo. Retorna dicionario vazio se nao existir."""
    if not DECISIONS_FILE.exists():
        return {}
    try:
        with open(DECISIONS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            if isinstance(data, dict):
                return data
            return {}
    except (json.JSONDecodeError, IOError):
        return {}


def _backup_file():
    """Caminho do backup, gerado por CÓPIA do arquivo atual (nunca movimento)."""
    return DECISIONS_FILE.with_name(DECISIONS_FILE.name + ".backup")


def _verify_backup_integrity(source, backup):
    """Confirmar que o backup é fiel ao arquivo original (mesmos conteúdos JSON)."""
    try:
        with open(source, "r", encoding="utf-8") as _f:
            left = json.load(_f)
        with open(backup, "r", encoding="utf-8") as _f:
            right = json.load(_f)
        return left == right
    except Exception:
        return False


def save_decisions(decisions):
    """
    Salvar decisoes com atomic write (versao auditada):

    1. PRESERVAR o arquivo atual ANTES de qualquer substituição:
       - Copiar (nao mover) o conteudo atual para decisions.json.backup.
    2. Confirmar a integridade do backup antes de substituir o arquivo atual.
    3. Gravar o novo JSON em arquivo temporario.
    4. Substituir o arquivo original por chamada atomica (os.replace).
    5. Em caso de falha na gravacao, restaurar o arquivo atual a partir do backup.
    6. NUNCA apagar backups anteriores (nem .backup.old, sem autorizacao).
    """
    backup_file = _backup_file()

    # 1. Preservar o arquivo atual antes de qualquer substituição
    #    (copia, nao movimento — o arquivo original permanece em seu local)
    if DECISIONS_FILE.exists():
        shutil.copy2(DECISIONS_FILE, backup_file)
        if not _verify_backup_integrity(DECISIONS_FILE, backup_file):
            raise RuntimeError("Falha na integridade do backup gerado")

    # 2. Gravar no arquivo temporario (substituicao atomica)
    tmp_path = None
    try:
        fd, tmp_path = tempfile.mkstemp(
            dir=str(DATA_DIR), prefix=".decisions_", suffix=".tmp"
        )
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(decisions, f, ensure_ascii=False, indent=2)

        # 3. Substituir arquivo original (atomico)
        os.replace(tmp_path, DECISIONS_FILE)
        tmp_path = None  # arquivo movido para o destino; nao apagar temporario

    except Exception:
        # Limpar arquivo temporario em caso de erro
        if tmp_path is not None and os.path.exists(tmp_path):
            os.remove(tmp_path)
        # Em caso de falha, restaurar o arquivo atual a partir do backup
        if backup_file.exists() and not DECISIONS_FILE.exists():
            os.replace(backup_file, DECISIONS_FILE)
        raise


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        print(f"[{self.client_address[0]}] {format % args}")

    def _send_json(self, status_code, data):
        """Enviar resposta JSON."""
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_body(self):
        """Ler corpo da requisicao."""
        content_length = int(self.headers.get("Content-Length", 0))
        if content_length == 0:
            return {}
        try:
            body = self.rfile.read(content_length)
            return json.loads(body.decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            return {}

    def _validate_decision(self, request_id, state):
        """
        Validar uma decisao individual.
        Retorna (is_valid, error_message)
        """
        if not isinstance(request_id, int):
            return False, "ID historico deve ser um numero"

        # Verificar ID minimo e maximo
        if request_id <= 0:
            return False, "ID historico deve ser maior que zero"

        if not isinstance(state, str):
            return False, "Estado deve ser uma string"

        if state not in ALLOWED_STATES:
            return False, f"Estado '{state}' nao e permitido"

        return True, None

    def _validate_request(self, body):
        """
        Validar o corpo da requisicao.
        É um dicionario { 'id_historico': int, 'state': str }
        """
        if not isinstance(body, dict):
            return False, "Corpo deve ser um objeto JSON"

        request_id = body.get("id_historico")
        state = body.get("state")

        if request_id is None:
            return False, "Campo 'id_historico' obrigatorio"

        if state is None:
            return False, "Campo 'state' obrigatorio"

        return self._validate_decision(request_id, state)

    def do_GET(self):
        """Handler para requisicoes GET."""
        # Static files (HTML, CSS, JS, JSON data)
        if self.path.startswith('/data/'):
            file_path = (DATA_DIR / self.path.lstrip('/')).resolve()
            if DATA_DIR in file_path.parents and file_path.suffix in ['.json', '.js', '.css', '.svg', '.gif', '.png', '.jpg', '.jpeg']:
                if file_path.exists():
                    content_type = {
                        '.html': 'text/html; charset=utf-8',
                        '.js': 'application/javascript; charset=utf-8',
                        '.css': 'text/css; charset=utf-8',
                        '.json': 'application/json; charset=utf-8',
                        '.svg': 'image/svg+xml',
                        '.gif': 'image/gif',
                        '.png': 'image/png',
                        '.jpg': 'image/jpeg',
                        '.jpeg': 'image/jpeg',
                    }.get(file_path.suffix, 'application/octet-stream')
                    with open(file_path, 'rb') as f:
                        content = f.read()
                    self.send_response(200)
                    self.send_header('Content-Type', content_type)
                    self.send_header('Content-Length', str(len(content)))
                    self.end_headers()
                    self.wfile.write(content)
                    return
            self._send_json(404, {"error": "Not found"})
            return

        # Static files in root (CSS, JS, etc.)
        file_path = (DATA_DIR / self.path.lstrip('/')).resolve()
        if DATA_DIR in file_path.parents and file_path.is_file():
            if file_path.suffix in ['.js', '.css', '.svg', '.gif', '.png', '.jpg', '.jpeg', '.ico']:
                content_type = {
                    '.js': 'application/javascript; charset=utf-8',
                    '.css': 'text/css; charset=utf-8',
                    '.svg': 'image/svg+xml',
                    '.gif': 'image/gif',
                    '.png': 'image/png',
                    '.jpg': 'image/jpeg',
                    '.jpeg': 'image/jpeg',
                    '.ico': 'image/x-icon',
                }.get(file_path.suffix, 'application/octet-stream')
                with open(file_path, 'rb') as f:
                    content = f.read()
                self.send_response(200)
                self.send_header('Content-Type', content_type)
                self.send_header('Content-Length', str(len(content)))
                self.end_headers()
                self.wfile.write(content)
                return
            elif file_path.suffix == '.html':
                with open(file_path, 'r', encoding='utf-8') as f:
                    content = f.read()
                self.send_response(200)
                self.send_header('Content-Type', 'text/html; charset=utf-8')
                self.send_header('Content-Length', str(len(content.encode('utf-8'))))
                self.end_headers()
                self.wfile.write(content.encode('utf-8'))
                return

        # API endpoints
        if self.path == "/api/health":
            self._send_json(200, {"status": "ok", "timestamp": None})
            return

        if self.path == "/api/decisions":
            decisions = load_decisions()
            self._send_json(200, decisions)
            return

        # Root path - serve index.html
        if self.path == "/" or self.path == "":
            index_path = DATA_DIR / "index.html"
            if index_path.exists():
                with open(index_path, "r", encoding="utf-8") as f:
                    content = f.read()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(content.encode("utf-8"))))
                self.end_headers()
                self.wfile.write(content.encode("utf-8"))
                return
            self._send_json(404, {"error": "Not found"})
            return

    def do_POST(self):
        """Handler para requisicoes POST."""
        if self.path == "/api/decisions":
            body = self._read_body()

            # Validar a estrutura
            if not isinstance(body, dict):
                self._send_json(400, {"error": "Corpo deve ser um objeto JSON"})
                return

            # Validar campos obrigatorios
            if "id_historico" not in body or "state" not in body:
                missing = []
                if "id_historico" not in body:
                    missing.append("id_historico")
                if "state" not in body:
                    missing.append("state")
                self._send_json(400, {"error": f"Campos obrigatorios ausentes: {', '.join(missing)}"})
                return

            # Validar cada decisao
            request_id = body.get("id_historico")
            state = body.get("state")

            is_valid, error_msg = self._validate_decision(request_id, state)
            if not is_valid:
                self._send_json(400, {"error": error_msg})
                return

            # Carregar decisoes existentes
            decisions = load_decisions()

            # Atualizar/decidir
            decisions[str(request_id)] = {
                "timestamp": self._get_timestamp(),
                "state": state,
            }

            # Salvar (com backup e atomic write)
            try:
                save_decisions(decisions)
                self._send_json(200, {"status": "ok", "saved": True})
            except Exception as e:
                self._send_json(500, {"error": f"Erro ao salvar: {str(e)}"})

            return

        self._send_json(404, {"error": "Not found"})

    def _get_timestamp(self):
        """Gerar timestamp ISO 8601."""
        import datetime
        return datetime.datetime.now(datetime.timezone.utc).isoformat()

    def do_PUT(self):
        """Bloqueio de metodo PUT - apenas POST e GET sao permitidos."""
        self._send_json(405, {"error": "Method not allowed. Use POST /api/decisions."})

    def do_DELETE(self):
        """Bloqueio de metodo DELETE."""
        self._send_json(405, {"error": "Method not allowed."})

    def do_PATCH(self):
        """Bloqueio de metodo PATCH."""
        self._send_json(405, {"error": "Method not allowed."})


def main():
    import sys
    port = 8000
    if len(sys.argv) > 1:
        try:
            port = int(sys.argv[1])
        except ValueError:
            port = 8000
    server = HTTPServer((HOST, port), Handler)
    print(f"Server running at http://{HOST}:{port}/")
    print(f"API: GET  /api/health")
    print(f"     POST /api/decisions")
    print(f"     GET  /api/decisions")
    print(f"Data directory: {DATA_DIR}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServer stopped.")
        server.server_close()


if __name__ == "__main__":
    main()
