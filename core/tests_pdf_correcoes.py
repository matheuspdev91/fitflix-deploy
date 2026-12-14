"""Testes das correções PDF-08.1.

Cobrem integridade do download, concorrência simulada, ciclo de vida dos
arquivos, falhas de reparo e reconciliação. O teste de concorrência real é
explicitamente condicionado a PostgreSQL.
"""

import hashlib
import os
import shutil
import tempfile
import threading
import time
from datetime import datetime
from io import BytesIO, StringIO
from unittest import skipUnless
from unittest.mock import patch

from PIL import Image
from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection, transaction
from django.test import TestCase, TransactionTestCase, override_settings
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
    ConflitoVersaoError,
    DocumentoTreinoService,
    GeracaoDocumentoError,
)
from core.storages import documento_storage

FITFLIX_TRIAL_LAUNCH_AT_FIXED = datetime(
    2020, 1, 1, 0, 0, tzinfo=timezone.get_fixed_timezone(0)
)

_TEMP_ROOT = tempfile.mkdtemp(prefix="fitflix-pdf-08-1-")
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


class _FixturesMixin:
    def _criar_fixtures(self):
        # Cada teste usa a mesma raiz temporária; limpa arquivos do teste
        # anterior para que contagens de órfãos sejam determinísticas.
        shutil.rmtree(_TEST_SETTINGS["DOCUMENTOS_TREINO_ROOT"], ignore_errors=True)
        User = get_user_model()
        self.personal = User.objects.create_user(
            username="personal-pdf081@example.com",
            email="personal-pdf081@example.com",
            password="SenhaTeste123",
            tipo_usuario="PERSONAL",
            first_name="Personal",
            last_name="Teste 081",
            date_joined=timezone.now(),
        )
        Assinatura.objects.create(
            usuario=self.personal,
            asaas_subscription_id="sub-pdf081-personal",
            plano="MENSAL",
            status="ACTIVE",
        )
        self.aluno_user = User.objects.create_user(
            username="aluno-pdf081@example.com",
            email="aluno-pdf081@example.com",
            password="SenhaTeste123",
            tipo_usuario="ALUNO",
        )
        self.aluno = Aluno.objects.create(
            personal=self.personal,
            user=self.aluno_user,
            nome="Aluno PDF 08.1",
            telefone="11999999999",
            data_nascimento="1990-05-10",
            objetivo="Hipertrofia",
            observacoes="Observação privada",
        )
        self.treino = Treino.objects.create(
            aluno=self.aluno,
            nome="Treino PDF 08.1",
            descricao="Treino de força",
        )
        self.divisao = DivisaoTreino.objects.create(
            treino=self.treino,
            nome="A",
            descricao="Peito",
            ordem=1,
        )
        self.grupo = GrupoMuscular.objects.create(nome="Peito PDF 08.1")
        self.video = VideoExercicio.objects.create(
            nome="Supino PDF 08.1",
            grupo_muscular=self.grupo,
            gif=_gif_upload(),
        )
        self.variacao = VariacaoExercicio.objects.create(
            exercicio=self.video,
            nome="Supino reto PDF 08.1",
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

    def _emitir(self):
        return self.service.emitir_documento(
            treino=self.treino, usuario=self.personal
        )

    def _ler_arquivo(self, documento):
        with documento.arquivo.open("rb") as arquivo:
            return arquivo.read()


class _BasePdfTestCase(_FixturesMixin, TestCase):
    def setUp(self):
        self._criar_fixtures()


class _BaseLifecycleTestCase(_FixturesMixin, TransactionTestCase):
    def setUp(self):
        self._criar_fixtures()


class _BaseConcorrenciaTestCase(_FixturesMixin, TransactionTestCase):
    """Fixtures commitadas para que threads com conexões próprias as enxerguem.

    ``TransactionTestCase`` não envolve o teste em uma transação, então os
    registros criados em ``setUp`` estão visíveis para qualquer conexão
    aberta pelas threads. Isso é requisito para validar contenção real de
    locks no PostgreSQL.
    """

    def setUp(self):
        self._criar_fixtures()


@override_settings(**_TEST_SETTINGS)
class IntegridadeDownloadTests(_BasePdfTestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.personal)
        self.documento, _ = self._emitir()
        self.url = reverse(
            "core:treino_pdf_documento",
            args=[self.treino.id, self.documento.id],
        )
        self.caminho = self.documento.arquivo.path

    def test_documento_integro_e_entregue(self):
        resposta = self.client.get(self.url)

        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta["Content-Type"], "application/pdf")
        self.assertEqual(resposta["X-Robots-Tag"], "noindex, nofollow")
        self.assertEqual(
            b"".join(resposta.streaming_content),
            self._ler_arquivo(self.documento),
        )

    def test_bytes_alterados_sao_recusados(self):
        original = self._ler_arquivo(self.documento)
        with open(self.caminho, "wb") as arquivo:
            arquivo.write(b"X" * len(original))

        resposta = self.client.get(self.url)
        self.assertEqual(resposta.status_code, 500)
        self.assertIn("indisponível", resposta.content.decode().lower())

    def test_arquivo_truncado_e_recusado(self):
        original = self._ler_arquivo(self.documento)
        with open(self.caminho, "wb") as arquivo:
            arquivo.write(original[: len(original) // 2])

        resposta = self.client.get(self.url)
        self.assertEqual(resposta.status_code, 500)

    def test_hash_divergente_e_recusado_sem_sobrescrever(self):
        hash_original = self.documento.hash_arquivo
        DocumentoTreino.objects.filter(pk=self.documento.pk).update(
            hash_arquivo="0" * 64
        )

        resposta = self.client.get(self.url)
        self.assertEqual(resposta.status_code, 500)

        self.documento.refresh_from_db()
        self.assertEqual(self.documento.hash_arquivo, "0" * 64)
        self.assertNotEqual(hash_original, self.documento.hash_arquivo)

    def test_tamanho_divergente_e_recusado(self):
        DocumentoTreino.objects.filter(pk=self.documento.pk).update(
            tamanho=self.documento.tamanho + 1
        )

        resposta = self.client.get(self.url)
        self.assertEqual(resposta.status_code, 500)

    def test_arquivo_ausente_retorna_404(self):
        os.remove(self.caminho)

        resposta = self.client.get(self.url)
        self.assertEqual(resposta.status_code, 404)

    def test_falha_de_leitura_do_storage_retorna_503(self):
        with patch.object(
            documento_storage,
            "open",
            side_effect=OSError("detalhe-interno-do-storage"),
        ):
            resposta = self.client.get(self.url)

        self.assertEqual(resposta.status_code, 503)
        corpo = resposta.content.decode().lower()
        self.assertNotIn("detalhe-interno", corpo)
        self.assertNotIn("storage", corpo)

    def test_falha_de_leitura_nao_expoe_caminho(self):
        with patch.object(
            documento_storage,
            "open",
            side_effect=OSError(self.caminho),
        ):
            resposta = self.client.get(self.url)

        self.assertEqual(resposta.status_code, 503)
        self.assertNotIn(self.caminho, resposta.content.decode())

    def test_reemissao_repara_arquivo_corrompido_sem_nova_versao(self):
        original = self._ler_arquivo(self.documento)
        conteudo_snapshot = self.documento.versao.conteudo
        hash_snapshot = self.documento.versao.hash
        with open(self.caminho, "wb") as arquivo:
            arquivo.write(b"X" * len(original))

        documento, criou = self._emitir()

        self.assertFalse(criou)
        self.assertEqual(documento.id, self.documento.id)
        self.assertEqual(TreinoVersao.objects.count(), 1)
        self.assertEqual(DocumentoTreino.objects.count(), 1)
        pdf = self._ler_arquivo(documento)
        self.assertTrue(pdf.startswith(b"%PDF"))
        self.assertEqual(
            hashlib.sha256(pdf).hexdigest(), documento.hash_arquivo
        )
        self.documento.versao.refresh_from_db()
        self.assertEqual(self.documento.versao.conteudo, conteudo_snapshot)
        self.assertEqual(self.documento.versao.hash, hash_snapshot)


@override_settings(**_TEST_SETTINGS)
class ConcorenciaSimuladaTests(_BaseConcorrenciaTestCase):
    def test_conflito_de_versao_reconsulta_e_reutiliza(self):
        original = DocumentoTreinoService._persistir_nova_versao
        chamadas = {"n": 0}

        def lado(self, treino, assinatura, conteudo, hash_conteudo,
                 pdf_bytes, usuario):
            if chamadas["n"] == 0:
                chamadas["n"] += 1
                # Simula outra requisição que venceu a corrida.
                versao = TreinoVersao.objects.create(
                    treino=treino,
                    numero=1,
                    conteudo=conteudo,
                    hash=hash_conteudo,
                    assinatura_conteudo=assinatura,
                    criado_por=usuario,
                )
                self._persistir_documento(versao, pdf_bytes, usuario)
                raise ConflitoVersaoError
            return original(
                self, treino, assinatura, conteudo, hash_conteudo,
                pdf_bytes, usuario
            )

        with patch.object(
            DocumentoTreinoService, "_persistir_nova_versao", lado
        ):
            documento, criou = self._emitir()

        self.assertFalse(criou)
        self.assertEqual(TreinoVersao.objects.count(), 1)
        self.assertEqual(DocumentoTreino.objects.count(), 1)
        self.assertEqual(documento.id, DocumentoTreino.objects.get().id)
        self.assertEqual(chamadas["n"], 1)

    @skipUnless(
        connection.vendor == "postgresql",
        "Concorrência real exige PostgreSQL; SQLite não a reproduz.",
    )
    def test_duas_emissoes_concorrentes_postgresql(self):
        """Duas conexões independentes emitem o mesmo treino simultaneamente.

        A barreira garante que ambas as threads atravessem o ponto de partida
        antes de qualquer emissão. Cada thread abre e fecha a própria conexão
        e informa o ``pg_backend_pid`` usado, comprovando conexões distintas.
        Valida ainda que apenas uma versão/documento é criada e que a outra
        requisição reutiliza exatamente o mesmo documento, sem deadlock.
        """
        from concurrent.futures import ThreadPoolExecutor

        from django.db import close_old_connections, connections

        barreira = threading.Barrier(2)
        resultados = []
        trava = threading.Lock()
        treino_id = self.treino.pk
        personal_id = self.personal.pk

        def emitir(indice):
            close_old_connections()
            conexao = connections["default"]
            resultado = {
                "indice": indice,
                "pid": None,
                "inicio": None,
                "fim": None,
                "documento_id": None,
                "criou": None,
                "erro": None,
            }
            try:
                conexao.ensure_connection()
                with conexao.cursor() as cursor:
                    cursor.execute("SELECT pg_backend_pid()")
                    resultado["pid"] = cursor.fetchone()[0]

                treino = Treino.objects.get(pk=treino_id)
                personal = get_user_model().objects.get(pk=personal_id)

                # Sincronização determinística: as duas threads só seguem
                # para a emissão depois que ambas chegaram aqui.
                barreira.wait(timeout=30)
                resultado["inicio"] = time.perf_counter()
                documento, criou = DocumentoTreinoService().emitir_documento(
                    treino, personal
                )
                resultado["fim"] = time.perf_counter()
                resultado["documento_id"] = documento.pk
                resultado["criou"] = criou
            except Exception as exc:  # noqa: BLE001 - evidência controlada
                resultado["fim"] = time.perf_counter()
                resultado["erro"] = f"{type(exc).__name__}: {exc}"
            finally:
                with trava:
                    resultados.append(resultado)
                # Fecha explicitamente a conexão da thread para não deixar
                # backend residual impedindo o teardown do banco de teste.
                conexao.close()
                close_old_connections()
            return resultado

        with ThreadPoolExecutor(max_workers=2) as executor:
            futuros = [executor.submit(emitir, indice) for indice in range(2)]
            for futuro in futuros:
                futuro.result(timeout=120)

        erros = [r["erro"] for r in resultados if r["erro"]]
        self.assertEqual(erros, [])
        self.assertEqual(len(resultados), 2)

        pids = {r["pid"] for r in resultados}
        self.assertEqual(
            len(pids), 2, "As threads devem usar conexões distintas"
        )

        ids = {r["documento_id"] for r in resultados}
        self.assertEqual(len(ids), 1, "Ambas devem retornar o mesmo documento")
        self.assertEqual(
            {r["criou"] for r in resultados},
            {True, False},
            "Uma requisição cria e a outra reutiliza o documento",
        )

        self.assertEqual(TreinoVersao.objects.count(), 1)
        self.assertEqual(DocumentoTreino.objects.count(), 1)

        # As emissões precisam se sobrepor no tempo, não apenas terminar.
        inicio_sobreposto = max(r["inicio"] for r in resultados)
        fim_sobreposto = min(r["fim"] for r in resultados)
        self.assertLess(
            inicio_sobreposto,
            fim_sobreposto,
            "As duas emissões devem estar em andamento ao mesmo tempo",
        )


@override_settings(**_TEST_SETTINGS)
class FalhaDeReparoTests(_BasePdfTestCase):
    def test_falha_no_reparo_marca_documento_como_falhou(self):
        documento, _ = self._emitir()
        hash_original = documento.hash_arquivo
        os.remove(documento.arquivo.path)

        with patch.object(
            self.service,
            "_persistir_documento",
            side_effect=GeracaoDocumentoError("falha simulada"),
        ):
            with self.assertRaises(GeracaoDocumentoError):
                self._emitir()

        documento.refresh_from_db()
        self.assertEqual(documento.status, DocumentoTreino.STATUS_FALHOU)
        self.assertEqual(documento.hash_arquivo, hash_original)
        self.assertEqual(TreinoVersao.objects.count(), 1)
        self.assertEqual(DocumentoTreino.objects.count(), 1)


@override_settings(**_TEST_SETTINGS)
class CicloVidaTests(_BaseLifecycleTestCase):
    def test_exclusao_de_treino_remove_arquivo_apos_commit(self):
        documento, _ = self._emitir()
        caminho = documento.arquivo.path
        self.assertTrue(os.path.exists(caminho))

        self.treino.delete()

        self.assertFalse(os.path.exists(caminho))
        self.assertEqual(DocumentoTreino.objects.count(), 0)
        self.assertEqual(TreinoVersao.objects.count(), 0)

    def test_exclusao_de_aluno_remove_arquivo_apos_commit(self):
        documento, _ = self._emitir()
        caminho = documento.arquivo.path

        self.aluno.delete()

        self.assertFalse(os.path.exists(caminho))
        self.assertEqual(DocumentoTreino.objects.count(), 0)
        self.assertEqual(TreinoVersao.objects.count(), 0)
        self.assertEqual(Treino.objects.count(), 0)

    def test_exclusao_de_versao_remove_arquivo_apos_commit(self):
        documento, _ = self._emitir()
        versao = documento.versao
        caminho = documento.arquivo.path

        versao.delete()

        self.assertFalse(os.path.exists(caminho))
        self.assertEqual(DocumentoTreino.objects.count(), 0)
        self.assertEqual(TreinoVersao.objects.count(), 0)

    def test_falha_ao_remover_arquivo_nao_impede_exclusao_do_registro(self):
        documento, _ = self._emitir()

        with patch.object(
            documento_storage,
            "delete",
            side_effect=OSError("storage indisponível"),
        ):
            documento.delete()

        self.assertEqual(DocumentoTreino.objects.count(), 0)
        self.assertEqual(TreinoVersao.objects.count(), 1)
        self.assertTrue(os.path.exists(documento.arquivo.path))

    def test_rollback_preserva_arquivo(self):
        documento, _ = self._emitir()
        caminho = documento.arquivo.path

        with self.assertRaises(RuntimeError):
            with transaction.atomic():
                self.treino.delete()
                raise RuntimeError("rollback simulado")

        self.assertTrue(os.path.exists(caminho))
        self.assertEqual(DocumentoTreino.objects.count(), 1)

    def test_exclusao_de_documento_remove_arquivo(self):
        documento, _ = self._emitir()
        caminho = documento.arquivo.path

        documento.delete()

        self.assertFalse(os.path.exists(caminho))
        self.assertEqual(DocumentoTreino.objects.count(), 0)
        self.assertEqual(TreinoVersao.objects.count(), 1)

    def test_arquivo_ainda_referenciado_nao_e_removido(self):
        documento, _ = self._emitir()
        nome = documento.arquivo.name
        caminho = documento.arquivo.path

        versao = TreinoVersao.objects.create(
            treino=self.treino,
            numero=2,
            conteudo={},
            hash="0" * 64,
            assinatura_conteudo="0" * 64,
            criado_por=self.personal,
        )
        outro = DocumentoTreino.objects.create(
            versao=versao,
            arquivo=nome,
            hash_arquivo=documento.hash_arquivo,
            tamanho=documento.tamanho,
            status=DocumentoTreino.STATUS_PRONTO,
            criado_por=self.personal,
        )

        documento.delete()
        self.assertTrue(os.path.exists(caminho))

        outro.delete()
        self.assertFalse(os.path.exists(caminho))


@override_settings(**_TEST_SETTINGS)
class ReconciliacaoTests(_BasePdfTestCase):
    def setUp(self):
        super().setUp()
        self.documento, _ = self._emitir()
        self.arquivo_orfao = documento_storage.save(
            "orfaos/manual.pdf", ContentFile(b"%PDF-1.7 orfao")
        )

    def _executar(self, *args):
        saida = StringIO()
        call_command(
            "reconciliar_documentos_treino", *args, stdout=saida
        )
        return saida.getvalue()

    def test_reconciliacao_lista_orfaos_sem_apagar(self):
        os.remove(self.documento.arquivo.path)

        saida = self._executar()

        self.assertIn("Registros sem arquivo: 1", saida)
        self.assertIn("Arquivos sem registro: 1", saida)
        self.assertIn("Modo somente leitura", saida)
        self.assertTrue(documento_storage.exists(self.arquivo_orfao))

    def test_reconciliacao_verifica_integridade(self):
        original = self._ler_arquivo(self.documento)
        with open(self.documento.arquivo.path, "wb") as arquivo:
            arquivo.write(b"X" * len(original))

        saida = self._executar("--verificar-integridade")

        self.assertIn("Documentos com integridade divergente: 1", saida)

    def test_apagar_orfaos_exige_confirmacao(self):
        with self.assertRaises(CommandError):
            self._executar("--apagar-orfaos")
        self.assertTrue(documento_storage.exists(self.arquivo_orfao))

    def test_apagar_orfaos_com_confirmacao_remove_apenas_orfaos(self):
        saida = self._executar("--apagar-orfaos", "--confirmar")

        self.assertFalse(documento_storage.exists(self.arquivo_orfao))
        self.assertIn("Órfãos removidos: 1", saida)
        self.assertTrue(DocumentoTreino.objects.filter(pk=self.documento.pk).exists())

    def test_iter_arquivos_inclui_documento_e_orfao(self):
        nomes = set(documento_storage.iter_arquivos())

        self.assertIn(self.documento.arquivo.name, nomes)
        self.assertIn(self.arquivo_orfao, nomes)
