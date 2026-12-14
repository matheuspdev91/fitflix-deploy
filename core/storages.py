"""Storages privados do Fitflix.

Os documentos de treino (PDF) podem conter dados do aluno e não devem ser
servidos publicamente por ``MEDIA_URL``/``STATIC_URL``. Este módulo define
um storage de arquivos que:

- seleciona o backend por ``DOCUMENTOS_TREINO_BACKEND`` (``local`` ou ``r2``);
- grava fora de ``MEDIA_ROOT`` no modo local (``DOCUMENTOS_TREINO_ROOT``);
- usa um bucket privado compatível com S3 no modo R2;
- nunca expõe uma URL pública (``url()`` levanta erro);
- resolve a configuração dinamicamente a partir das settings, permitindo
  ``override_settings`` em testes.

O acesso é sempre mediado por uma view autenticada, que valida a
propriedade do treino antes de entregar o arquivo.
"""

from __future__ import annotations

import hashlib
import mimetypes
import os
import tempfile
from urllib.parse import urlparse

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.core.files.storage import FileSystemStorage, Storage
from django.utils.deconstruct import deconstructible

try:  # pragma: no cover - depende da instalação de boto3
    from botocore.exceptions import BotoCoreError, ClientError
except ImportError:  # pragma: no cover
    class BotoCoreError(Exception):
        """Fallback quando boto3/botocore não está instalado."""

    class ClientError(Exception):
        """Fallback quando boto3/botocore não está instalado."""


class DocumentoStorageError(Exception):
    """Falha controlada de armazenamento/recuperação de documentos privados."""


def _env_bool(nome: str, padrao: bool = False) -> bool:
    valor = getattr(settings, nome, None)
    if valor is None:
        valor = os.environ.get(nome)
    if valor is None:
        return padrao
    if isinstance(valor, bool):
        return valor
    return str(valor).strip().lower() in ("1", "true", "yes", "on")


def _nome_backend() -> str:
    valor = getattr(settings, "DOCUMENTOS_TREINO_BACKEND", "local")
    return str(valor or "local").strip().lower()


def _raiz_local() -> str:
    return getattr(
        settings,
        "DOCUMENTOS_TREINO_ROOT",
        os.path.join(settings.BASE_DIR, "documentos_treino"),
    )


def _configuracao_r2() -> dict:
    """Lê e valida a configuração R2 sem expor valores sensíveis."""

    bucket = str(
        getattr(settings, "DOCUMENTOS_TREINO_S3_BUCKET", "") or ""
    ).strip()
    endpoint_url = str(
        getattr(settings, "DOCUMENTOS_TREINO_S3_ENDPOINT_URL", "") or ""
    ).strip()
    region = (
        str(getattr(settings, "DOCUMENTOS_TREINO_S3_REGION", "") or "").strip()
        or "auto"
    )
    access_key_id = str(
        getattr(settings, "DOCUMENTOS_TREINO_S3_ACCESS_KEY_ID", "") or ""
    ).strip()
    secret_access_key = str(
        getattr(settings, "DOCUMENTOS_TREINO_S3_SECRET_ACCESS_KEY", "") or ""
    ).strip()
    prefix = (
        str(getattr(settings, "DOCUMENTOS_TREINO_S3_PREFIX", "") or "")
        .strip()
        .strip("/")
    )
    addressing_style = (
        str(
            getattr(
                settings, "DOCUMENTOS_TREINO_S3_ADDRESSING_STYLE", ""
            )
            or "virtual"
        )
        .strip()
        .lower()
    )
    querystring_auth = _env_bool(
        "DOCUMENTOS_TREINO_S3_QUERYSTRING_AUTH", False
    )

    obrigatorias = {
        "DOCUMENTOS_TREINO_S3_BUCKET": bucket,
        "DOCUMENTOS_TREINO_S3_ENDPOINT_URL": endpoint_url,
        "DOCUMENTOS_TREINO_S3_ACCESS_KEY_ID": access_key_id,
        "DOCUMENTOS_TREINO_S3_SECRET_ACCESS_KEY": secret_access_key,
    }
    ausentes = [nome for nome, valor in obrigatorias.items() if not valor]
    if ausentes:
        raise ImproperlyConfigured(
            "Backend R2 selecionado, mas as variáveis obrigatórias não "
            "estão configuradas: " + ", ".join(ausentes) + "."
        )

    parsed = urlparse(endpoint_url)
    if not parsed.netloc or (
        parsed.scheme != "https"
        and not (settings.DEBUG and parsed.scheme == "http")
    ):
        raise ImproperlyConfigured(
            "DOCUMENTOS_TREINO_S3_ENDPOINT_URL deve ser uma URL HTTPS "
            "válida."
        )

    if addressing_style not in ("virtual", "path", "auto"):
        raise ImproperlyConfigured(
            "DOCUMENTOS_TREINO_S3_ADDRESSING_STYLE deve ser 'virtual', "
            "'path' ou 'auto'."
        )

    return {
        "bucket": bucket,
        "endpoint_url": endpoint_url,
        "region": region,
        "access_key_id": access_key_id,
        "secret_access_key": secret_access_key,
        "prefix": prefix,
        "addressing_style": addressing_style,
        "querystring_auth": querystring_auth,
    }


def _criar_cliente_s3(configuracao: dict):
    """Cria o cliente S3 usado pelo R2.

    O import é tardio para que o backend local continue funcionando sem
    boto3 instalado. Nenhuma credencial é incluída em mensagens de erro.
    """

    try:
        import boto3
        from botocore.config import Config
    except ImportError as exc:  # pragma: no cover - ambiente sem boto3
        raise ImproperlyConfigured(
            "boto3 não está instalado. Instale as dependências do projeto "
            "para usar o backend R2."
        ) from exc

    try:
        return boto3.client(
            "s3",
            endpoint_url=configuracao["endpoint_url"],
            region_name=configuracao["region"],
            aws_access_key_id=configuracao["access_key_id"],
            aws_secret_access_key=configuracao["secret_access_key"],
            config=Config(
                signature_version="s3v4",
                s3={"addressing_style": configuracao["addressing_style"]},
                retries={"max_attempts": 3, "mode": "standard"},
                connect_timeout=5,
                read_timeout=30,
            ),
        )
    except Exception as exc:
        raise ImproperlyConfigured(
            "Não foi possível inicializar o cliente R2. Verifique endpoint, "
            "região e credenciais configurados."
        ) from exc


class R2Storage(Storage):
    """Storage privado para Cloudflare R2 via API compatível com S3."""

    def __init__(self, configuracao: dict, client=None):
        self.configuracao = dict(configuracao)
        self.bucket = self.configuracao["bucket"]
        self.prefix = self.configuracao.get("prefix", "")
        self.client = client or _criar_cliente_s3(self.configuracao)

    # ------------------------------------------------------------------
    # Chaves e identificação de erros
    # ------------------------------------------------------------------
    def _chave(self, name: str) -> str:
        nome = str(name).lstrip("/")
        if self.prefix:
            return f"{self.prefix}/{nome}"
        return nome

    @staticmethod
    def _nao_encontrado(exc: ClientError) -> bool:
        response = getattr(exc, "response", {}) or {}
        error = response.get("Error", {}) or {}
        codigo = str(error.get("Code", ""))
        status = (response.get("ResponseMetadata", {}) or {}).get(
            "HTTPStatusCode"
        )
        return codigo in ("404", "NoSuchKey", "NotFound") or status == 404

    @staticmethod
    def _erro_generico(mensagem: str, exc: Exception):
        erro = DocumentoStorageError(mensagem)
        erro.__cause__ = exc
        return erro

    # ------------------------------------------------------------------
    # Operações de leitura/escrita
    # ------------------------------------------------------------------
    def _head(self, key: str) -> dict:
        try:
            return self.client.head_object(Bucket=self.bucket, Key=key)
        except ClientError as exc:
            if self._nao_encontrado(exc):
                raise FileNotFoundError(key) from exc
            raise self._erro_generico(
                "Falha ao consultar o documento no storage privado.", exc
            )
        except BotoCoreError as exc:
            raise self._erro_generico(
                "Falha de comunicação com o storage privado.", exc
            )

    def _open(self, name: str, mode: str = "rb"):
        if mode != "rb":
            raise ValueError(
                "Documentos privados só podem ser abertos para leitura "
                "binária."
            )

        key = self._chave(name)
        try:
            resposta = self.client.get_object(Bucket=self.bucket, Key=key)
        except ClientError as exc:
            if self._nao_encontrado(exc):
                raise FileNotFoundError(name) from exc
            raise self._erro_generico(
                "Falha ao ler o documento no storage privado.", exc
            )
        except BotoCoreError as exc:
            raise self._erro_generico(
                "Falha de comunicação com o storage privado.", exc
            )

        arquivo = tempfile.SpooledTemporaryFile(
            max_size=8 * 1024 * 1024, mode="w+b"
        )
        corpo = resposta.get("Body")
        try:
            if corpo is None:
                raise DocumentoStorageError(
                    "O storage privado retornou um arquivo vazio."
                )
            while True:
                bloco = corpo.read(64 * 1024)
                if not bloco:
                    break
                arquivo.write(bloco)
            arquivo.seek(0)
            return arquivo
        except DocumentoStorageError:
            arquivo.close()
            raise
        except Exception as exc:
            arquivo.close()
            raise self._erro_generico(
                "Falha ao transferir o documento do storage privado.", exc
            )
        finally:
            try:
                if corpo is not None:
                    corpo.close()
            except Exception:
                pass

    def _save(self, name: str, content):
        key = self._chave(name)

        # Nunca sobrescreve um documento já emitido. A camada superior
        # (Storage.save) já tenta um nome alternativo quando necessário.
        try:
            self._head(key)
        except FileNotFoundError:
            pass
        else:
            raise FileExistsError(
                "Já existe um documento com este caminho no storage privado."
            )

        try:
            if hasattr(content, "seek"):
                content.seek(0)
            dados = content.read()
            if not isinstance(dados, (bytes, bytearray)):
                dados = bytes(dados)
            dados = bytes(dados)
        except Exception as exc:
            raise self._erro_generico(
                "Falha ao preparar o documento para envio.", exc
            )

        content_type = (
            mimetypes.guess_type(name)[0] or "application/octet-stream"
        )
        try:
            self.client.put_object(
                Bucket=self.bucket,
                Key=key,
                Body=dados,
                ContentLength=len(dados),
                ContentType=content_type,
            )
        except (ClientError, BotoCoreError) as exc:
            raise self._erro_generico(
                "Falha ao gravar o documento no storage privado.", exc
            )

        return name

    def exists(self, name: str) -> bool:
        try:
            self._head(self._chave(name))
            return True
        except FileNotFoundError:
            return False

    def size(self, name: str) -> int:
        resposta = self._head(self._chave(name))
        return int(resposta.get("ContentLength", 0))

    def delete(self, name: str):
        try:
            self.client.delete_object(
                Bucket=self.bucket, Key=self._chave(name)
            )
        except ClientError as exc:
            if self._nao_encontrado(exc):
                return
            raise self._erro_generico(
                "Falha ao excluir o documento do storage privado.", exc
            )
        except BotoCoreError as exc:
            raise self._erro_generico(
                "Falha de comunicação com o storage privado.", exc
            )

    def get_modified_time(self, name: str):
        return self._head(self._chave(name)).get("LastModified")

    def get_created_time(self, name: str):
        return self._head(self._chave(name)).get("LastModified")

    def get_accessed_time(self, name: str):
        return self._head(self._chave(name)).get("LastModified")

    def iter_arquivos(self, prefixo: str = ""):
        """Itera chaves de documentos (sem o prefixo configurado).

        Usado apenas pelo comando de reconciliação em modo somente leitura.
        Não gera URLs e não expõe o conteúdo dos arquivos.
        """
        if prefixo:
            prefixo_chave = self._chave(prefixo)
        elif self.prefix:
            # A barra evita listar chaves de um prefixo "vizinho"
            # (ex.: "documentos2" ao listar "documentos").
            prefixo_chave = f"{self.prefix}/"
        else:
            prefixo_chave = ""
        paginator = self.client.get_paginator("list_objects_v2")
        for pagina in paginator.paginate(
            Bucket=self.bucket, Prefix=prefixo_chave or ""
        ):
            for objeto in pagina.get("Contents", []) or []:
                chave = str(objeto.get("Key", ""))
                if not chave or chave.endswith("/"):
                    continue
                if self.prefix and chave.startswith(f"{self.prefix}/"):
                    chave = chave[len(self.prefix) + 1 :]
                elif self.prefix and chave == self.prefix:
                    continue
                yield chave

    def url(self, name: str):
        raise NotImplementedError(
            "Documentos de treino são privados; use a view autenticada de download."
        )

    def path(self, name: str):
        raise NotImplementedError(
            "O backend R2 não expõe caminho local para documentos privados."
        )


@deconstructible
class DocumentoPrivadoStorage(Storage):
    """Dispatcher privado entre armazenamento local e Cloudflare R2.

    O caminho de importação e o construtor sem argumentos são mantidos
    iguais aos da migration ``0019``; a seleção do backend é feita em
    tempo de execução por ``DOCUMENTOS_TREINO_BACKEND``.
    """

    base_url = None

    def __init__(self, location=None, base_url=None, backend=None):
        self._location = location
        self._backend_forcado = backend
        self._cached_key = None
        self._cached_backend = None

    @property
    def base_location(self):
        return self._location or _raiz_local()

    @property
    def location(self):
        return self.base_location

    def _backend_selecionado(self) -> str:
        return str(self._backend_forcado or _nome_backend()).strip().lower()

    def _get_backend(self):
        backend = self._backend_selecionado()

        if backend == "local":
            raiz = os.path.abspath(self.base_location)
            key = ("local", raiz)
            if self._cached_key != key:
                self._cached_backend = FileSystemStorage(
                    location=raiz, base_url=None
                )
                self._cached_key = key
            return self._cached_backend

        if backend == "r2":
            configuracao = _configuracao_r2()
            fingerprint = hashlib.sha256(
                configuracao["secret_access_key"].encode("utf-8")
            ).hexdigest()
            key = (
                "r2",
                configuracao["bucket"],
                configuracao["endpoint_url"],
                configuracao["region"],
                configuracao["access_key_id"],
                configuracao["prefix"],
                configuracao["addressing_style"],
                fingerprint,
            )
            if self._cached_key != key:
                self._cached_backend = R2Storage(configuracao)
                self._cached_key = key
            return self._cached_backend

        raise ImproperlyConfigured(
            "DOCUMENTOS_TREINO_BACKEND inválido. Use 'local' ou 'r2'."
        )

    # ------------------------------------------------------------------
    # Delegação explícita (evita depender de métodos de FileSystemStorage)
    # ------------------------------------------------------------------
    def _open(self, name, mode="rb"):
        return self._get_backend()._open(name, mode)

    def _save(self, name, content):
        return self._get_backend()._save(name, content)

    def delete(self, name):
        return self._get_backend().delete(name)

    def exists(self, name):
        return self._get_backend().exists(name)

    def size(self, name):
        return self._get_backend().size(name)

    def generate_filename(self, filename):
        return self._get_backend().generate_filename(filename)

    def get_valid_name(self, name):
        return self._get_backend().get_valid_name(name)

    def get_available_name(self, name, max_length=None):
        return self._get_backend().get_available_name(
            name, max_length=max_length
        )

    def get_modified_time(self, name):
        return self._get_backend().get_modified_time(name)

    def get_created_time(self, name):
        return self._get_backend().get_created_time(name)

    def get_accessed_time(self, name):
        return self._get_backend().get_accessed_time(name)

    def listdir(self, path):
        return self._get_backend().listdir(path)

    def iter_arquivos(self, path: str = ""):
        """Itera nomes relativos de arquivos para reconciliação read-only.

        Backend local usa ``os.walk``; backend R2 usa ``list_objects_v2``.
        O caminho retornado é sempre relativo à raiz/prefixo do storage.
        """
        backend = self._get_backend()
        if isinstance(backend, R2Storage):
            yield from backend.iter_arquivos(path)
            return

        if not isinstance(backend, FileSystemStorage):
            raise NotImplementedError(
                "Backend de documentos não suporta listagem de arquivos."
            )

        raiz = os.path.abspath(backend.location)
        alvo = os.path.abspath(os.path.join(raiz, path)) if path else raiz
        if alvo != raiz and not alvo.startswith(raiz + os.sep):
            raise ValueError("Caminho de listagem inválido.")
        if not os.path.isdir(alvo):
            return

        for diretorio, _subdiretorios, arquivos in os.walk(alvo):
            for arquivo in arquivos:
                caminho = os.path.join(diretorio, arquivo)
                yield os.path.relpath(caminho, raiz).replace(os.sep, "/")

    def path(self, name):
        backend = self._get_backend()
        if isinstance(backend, FileSystemStorage):
            return backend.path(name)
        raise NotImplementedError(
            "O backend R2 não expõe caminho local para documentos privados."
        )

    def url(self, name):
        raise NotImplementedError(
            "Documentos de treino são privados; use a view autenticada de download."
        )


documento_storage = DocumentoPrivadoStorage()
