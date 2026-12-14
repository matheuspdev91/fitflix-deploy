"""Testes da missão PDF-07.2 — snapshot imutável e geração real de PDF.

Cobrem:
- criação e imutabilidade do snapshot (TreinoVersao);
- conteúdo mínimo e ausência de PII desnecessária;
- geração, hash, tamanho e persistência do DocumentoTreino;
- reutilização de versão e nova emissão após edição;
- falhas de renderização/storage sem registros incompletos;
- fallback de mídia (GIF válido, ausente, corrompido e erro do storage);
- permissões da rota de emissão e do download privado.

Nenhum teste depende de Cloudinary ou de qualquer serviço externo real.
"""

import hashlib
import os
import shutil
import tempfile
from datetime import datetime
from io import BytesIO
from unittest.mock import patch

from PIL import Image
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from core.models import (
    Aluno,
    Assinatura,
    DocumentoTreino,
    DivisaoTreino,
    ExercicioTreino,
    GrupoMuscular,
    Treino,
    TreinoVersao,
    VariacaoExercicio,
    VideoExercicio,
)
from core.services.documento_treino_service import (
    DocumentoTreinoService,
    GeracaoDocumentoError,
)
from core.storages import DocumentoPrivadoStorage

FITFLIX_TRIAL_LAUNCH_AT_FIXED = datetime(
    2020, 1, 1, 0, 0, tzinfo=timezone.get_fixed_timezone(0)
)

_TEMP_ROOT = tempfile.mkdtemp(prefix="fitflix-pdf-07-2-")
_TEST_SETTINGS = dict(
    DOCUMENTOS_TREINO_BACKEND="local",
    DOCUMENTOS_TREINO_ROOT=os.path.join(_TEMP_ROOT, "documentos"),
    MEDIA_ROOT=os.path.join(_TEMP_ROOT, "media"),
    FITFLIX_TRIAL_LAUNCH_AT=FITFLIX_TRIAL_LAUNCH_AT_FIXED,
)


def tearDownModule():
    shutil.rmtree(_TEMP_ROOT, ignore_errors=True)


def _gif_bytes():
    buffer = BytesIO()
    Image.new("RGB", (16, 16), (0, 255, 136)).save(buffer, format="GIF")
    return buffer.getvalue()


def _gif_upload(nome="exercicio.gif"):
    return SimpleUploadedFile(nome, _gif_bytes(), content_type="image/gif")


class _BasePdfTestCase(TestCase):
    """Fixtures comuns: personal com assinatura ACTIVE, aluno e treino."""

    def setUp(self):
        User = get_user_model()
        self.personal = User.objects.create_user(
            username="personal-pdf072@example.com",
            email="personal-pdf072@example.com",
            password="SenhaTeste123",
            tipo_usuario="PERSONAL",
            first_name="Personal",
            last_name="Teste",
            date_joined=timezone.now(),
        )
        Assinatura.objects.create(
            usuario=self.personal,
            asaas_subscription_id="sub-pdf072-personal",
            plano="MENSAL",
            status="ACTIVE",
        )

        self.aluno_user = User.objects.create_user(
            username="aluno-pdf072@example.com",
            email="aluno-pdf072@example.com",
            password="SenhaTeste123",
            tipo_usuario="ALUNO",
        )
        self.aluno = Aluno.objects.create(
            personal=self.personal,
            user=self.aluno_user,
            nome="Aluno PDF 07.2",
            telefone="11999999999",
            data_nascimento="1990-05-10",
            objetivo="Hipertrofia",
            observacoes="Observação privada",
        )
        self.treino = Treino.objects.create(
            aluno=self.aluno,
            nome="Treino PDF 07.2",
            descricao="Treino de força",
        )
        self.divisao = DivisaoTreino.objects.create(
            treino=self.treino,
            nome="A",
            descricao="Peito e tríceps",
            ordem=1,
        )
        self.grupo = GrupoMuscular.objects.create(nome="Peito PDF 07.2")
        self.video = VideoExercicio.objects.create(
            nome="Supino PDF 07.2",
            grupo_muscular=self.grupo,
            gif=_gif_upload(),
        )
        self.variacao = VariacaoExercicio.objects.create(
            exercicio=self.video,
            nome="Supino reto PDF 07.2",
            grupo_muscular=self.grupo,
        )
        self.exercicio_treino = ExercicioTreino.objects.create(
            treino=self.treino,
            divisao=self.divisao,
            exercicio=self.video,
            variacao=self.variacao,
            series=4,
            repeticoes=10,
            descanso=60,
            carga="40kg",
            ordem=1,
        )
        self.service = DocumentoTreinoService()

    def _emitir(self, usuario=None):
        return self.service.emitir_documento(
            treino=self.treino, usuario=usuario or self.personal
        )

    @staticmethod
    def _ler_arquivo(documento):
        with documento.arquivo.open("rb") as arquivo:
            return arquivo.read()


@override_settings(**_TEST_SETTINGS)
class SnapshotTests(_BasePdfTestCase):
    def test_primeira_emissao_cria_versao_e_documento_validos(self):
        documento, criou = self._emitir()

        self.assertTrue(criou)
        self.assertEqual(TreinoVersao.objects.count(), 1)
        self.assertEqual(DocumentoTreino.objects.count(), 1)
        versao = documento.versao
        self.assertEqual(versao.numero, 1)
        self.assertEqual(versao.treino_id, self.treino.id)
        self.assertEqual(versao.criado_por_id, self.personal.id)
        self.assertEqual(documento.status, DocumentoTreino.STATUS_PRONTO)

        pdf = self._ler_arquivo(documento)
        self.assertTrue(pdf.startswith(b"%PDF"))
        self.assertGreater(len(pdf), 1000)
        self.assertEqual(hashlib.sha256(pdf).hexdigest(), documento.hash_arquivo)
        self.assertEqual(len(pdf), documento.tamanho)

    def test_hash_do_conteudo_corresponde_ao_json_persistido(self):
        documento, _ = self._emitir()
        versao = documento.versao
        self.assertEqual(
            self.service._hash(versao.conteudo), versao.hash
        )

    def test_html_do_pdf_renderiza_os_dados_do_snapshot(self):
        from django.template.loader import render_to_string

        documento, _ = self._emitir()
        conteudo = documento.versao.conteudo
        html = render_to_string("core/treino_pdf.html", conteudo)

        self.assertIn("Treino PDF 07.2", html)
        self.assertIn("Aluno PDF 07.2", html)
        self.assertIn("Supino reto PDF 07.2", html)
        self.assertIn("40kg", html)
        self.assertIn("data:image/png;base64,", html)

    def test_conteudo_do_snapshot_esta_completo(self):
        documento, _ = self._emitir()
        conteudo = documento.versao.conteudo

        self.assertEqual(conteudo["treino"]["nome"], "Treino PDF 07.2")
        self.assertEqual(conteudo["personal"]["nome"], "Personal Teste")
        self.assertEqual(conteudo["aluno"]["nome"], "Aluno PDF 07.2")
        self.assertTrue(conteudo["data_emissao"])
        self.assertEqual(len(conteudo["divisoes"]), 1)

        divisao = conteudo["divisoes"][0]
        self.assertEqual(divisao["nome"], "A")
        self.assertEqual(divisao["letter"], "A")
        self.assertEqual(len(divisao["exercicios"]), 1)

        item = divisao["exercicios"][0]
        self.assertEqual(item["series"], 4)
        self.assertEqual(item["repeticoes"], 10)
        self.assertEqual(item["descanso"], 60)
        self.assertEqual(item["carga"], "40kg")
        self.assertEqual(item["exercicio"]["nome"], "Supino PDF 07.2")
        self.assertEqual(item["variacao"]["nome"], "Supino reto PDF 07.2")
        self.assertTrue(item["imagem_src"].startswith("data:image/png;base64,"))

    def test_snapshot_nao_inclui_pii_desnecessaria(self):
        documento, _ = self._emitir()
        conteudo = documento.versao.conteudo

        self.assertEqual(set(conteudo["aluno"].keys()), {"nome"})
        serializado = str(conteudo)
        self.assertNotIn("11999999999", serializado)
        self.assertNotIn("1990-05-10", serializado)
        self.assertNotIn("Observação privada", serializado)
        self.assertNotIn("Hipertrofia", serializado)

    def test_reemissao_sem_mudancas_reutiliza_mesma_versao(self):
        documento_1, criou_1 = self._emitir()
        documento_2, criou_2 = self._emitir()

        self.assertTrue(criou_1)
        self.assertFalse(criou_2)
        self.assertEqual(documento_1.id, documento_2.id)
        self.assertEqual(TreinoVersao.objects.count(), 1)
        self.assertEqual(DocumentoTreino.objects.count(), 1)

    def test_edicao_do_treino_cria_nova_versao_e_preserva_anterior(self):
        documento_1, _ = self._emitir()
        versao_1 = documento_1.versao
        hash_1 = versao_1.hash
        conteudo_1 = dict(versao_1.conteudo)
        pdf_1 = self._ler_arquivo(documento_1)

        # Edita o treino vivo depois da emissão.
        self.treino.nome = "Treino PDF 07.2 editado"
        self.treino.save(update_fields=["nome"])
        self.exercicio_treino.series = 5
        self.exercicio_treino.save(update_fields=["series"])

        documento_2, criou_2 = self._emitir()
        self.assertTrue(criou_2)
        self.assertEqual(documento_2.versao.numero, 2)
        self.assertEqual(TreinoVersao.objects.count(), 2)

        versao_1.refresh_from_db()
        documento_1.refresh_from_db()
        self.assertEqual(versao_1.hash, hash_1)
        self.assertEqual(versao_1.conteudo, conteudo_1)
        self.assertEqual(self._ler_arquivo(documento_1), pdf_1)
        self.assertNotEqual(documento_2.versao.hash, hash_1)
        self.assertEqual(
            documento_2.versao.conteudo["divisoes"][0]["exercicios"][0][
                "series"
            ],
            5,
        )

    def test_documento_atual_reflete_apenas_estado_nao_editado(self):
        documento, _ = self._emitir()
        self.assertEqual(self.service.documento_atual(self.treino).id, documento.id)

        self.exercicio_treino.repeticoes = 12
        self.exercicio_treino.save(update_fields=["repeticoes"])
        self.assertIsNone(self.service.documento_atual(self.treino))

        documento_novo, _ = self._emitir()
        atual = self.service.documento_atual(self.treino)
        self.assertEqual(atual.id, documento_novo.id)
        self.assertEqual(documento_novo.versao.numero, 2)

    def test_snapshot_persistido_e_imutavel(self):
        documento, _ = self._emitir()
        versao = documento.versao
        versao.conteudo["treino"]["nome"] = "Alteração indevida"
        with self.assertRaises(ValidationError):
            versao.save()

    def test_exercicio_sem_divisao_entra_em_secao_sintetica(self):
        solto = ExercicioTreino.objects.create(
            treino=self.treino,
            divisao=None,
            exercicio=self.video,
            variacao=self.variacao,
            series=2,
            repeticoes=20,
            descanso=30,
            carga="",
            ordem=2,
        )
        documento, _ = self._emitir()
        divisoes = documento.versao.conteudo["divisoes"]
        self.assertEqual(len(divisoes), 2)
        self.assertTrue(divisoes[1]["sintetica"])
        self.assertEqual(divisoes[1]["exercicios"][0]["id"], solto.id)


@override_settings(**_TEST_SETTINGS)
class PdfFalhasTests(_BasePdfTestCase):
    def test_falha_de_renderizacao_nao_cria_registros(self):
        with patch.object(
            self.service,
            "_renderizar_pdf",
            side_effect=GeracaoDocumentoError("falha simulada"),
        ):
            with self.assertRaises(GeracaoDocumentoError):
                self._emitir()

        self.assertEqual(TreinoVersao.objects.count(), 0)
        self.assertEqual(DocumentoTreino.objects.count(), 0)

    def test_pdf_vazio_ou_invalido_e_rejeitado(self):
        with patch("weasyprint.HTML") as html_falso:
            html_falso.return_value.write_pdf.return_value = b""
            with self.assertRaises(GeracaoDocumentoError):
                self.service._renderizar_pdf({"treino": {}})

    def test_falha_de_storage_nao_deixa_registros_incompletos(self):
        with patch(
            "core.storages.DocumentoPrivadoStorage.save",
            side_effect=OSError("storage indisponível"),
        ):
            with self.assertRaises(GeracaoDocumentoError):
                self._emitir()

        self.assertEqual(TreinoVersao.objects.count(), 0)
        self.assertEqual(DocumentoTreino.objects.count(), 0)

    def test_reemissao_repara_arquivo_ausente_sem_criar_nova_versao(self):
        documento, _ = self._emitir()
        caminho = documento.arquivo.path
        os.remove(caminho)
        self.assertFalse(os.path.exists(caminho))

        documento_reparado, criou = self._emitir()

        self.assertFalse(criou)
        self.assertEqual(documento_reparado.id, documento.id)
        self.assertEqual(TreinoVersao.objects.count(), 1)
        self.assertEqual(DocumentoTreino.objects.count(), 1)
        self.assertTrue(
            self._ler_arquivo(documento_reparado).startswith(b"%PDF")
        )
        self.assertEqual(
            hashlib.sha256(self._ler_arquivo(documento_reparado)).hexdigest(),
            documento_reparado.hash_arquivo,
        )

    def test_storage_privado_nao_expoe_url_publica(self):
        documento, _ = self._emitir()
        storage = documento.arquivo.storage
        self.assertIsInstance(storage, DocumentoPrivadoStorage)
        with self.assertRaises(NotImplementedError):
            storage.url(documento.arquivo.name)

    def test_arquivo_persistido_em_diretorio_fora_de_media(self):
        documento, _ = self._emitir()
        caminho = documento.arquivo.path
        self.assertTrue(os.path.exists(caminho))
        self.assertTrue(
            os.path.abspath(caminho).startswith(
                os.path.abspath(_TEST_SETTINGS["DOCUMENTOS_TREINO_ROOT"])
            )
        )
        self.assertFalse(
            os.path.abspath(caminho).startswith(
                os.path.abspath(_TEST_SETTINGS["MEDIA_ROOT"])
            )
        )


@override_settings(**_TEST_SETTINGS)
class MidiaFallbackTests(_BasePdfTestCase):
    def test_gif_valido_vira_data_uri_png(self):
        documento, _ = self._emitir()
        item = documento.versao.conteudo["divisoes"][0]["exercicios"][0]
        self.assertTrue(item["imagem_src"].startswith("data:image/png;base64,"))

    def test_gif_ausente_usa_placeholder_vazio(self):
        self.video.gif = ""
        self.video.save(update_fields=["gif"])
        self.variacao.gif = None
        self.variacao.save(update_fields=["gif"])

        documento, _ = self._emitir()
        item = documento.versao.conteudo["divisoes"][0]["exercicios"][0]
        self.assertEqual(item["imagem_src"], "")

    def test_gif_corrompido_nao_derruba_geracao(self):
        self.video.gif = SimpleUploadedFile(
            "corrompido.gif", b"isto-nao-e-um-gif", content_type="image/gif"
        )
        self.video.save(update_fields=["gif"])

        documento, _ = self._emitir()
        item = documento.versao.conteudo["divisoes"][0]["exercicios"][0]
        self.assertEqual(item["imagem_src"], "")
        self.assertTrue(self._ler_arquivo(documento).startswith(b"%PDF"))

    def test_cloudinary_indisponivel_nao_derruba_geracao(self):
        with patch(
            "core.services.documento_treino_service.processar_midia_para_pdf",
            side_effect=RuntimeError("Cloudinary indisponível"),
        ):
            documento, _ = self._emitir()

        item = documento.versao.conteudo["divisoes"][0]["exercicios"][0]
        self.assertEqual(item["imagem_src"], "")
        self.assertTrue(self._ler_arquivo(documento).startswith(b"%PDF"))


@override_settings(**_TEST_SETTINGS)
class PdfViewSecurityTests(_BasePdfTestCase):
    def _url_emissao(self):
        return reverse("core:treino_pdf", args=[self.treino.id])

    def _url_documento(self, documento):
        return reverse(
            "core:treino_pdf_documento",
            args=[self.treino.id, documento.id],
        )

    def test_personal_proprietario_emite_e_baixa(self):
        self.client.force_login(self.personal)

        resposta = self.client.post(self._url_emissao())
        self.assertEqual(resposta.status_code, 302)
        documento = DocumentoTreino.objects.get()
        self.assertEqual(resposta.url, self._url_documento(documento))

        download = self.client.get(resposta.url)
        self.assertEqual(download.status_code, 200)
        self.assertEqual(download["Content-Type"], "application/pdf")
        self.assertIn("attachment;", download["Content-Disposition"])
        self.assertEqual(download["X-Robots-Tag"], "noindex, nofollow")
        self.assertEqual(
            b"".join(download.streaming_content),
            self._ler_arquivo(documento),
        )

    def test_get_sem_pdf_redireciona_para_editor(self):
        self.client.force_login(self.personal)
        resposta = self.client.get(self._url_emissao())
        self.assertEqual(resposta.status_code, 302)
        self.assertEqual(
            resposta.url,
            reverse("core:editar_treino", args=[self.treino.id]),
        )

    def test_get_com_pdf_atual_baixa_documento(self):
        self.client.force_login(self.personal)
        self.client.post(self._url_emissao())
        documento = DocumentoTreino.objects.get()

        resposta = self.client.get(self._url_emissao())
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(
            b"".join(resposta.streaming_content),
            self._ler_arquivo(documento),
        )

    def test_personal_de_outro_usuario_nao_acessa(self):
        User = get_user_model()
        outro = User.objects.create_user(
            username="outro-personal-pdf072@example.com",
            email="outro-personal-pdf072@example.com",
            password="SenhaTeste123",
            tipo_usuario="PERSONAL",
            date_joined=timezone.now(),
        )
        Assinatura.objects.create(
            usuario=outro,
            asaas_subscription_id="sub-pdf072-outro",
            plano="MENSAL",
            status="ACTIVE",
        )
        self.client.force_login(outro)

        self.assertEqual(self.client.post(self._url_emissao()).status_code, 404)

    def test_aluno_nao_pode_emitir_nem_baixar(self):
        self.client.force_login(self.aluno_user)
        self.assertEqual(self.client.post(self._url_emissao()).status_code, 403)

        documento, _ = self._emitir()
        self.assertEqual(
            self.client.get(self._url_documento(documento)).status_code, 403
        )

    def test_anonimo_e_redirecionado_para_login(self):
        resposta = self.client.post(self._url_emissao())
        self.assertEqual(resposta.status_code, 302)
        self.assertIn("/login/", resposta.url)

    def test_personal_sem_entitlement_nao_pode_emitir(self):
        User = get_user_model()
        sem_acesso = User.objects.create_user(
            username="sem-acesso-pdf072@example.com",
            email="sem-acesso-pdf072@example.com",
            password="SenhaTeste123",
            tipo_usuario="PERSONAL",
            date_joined=timezone.now(),
        )
        aluno_user = User.objects.create_user(
            username="aluno-sem-acesso-pdf072@example.com",
            email="aluno-sem-acesso-pdf072@example.com",
            password="SenhaTeste123",
            tipo_usuario="ALUNO",
        )
        aluno = Aluno.objects.create(
            personal=sem_acesso,
            user=aluno_user,
            nome="Aluno sem acesso",
            data_nascimento="2000-01-01",
        )
        treino = Treino.objects.create(
            aluno=aluno, nome="Treino sem acesso", descricao=""
        )

        self.client.force_login(sem_acesso)
        resposta = self.client.post(
            reverse("core:treino_pdf", args=[treino.id])
        )
        self.assertEqual(resposta.status_code, 403)
        self.assertEqual(DocumentoTreino.objects.count(), 0)

    def test_documento_antigo_continua_baixavel_apos_edicao(self):
        self.client.force_login(self.personal)
        self.client.post(self._url_emissao())
        documento_1 = DocumentoTreino.objects.get()
        pdf_1 = self._ler_arquivo(documento_1)

        self.exercicio_treino.series = 8
        self.exercicio_treino.save(update_fields=["series"])
        self.client.post(self._url_emissao())
        self.assertEqual(DocumentoTreino.objects.count(), 2)

        resposta = self.client.get(self._url_documento(documento_1))
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(b"".join(resposta.streaming_content), pdf_1)

    def test_editor_exibe_estado_do_pdf(self):
        self.client.force_login(self.personal)
        url_editor = reverse("core:editar_treino", args=[self.treino.id])

        sem_pdf = self.client.get(url_editor)
        self.assertEqual(sem_pdf.status_code, 200)
        self.assertContains(sem_pdf, "Gerar PDF")

        self.client.post(self._url_emissao())
        com_pdf = self.client.get(url_editor)
        self.assertContains(com_pdf, "Baixar PDF v1")

        self.exercicio_treino.series = 6
        self.exercicio_treino.save(update_fields=["series"])
        desatualizado = self.client.get(url_editor)
        self.assertContains(desatualizado, "Gerar nova versão")
