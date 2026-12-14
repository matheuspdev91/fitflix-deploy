"""Testes da camada de storage privado dos documentos de treino.

Cobrem o backend local, o backend R2 com cliente S3 simulado e a
compatibilidade do campo ``DocumentoTreino.arquivo`` com a migration
existente. Nenhum teste acessa Cloudflare, Cloudinary ou a rede.
"""

import io
import os
import shutil
import tempfile
from datetime import datetime, timezone
from unittest.mock import patch

from botocore.exceptions import ClientError, EndpointConnectionError
from django.core.exceptions import ImproperlyConfigured
from django.core.files.base import ContentFile
from django.test import SimpleTestCase, override_settings

from core.models import DocumentoTreino, VideoExercicio
from core.storages import (
    DocumentoPrivadoStorage,
    DocumentoStorageError,
    R2Storage,
    documento_storage,
)

_R2_SETTINGS = dict(
    DOCUMENTOS_TREINO_BACKEND="r2",
    DOCUMENTOS_TREINO_S3_BUCKET="bucket-de-teste",
    DOCUMENTOS_TREINO_S3_ENDPOINT_URL=(
        "https://conta-exemplo.r2.cloudflarestorage.com"
    ),
    DOCUMENTOS_TREINO_S3_REGION="auto",
    DOCUMENTOS_TREINO_S3_ACCESS_KEY_ID="chave-de-teste",
    DOCUMENTOS_TREINO_S3_SECRET_ACCESS_KEY="segredo-de-teste",
    DOCUMENTOS_TREINO_S3_PREFIX="",
    DOCUMENTOS_TREINO_S3_ADDRESSING_STYLE="virtual",
    DOCUMENTOS_TREINO_S3_QUERYSTRING_AUTH=False,
)


def _client_error(codigo="AccessDenied", status=403):
    return ClientError(
        {
            "Error": {"Code": codigo, "Message": "erro simulado"},
            "ResponseMetadata": {"HTTPStatusCode": status},
        },
        "OperacaoSimulada",
    )


class FakeS3Client:
    """Cliente S3 mínimo, em memória, para testes do R2."""

    def __init__(self):
        self.objects = {}
        self.put_calls = []
        self.delete_calls = []
        self.head_calls = []
        self.get_calls = []
        self.fail_put = None
        self.fail_get = None
        self.fail_head = None
        self.fail_delete = None

    def head_object(self, Bucket, Key):
        self.head_calls.append((Bucket, Key))
        if self.fail_head is not None:
            raise self.fail_head
        if Key not in self.objects:
            raise _client_error("404", 404)
        return {
            "ContentLength": len(self.objects[Key]),
            "LastModified": datetime.now(timezone.utc),
        }

    def get_object(self, Bucket, Key):
        self.get_calls.append((Bucket, Key))
        if self.fail_get is not None:
            raise self.fail_get
        if Key not in self.objects:
            raise _client_error("NoSuchKey", 404)
        return {
            "Body": io.BytesIO(self.objects[Key]),
            "ContentLength": len(self.objects[Key]),
        }

    def put_object(self, **kwargs):
        if self.fail_put is not None:
            raise self.fail_put
        key = kwargs["Key"]
        if key in self.objects:
            raise _client_error("PreconditionFailed", 412)
        body = kwargs["Body"]
        if hasattr(body, "read"):
            body = body.read()
        self.objects[key] = bytes(body)
        self.put_calls.append(dict(kwargs))
        return {}

    def delete_object(self, Bucket, Key):
        if self.fail_delete is not None:
            raise self.fail_delete
        self.delete_calls.append((Bucket, Key))
        self.objects.pop(Key, None)
        return {}

    def generate_presigned_url(self, *args, **kwargs):
        raise AssertionError("URLs pré-assinadas não devem ser geradas.")

    def get_paginator(self, operation):
        if operation != "list_objects_v2":
            raise AssertionError("Operação de paginação inesperada.")
        return _FakePaginator(self)


class _FakePaginator:
    def __init__(self, client):
        self.client = client

    def paginate(self, Bucket, Prefix=""):
        return [
            {
                "Contents": [
                    {"Key": chave}
                    for chave in sorted(self.client.objects)
                    if chave.startswith(Prefix)
                ]
            }
        ]


class LocalDocumentoStorageTests(SimpleTestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="fitflix-doc-storage-local-")
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.override = override_settings(
            DOCUMENTOS_TREINO_BACKEND="local",
            DOCUMENTOS_TREINO_ROOT=self.root,
        )
        self.override.enable()
        self.addCleanup(self.override.disable)
        self.storage = DocumentoPrivadoStorage()

    def test_salvar_ler_existir_tamanho_e_excluir(self):
        payload = b"%PDF-1.7\n" + b"conteudo" * 100
        nome = self.storage.save(
            "treino_1/v1/arquivo.pdf", ContentFile(payload)
        )

        self.assertEqual(nome, "treino_1/v1/arquivo.pdf")
        self.assertTrue(self.storage.exists(nome))
        self.assertEqual(self.storage.size(nome), len(payload))

        caminho = self.storage.path(nome)
        self.assertTrue(
            os.path.abspath(caminho).startswith(
                os.path.abspath(self.root) + os.sep
            )
        )
        with self.storage.open(nome, "rb") as arquivo:
            self.assertEqual(arquivo.read(), payload)

        self.storage.delete(nome)
        self.assertFalse(self.storage.exists(nome))

    def test_storage_local_e_privado(self):
        nome = self.storage.save("treino_1/v1/arquivo.pdf", ContentFile(b"x"))
        with self.assertRaises(NotImplementedError):
            self.storage.url(nome)

    def test_local_nao_cria_cliente_r2(self):
        with patch("core.storages._criar_cliente_s3") as criar_cliente:
            self.storage.save(
                "treino_1/v1/arquivo.pdf", ContentFile(b"%PDF-1.7")
            )
            criar_cliente.assert_not_called()

    def test_local_funciona_sem_credenciais_r2(self):
        with override_settings(
            DOCUMENTOS_TREINO_S3_BUCKET="",
            DOCUMENTOS_TREINO_S3_ENDPOINT_URL="",
            DOCUMENTOS_TREINO_S3_ACCESS_KEY_ID="",
            DOCUMENTOS_TREINO_S3_SECRET_ACCESS_KEY="",
        ):
            nome = self.storage.save(
                "treino_1/v1/arquivo.pdf", ContentFile(b"%PDF-1.7")
            )
            self.assertTrue(self.storage.exists(nome))


@override_settings(**_R2_SETTINGS)
class R2DocumentoStorageTests(SimpleTestCase):
    def setUp(self):
        self.fake = FakeS3Client()
        patcher = patch(
            "core.storages._criar_cliente_s3", return_value=self.fake
        )
        self.criar_cliente = patcher.start()
        self.addCleanup(patcher.stop)
        self.storage = DocumentoPrivadoStorage()

    def _salvar(self, nome="treino_1/v1/arquivo.pdf", payload=b"%PDF-1.7"):
        return self.storage.save(nome, ContentFile(payload))

    def test_inicializacao_com_configuracao_valida(self):
        backend = self.storage._get_backend()

        self.assertIsInstance(backend, R2Storage)
        self.criar_cliente.assert_called_once()
        configuracao = self.criar_cliente.call_args.args[0]
        self.assertEqual(configuracao["bucket"], "bucket-de-teste")
        self.assertEqual(configuracao["region"], "auto")
        self.assertIs(backend.client, self.fake)

    def test_bucket_ausente_falha_com_mensagem_clara(self):
        with override_settings(DOCUMENTOS_TREINO_S3_BUCKET=""):
            with self.assertRaises(ImproperlyConfigured) as contexto:
                self.storage._get_backend()

        mensagem = str(contexto.exception)
        self.assertIn("DOCUMENTOS_TREINO_S3_BUCKET", mensagem)
        self.assertNotIn("segredo-de-teste", mensagem)

    def test_credenciais_ausentes_falham_com_mensagem_clara(self):
        with override_settings(
            DOCUMENTOS_TREINO_S3_ACCESS_KEY_ID="",
            DOCUMENTOS_TREINO_S3_SECRET_ACCESS_KEY="",
        ):
            with self.assertRaises(ImproperlyConfigured) as contexto:
                self.storage._get_backend()

        mensagem = str(contexto.exception)
        self.assertIn("DOCUMENTOS_TREINO_S3_ACCESS_KEY_ID", mensagem)
        self.assertIn("DOCUMENTOS_TREINO_S3_SECRET_ACCESS_KEY", mensagem)
        self.assertNotIn("segredo-de-teste", mensagem)

    def test_endpoint_invalido_falha(self):
        with override_settings(
            DEBUG=False,
            DOCUMENTOS_TREINO_S3_ENDPOINT_URL="http://endpoint-inseguro",
        ):
            with self.assertRaises(ImproperlyConfigured) as contexto:
                self.storage._get_backend()

        self.assertIn("DOCUMENTOS_TREINO_S3_ENDPOINT_URL", str(contexto.exception))

    def test_upload_binario(self):
        payload = b"%PDF-1.7\n" + bytes(range(32))
        nome = self._salvar(payload=payload)

        self.assertEqual(nome, "treino_1/v1/arquivo.pdf")
        self.assertEqual(len(self.fake.put_calls), 1)
        chamada = self.fake.put_calls[0]
        self.assertEqual(chamada["Bucket"], "bucket-de-teste")
        self.assertEqual(chamada["Key"], "treino_1/v1/arquivo.pdf")
        self.assertEqual(chamada["Body"], payload)
        self.assertEqual(chamada["ContentLength"], len(payload))
        self.assertEqual(chamada["ContentType"], "application/pdf")

    def test_prefixo_e_preservado(self):
        with override_settings(DOCUMENTOS_TREINO_S3_PREFIX="pdfs"):
            storage = DocumentoPrivadoStorage()
            nome = storage.save(
                "treino_1/v1/arquivo.pdf", ContentFile(b"%PDF-1.7")
            )

        self.assertEqual(nome, "treino_1/v1/arquivo.pdf")
        self.assertIn("pdfs/treino_1/v1/arquivo.pdf", self.fake.objects)

    def test_leitura(self):
        payload = b"%PDF-1.7\nleitura"
        nome = self._salvar(payload=payload)

        with self.storage.open(nome, "rb") as arquivo:
            self.assertEqual(arquivo.read(), payload)

        self.assertEqual(
            self.fake.get_calls, [("bucket-de-teste", nome)]
        )

    def test_existencia(self):
        self.assertFalse(self.storage.exists("treino_1/v1/inexistente.pdf"))
        nome = self._salvar()
        self.assertTrue(self.storage.exists(nome))

    def test_tamanho(self):
        payload = b"%PDF-1.7\ntamanho"
        nome = self._salvar(payload=payload)
        self.assertEqual(self.storage.size(nome), len(payload))

        with self.assertRaises(FileNotFoundError):
            self.storage.size("treino_1/v1/inexistente.pdf")

    def test_exclusao(self):
        nome = self._salvar()
        self.storage.delete(nome)

        self.assertFalse(self.storage.exists(nome))
        self.assertEqual(
            self.fake.delete_calls, [("bucket-de-teste", nome)]
        )

    def test_nao_sobrescreve_arquivo_existente(self):
        primeiro = self._salvar(payload=b"primeiro")
        segundo = self._salvar(payload=b"segundo")

        self.assertNotEqual(primeiro, segundo)
        self.assertEqual(self.fake.objects[primeiro], b"primeiro")
        self.assertEqual(self.fake.objects[segundo], b"segundo")

    def test_erro_de_upload_nao_mascara_falha(self):
        self.fake.fail_put = _client_error("AccessDenied", 403)
        with self.assertRaises(DocumentoStorageError) as contexto:
            self._salvar()

        self.assertNotIn("segredo-de-teste", str(contexto.exception))

    def test_erro_de_conexao_nao_mascara_falha(self):
        self.fake.fail_head = EndpointConnectionError(
            endpoint_url="https://conta-exemplo.r2.cloudflarestorage.com"
        )
        with self.assertRaises(DocumentoStorageError) as contexto:
            self.storage.exists("treino_1/v1/arquivo.pdf")

        self.assertNotIn("segredo-de-teste", str(contexto.exception))

    def test_erro_de_leitura_nao_mascara_falha(self):
        nome = self._salvar()
        self.fake.fail_get = _client_error("AccessDenied", 403)
        with self.assertRaises(DocumentoStorageError):
            self.storage.open(nome, "rb")

    def test_erro_de_exclusao_nao_mascara_falha(self):
        nome = self._salvar()
        self.fake.fail_delete = _client_error("AccessDenied", 403)
        with self.assertRaises(DocumentoStorageError):
            self.storage.delete(nome)

    def test_nao_gera_url_publica(self):
        nome = self._salvar()
        with self.assertRaises(NotImplementedError):
            self.storage.url(nome)

    @override_settings(DOCUMENTOS_TREINO_S3_PREFIX="documentos")
    def test_iter_arquivos_respeita_prefixo_e_ignora_vizinhos(self):
        storage = DocumentoPrivadoStorage()
        storage.save(
            "treino_1/v1/arquivo.pdf", ContentFile(b"%PDF-1.7")
        )
        self.fake.objects["documentos2/vazamento.pdf"] = b"nao-listar"

        self.assertEqual(
            list(storage.iter_arquivos()),
            ["treino_1/v1/arquivo.pdf"],
        )


class DocumentoStorageModelTests(SimpleTestCase):
    def test_campo_do_documento_usa_o_storage_privado(self):
        campo = DocumentoTreino._meta.get_field("arquivo")

        self.assertIs(campo.storage, documento_storage)
        self.assertIsInstance(campo.storage, DocumentoPrivadoStorage)

    def test_deconstruct_permanece_compativel_com_a_migration_0019(self):
        caminho, args, kwargs = documento_storage.deconstruct()

        self.assertEqual(caminho, "core.storages.DocumentoPrivadoStorage")
        self.assertEqual(list(args), [])
        self.assertEqual(kwargs, {})

    def test_storage_de_gifs_nao_foi_substituido(self):
        campo_gif = VideoExercicio._meta.get_field("gif")
        campo_pdf = DocumentoTreino._meta.get_field("arquivo")

        self.assertIsNot(campo_gif.storage, campo_pdf.storage)
        self.assertNotIsInstance(campo_gif.storage, DocumentoPrivadoStorage)

    def test_backend_invalido_falha(self):
        with override_settings(DOCUMENTOS_TREINO_BACKEND="invalido"):
            with self.assertRaises(ImproperlyConfigured):
                DocumentoPrivadoStorage()._get_backend()
