"""Validação do ambiente de geração de PDFs (PDF-07.4B).

Estes testes exercitam o WeasyPrint real (sem mocks de renderização),
o template ``treino_pdf.html`` e o round-trip de um PDF gerado pelos
storages privados local e R2. O backend R2 usa um cliente S3 em memória;
nenhum teste acessa Cloudflare, Cloudinary ou a rede.
"""

import base64
import hashlib
import io
import os
import shutil
import tempfile
from datetime import datetime, timezone
from unittest.mock import patch

from botocore.exceptions import ClientError
from django.conf import settings
from django.core.files.base import ContentFile
from django.template.loader import render_to_string
from django.test import SimpleTestCase, override_settings
from PIL import Image

from core.services.processamento_midia import processar_midia_para_pdf
from core.storages import DocumentoPrivadoStorage, R2Storage

_R2_SETTINGS = dict(
    DOCUMENTOS_TREINO_BACKEND="r2",
    DOCUMENTOS_TREINO_S3_BUCKET="bucket-ambiente",
    DOCUMENTOS_TREINO_S3_ENDPOINT_URL=(
        "https://conta-exemplo.r2.cloudflarestorage.com"
    ),
    DOCUMENTOS_TREINO_S3_REGION="auto",
    DOCUMENTOS_TREINO_S3_ACCESS_KEY_ID="chave-ambiente",
    DOCUMENTOS_TREINO_S3_SECRET_ACCESS_KEY="segredo-ambiente",
    DOCUMENTOS_TREINO_S3_PREFIX="pdfs",
    DOCUMENTOS_TREINO_S3_ADDRESSING_STYLE="virtual",
    DOCUMENTOS_TREINO_S3_QUERYSTRING_AUTH=False,
)


def _gif_bytes():
    buffer = io.BytesIO()
    Image.new("RGB", (16, 16), (0, 255, 136)).save(buffer, format="GIF")
    return buffer.getvalue()


def _png_bytes():
    buffer = io.BytesIO()
    Image.new("RGB", (8, 8), (255, 255, 255)).save(buffer, format="PNG")
    return buffer.getvalue()


def _gerar_pdf(html="<h1>Fitflix</h1><p>PDF de teste</p>"):
    from weasyprint import HTML

    return HTML(string=html).write_pdf()


def _contexto_template():
    return {
        "treino": {
            "nome": "Treino Ambiente",
            "descricao": "Força",
            "criado_em_formatada": "13/12/2026",
        },
        "personal": {
            "nome": "Personal Ambiente",
            "email": "personal@example.com",
        },
        "aluno": {"nome": "Aluno Ambiente"},
        "data_emissao": "13/12/2026 10:00",
        "logo_url": "",
        "slogan": "TREINE • EVOLUA • SUPERE",
        "divisoes": [
            {
                "letter": "A",
                "nome": "A",
                "descricao": "Peito",
                "exercicios": [
                    {
                        "exercicio": {"nome": "Supino"},
                        "variacao": {"nome": "Supino reto"},
                        "series": 4,
                        "repeticoes": 10,
                        "carga": "40kg",
                        "descanso": 60,
                        "imagem_src": processar_midia_para_pdf(_gif_bytes()),
                    }
                ],
            }
        ],
    }


def _client_error(codigo="NoSuchKey", status=404):
    return ClientError(
        {
            "Error": {"Code": codigo, "Message": "erro simulado"},
            "ResponseMetadata": {"HTTPStatusCode": status},
        },
        "OperacaoSimulada",
    )


class FakeS3Client:
    """Cliente S3 mínimo para o round-trip R2, sem chamadas reais."""

    def __init__(self):
        self.objects = {}
        self.presign_calls = 0

    def head_object(self, Bucket, Key):
        if Key not in self.objects:
            raise _client_error()
        return {
            "ContentLength": len(self.objects[Key]),
            "LastModified": datetime.now(timezone.utc),
        }

    def get_object(self, Bucket, Key):
        if Key not in self.objects:
            raise _client_error()
        return {
            "Body": io.BytesIO(self.objects[Key]),
            "ContentLength": len(self.objects[Key]),
        }

    def put_object(self, **kwargs):
        key = kwargs["Key"]
        body = kwargs["Body"]
        if hasattr(body, "read"):
            body = body.read()
        self.objects[key] = bytes(body)
        return {}

    def delete_object(self, Bucket, Key):
        self.objects.pop(Key, None)
        return {}

    def generate_presigned_url(self, *args, **kwargs):
        self.presign_calls += 1
        raise AssertionError("URLs pré-assinadas não devem ser geradas.")


class WeasyPrintAmbienteTests(SimpleTestCase):
    def test_importacao_e_renderizacao_minima(self):
        import weasyprint

        self.assertTrue(weasyprint.__version__)
        pdf = _gerar_pdf()
        self.assertTrue(pdf.startswith(b"%PDF"))
        self.assertGreater(len(pdf), 1000)

    def test_template_real_gera_pdf_com_css_e_data_uri(self):
        html = render_to_string("core/treino_pdf.html", _contexto_template())

        self.assertIn("Treino Ambiente", html)
        self.assertIn("Aluno Ambiente", html)
        self.assertIn("data:image/png;base64,", html)
        self.assertIn("Liberation Sans", html)

        from weasyprint import HTML

        pdf = HTML(string=html, base_url=str(settings.BASE_DIR)).write_pdf()
        self.assertTrue(pdf.startswith(b"%PDF"))
        self.assertGreater(len(pdf), 1000)

    def test_gif_valido_vira_data_uri_png(self):
        src = processar_midia_para_pdf(_gif_bytes())

        self.assertTrue(src.startswith("data:image/png;base64,"))
        dados = base64.b64decode(src.split(",", 1)[1])
        with Image.open(io.BytesIO(dados)) as imagem:
            self.assertEqual(imagem.format, "PNG")
            self.assertEqual(imagem.size, (16, 16))

    def test_png_disponivel_vira_data_uri(self):
        src = processar_midia_para_pdf(_png_bytes())

        self.assertTrue(src.startswith("data:image/png;base64,"))
        dados = base64.b64decode(src.split(",", 1)[1])
        with Image.open(io.BytesIO(dados)) as imagem:
            self.assertEqual(imagem.format, "PNG")

    def test_midia_ausente_ou_invalida_retorna_vazio(self):
        self.assertEqual(processar_midia_para_pdf(None), "")
        self.assertEqual(processar_midia_para_pdf(b""), "")
        self.assertEqual(processar_midia_para_pdf(b"nao-e-uma-imagem"), "")


class LocalPdfAmbienteTests(SimpleTestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="fitflix-pdf-ambiente-local-")
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.override = override_settings(
            DOCUMENTOS_TREINO_BACKEND="local",
            DOCUMENTOS_TREINO_ROOT=self.root,
            MEDIA_ROOT=os.path.join(self.root, "media"),
        )
        self.override.enable()
        self.addCleanup(self.override.disable)
        self.storage = DocumentoPrivadoStorage()

    def test_pdf_real_sobrevive_ao_round_trip_local(self):
        pdf = _gerar_pdf()
        nome = self.storage.save(
            "ambiente/treino.pdf", ContentFile(pdf)
        )

        self.assertTrue(self.storage.exists(nome))
        self.assertEqual(self.storage.size(nome), len(pdf))
        with self.storage.open(nome, "rb") as arquivo:
            lido = arquivo.read()
        self.assertEqual(lido, pdf)
        self.assertEqual(
            hashlib.sha256(lido).hexdigest(),
            hashlib.sha256(pdf).hexdigest(),
        )

        caminho = self.storage.path(nome)
        self.assertFalse(
            os.path.abspath(caminho).startswith(
                os.path.abspath(settings.MEDIA_ROOT) + os.sep
            )
        )
        with self.assertRaises(NotImplementedError):
            self.storage.url(nome)

        self.storage.delete(nome)
        self.assertFalse(self.storage.exists(nome))


@override_settings(**_R2_SETTINGS)
class R2PdfAmbienteTests(SimpleTestCase):
    def setUp(self):
        self.fake = FakeS3Client()
        patcher = patch(
            "core.storages._criar_cliente_s3", return_value=self.fake
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        self.storage = DocumentoPrivadoStorage()

    def test_pdf_real_sobrevive_ao_round_trip_r2_mockado(self):
        pdf = _gerar_pdf()
        nome = self.storage.save(
            "ambiente/treino.pdf", ContentFile(pdf)
        )

        chave = "pdfs/ambiente/treino.pdf"
        self.assertIn(chave, self.fake.objects)
        self.assertEqual(self.fake.objects[chave], pdf)
        self.assertTrue(self.storage.exists(nome))
        self.assertEqual(self.storage.size(nome), len(pdf))

        with self.storage.open(nome, "rb") as arquivo:
            lido = arquivo.read()
        self.assertEqual(lido, pdf)
        self.assertEqual(
            hashlib.sha256(lido).hexdigest(),
            hashlib.sha256(pdf).hexdigest(),
        )

        with self.assertRaises(NotImplementedError):
            self.storage.url(nome)
        with self.assertRaises(NotImplementedError):
            self.storage.path(nome)
        self.assertEqual(self.fake.presign_calls, 0)

        self.storage.delete(nome)
        self.assertNotIn(chave, self.fake.objects)

    def test_storage_r2_e_usado_pelo_dispatcher(self):
        backend = self.storage._get_backend()
        self.assertIsInstance(backend, R2Storage)
        self.assertIs(backend.client, self.fake)
