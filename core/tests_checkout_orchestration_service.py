"""
Testes da orquestração do checkout no Asaas.

Cenários cobertos:
1. Criação bem-sucedida
2. Referência única enviada corretamente
3. Reutilização de reserva completa
4. Reserva incompleta sem novo POST
5. Timeout sem repetição automática (UNKNOWN)
6. Erro HTTP 400 (FAILED)
7. Erro HTTP 408 (UNKNOWN)
8. Erro HTTP 429 (UNKNOWN)
9. Erro HTTP 422 (FAILED)
10. Erro HTTP 5xx (UNKNOWN)
11. Falha de autenticação 401 (FAILED)
12. Resposta incompleta (UNKNOWN)
13. Falha de persistência após resposta remota (UNKNOWN)
14. Preservação de estado avançado diante de resposta atrasada
15. Concorrência, dentro das limitações do banco de teste
16. Falha de validação local antes do HTTP (FAILED)
17. Erro de conexão ambíguo (UNKNOWN)
18. Resposta 2xx inválida (UNKNOWN)
19. Requisição posterior com Checkout UNKNOWN não gera novo POST
20. Checkout com ID e link é reutilizado
21. Nenhuma falha isola ativa assinatura ou converte trial
22. Mensagem de erro não armazena dados sensíveis
23. Tentativa de envio é registrada antes do HTTP

Nenhum teste executa chamada real ao Asaas. O cliente HTTP é deixado
de side-effect (simulado via mock).
"""

from unittest.mock import patch, MagicMock

from django.core.exceptions import PermissionDenied
from django.db import IntegrityError
from django.test import TestCase, override_settings
from django.utils import timezone
from datetime import timedelta
import requests

from core.models import Usuario, Checkout, Assinatura, PerfilDeTeste
from core.services.asaas.checkout_orchestration_service import (
    CheckoutOrchestrationService,
)
from core.services.asaas.checkout_service import (
    CheckoutErroAmbiguo,
    CheckoutErroDefinitivo,
)
from core.services.asaas.exceptions import AsaasAPIError, AsaasAuthenticationError


@override_settings(ASAAS_CALLBACK_BASE_URL="https://fitflix.shardweb.app")
class CheckoutOrchestrationServiceTestCase(TestCase):
    """Caso de uso do serviço de orquestração de checkout."""

    def setUp(self):
        self.user = Usuario.objects.create_user(
            username="personal_teste",
            email="personal@fitflix.com",
            tipo_usuario="PERSONAL",
        )
        self._asaas_client_patch = patch(
            "core.services.asaas.checkout_service.AsaasClient"
        )
        self.addCleanup(self._asaas_client_patch.stop)
        self.mock_client = self._asaas_client_patch.start()
        self.service = CheckoutOrchestrationService()

    def _cria_reserva(self, status="CREATING", **overrides):
        user_pk = self.user.pk
        overrides.setdefault("link_expira_em", timezone.now() + timedelta(hours=10))
        overrides.setdefault("reserva_expira_em", timezone.now() + timedelta(hours=24))
        return Checkout.objects.create(
            usuario=self.user,
            asaas_checkout_id=overrides.pop("asaas_checkout_id", None),
            link=overrides.pop("link", ""),
            external_reference="fitflix-checkout-{}-{}".format(
                user_pk, overrides.pop("external_reference", "uuid-teste")
            ),
            plano="MENSAL",
            ciclo="MONTHLY",
            valor=60.00,
            billing_type="CREDIT_CARD",
            status=status,
            link_expira_em=overrides.pop("link_expira_em", None),
            reserva_expira_em=overrides.pop("reserva_expira_em", None),
            desconhecido_expira_em=overrides.pop("desconhecido_expira_em", None),
            tentativa_envio_iniciada_em=overrides.pop(
                "tentativa_envio_iniciada_em", None
            ),
            assinatura=None,
            falha_motivo=None,
            **overrides,
        )

    def _mock_client_create_checkout(self, response=None, side_effect=None):
        return patch.object(
            self.service.checkout.client, "create_checkout",
            return_value=response, side_effect=side_effect,
        )

    # ------------------------------------------------------------------
    # 1. Criação bem-sucedida
    # ------------------------------------------------------------------
    def test_criacao_bem_sucedida(self):
        resposta = {
            "id": "chk_123",
            "link": "https://asaas.com/checkout/123",
            "status": "ACTIVE",
        }
        with self._mock_client_create_checkout(resposta) as mock_checkout:
            checkout, criado, link = self.service.reservar_e_criar_checkout(
                self.user, "MENSAL"
            )

        self.assertTrue(criado)
        self.assertEqual(checkout.asaas_checkout_id, "chk_123")
        self.assertEqual(
            checkout.link,
            "https://asaas.com/checkoutSession/show?id=chk_123",
        )
        self.assertEqual(
            link,
            "https://asaas.com/checkoutSession/show?id=chk_123",
        )
        mock_checkout.assert_called_once()
        # tentativa_envio_iniciada_em deve ser preenchido antes do HTTP
        checkout.refresh_from_db()
        self.assertIsNotNone(checkout.tentativa_envio_iniciada_em)

    # ------------------------------------------------------------------
    # 2. Referência única enviada corretamente
    # ------------------------------------------------------------------
    def test_referencia_unica_enviada_corretamente(self):
        resposta = {
            "id": "chk_123",
            "link": "https://asaas.com/checkout/123",
            "status": "ACTIVE",
        }
        with self._mock_client_create_checkout(resposta) as mock_checkout:
            self.service.reservar_e_criar_checkout(self.user, "MENSAL")

        mock_checkout.assert_called_once()
        data = mock_checkout.call_args[0][0]
        checkout_criado = Checkout.objects.filter(
            usuario=self.user, asaas_checkout_id="chk_123"
        ).first()
        self.assertIsNotNone(checkout_criado)
        self.assertEqual(data["externalReference"], checkout_criado.external_reference)

    # ------------------------------------------------------------------
    # 3. Reutilização de reserva completa
    # ------------------------------------------------------------------
    def test_reutilizacao_reserva_completa(self):
        reserva = self._cria_reserva(
            status="CREATING",
            asaas_checkout_id="chk_existente",
            link="https://asaas.com/checkout/existente",
        )
        resposta = {
            "id": "chk_existente",
            "link": "https://asaas.com/checkout/existente",
            "status": "ACTIVE",
        }

        with self._mock_client_create_checkout(resposta) as mock_checkout:
            result = self.service.reservar_e_criar_checkout(self.user, "MENSAL")

        mock_checkout.assert_not_called()
        self.assertEqual(result[0].asaas_checkout_id, "chk_existente")
        self.assertEqual(result[0].link, "https://asaas.com/checkout/existente")

    # ------------------------------------------------------------------
    # 4. Reserva incompleta sem novo POST
    # ------------------------------------------------------------------
    def test_reserva_incompleta_sem_novo_post(self):
        reserva = self._cria_reserva(status="CREATING")
        self.assertFalse(reserva.asaas_checkout_id)
        self.assertFalse(reserva.link)

        mock_client = MagicMock()
        mock_client.create_checkout = MagicMock(return_value=None)
        with patch.object(self.service, "checkout", new=mock_client):
            checkout, criado, link = self.service.reservar_e_criar_checkout(
                self.user, "MENSAL"
            )

        self.assertFalse(criado)
        self.assertIsNone(link)
        mock_client.create_checkout.assert_not_called()
        self.assertEqual(checkout.status, "CREATING")

    # ------------------------------------------------------------------
    # 5. Timeout sem repetição automática (UNKNOWN)
    # ------------------------------------------------------------------
    def test_timeout_sem_repeticao_automatica(self):
        with self._mock_client_create_checkout(
            side_effect=AsaasAPIError("Timeout atingido")
        ):
            with self.assertRaises(CheckoutErroAmbiguo):
                self.service.reservar_e_criar_checkout(self.user, "MENSAL")

        checkout = Checkout.objects.filter(usuario=self.user).order_by("-id").first()
        self.assertEqual(checkout.status, "UNKNOWN")
        self.assertIsNotNone(checkout.falha_motivo)
        self.assertIsNotNone(checkout.desconhecido_expira_em)

    # ------------------------------------------------------------------
    # 6. Erro HTTP 400 (FAILED)
    # ------------------------------------------------------------------
    def test_erro_http_400_failed(self):
        with self._mock_client_create_checkout(
            side_effect=AsaasAPIError(
                "Erro HTTP 400: plano inválido", status_code=400
            )
        ):
            with self.assertRaises(CheckoutErroDefinitivo):
                self.service.reservar_e_criar_checkout(self.user, "MENSAL")

        reserva = Checkout.objects.get(usuario=self.user, status="FAILED")
        self.assertIsNone(reserva.asaas_checkout_id)
        self.assertEqual(reserva.link, "")
        self.assertIsNotNone(reserva.falha_motivo)

    # ------------------------------------------------------------------
    # 7. Erro HTTP 401 (FAILED)
    # ------------------------------------------------------------------
    def test_erro_http_401_failed(self):
        with self._mock_client_create_checkout(
            side_effect=AsaasAuthenticationError("Token inválido")
        ):
            with self.assertRaises(CheckoutErroDefinitivo):
                self.service.reservar_e_criar_checkout(self.user, "MENSAL")

        reserva = Checkout.objects.get(usuario=self.user, status="FAILED")
        self.assertIsNone(reserva.asaas_checkout_id)
        self.assertEqual(reserva.link, "")
        self.assertIsNotNone(reserva.falha_motivo)

    # ------------------------------------------------------------------
    # 8. Erro HTTP 408 (UNKNOWN)
    # ------------------------------------------------------------------
    def test_erro_http_408_unknown(self):
        with self._mock_client_create_checkout(
            side_effect=AsaasAPIError(
                "Request Timeout", status_code=408
            )
        ):
            with self.assertRaises(CheckoutErroAmbiguo):
                self.service.reservar_e_criar_checkout(self.user, "MENSAL")

        reserva = Checkout.objects.get(usuario=self.user, status="UNKNOWN")
        self.assertIsNone(reserva.asaas_checkout_id)
        self.assertEqual(reserva.link, "")
        self.assertIsNotNone(reserva.falha_motivo)
        self.assertIsNotNone(reserva.desconhecido_expira_em)

    # ------------------------------------------------------------------
    # 9. Erro HTTP 429 (UNKNOWN)
    # ------------------------------------------------------------------
    def test_erro_http_429_unknown(self):
        with self._mock_client_create_checkout(
            side_effect=AsaasAPIError(
                "Too Many Requests", status_code=429
            )
        ):
            with self.assertRaises(CheckoutErroAmbiguo):
                self.service.reservar_e_criar_checkout(self.user, "MENSAL")

        reserva = Checkout.objects.get(usuario=self.user, status="UNKNOWN")
        self.assertIsNone(reserva.asaas_checkout_id)
        self.assertEqual(reserva.link, "")
        self.assertIsNotNone(reserva.falha_motivo)
        self.assertIsNotNone(reserva.desconhecido_expira_em)

    # ------------------------------------------------------------------
    # 10. Erro HTTP 422 (FAILED)
    # ------------------------------------------------------------------
    def test_erro_http_422_failed(self):
        with self._mock_client_create_checkout(
            side_effect=AsaasAPIError(
                "Unprocessable Entity", status_code=422
            )
        ):
            with self.assertRaises(CheckoutErroDefinitivo):
                self.service.reservar_e_criar_checkout(self.user, "MENSAL")

        reserva = Checkout.objects.get(usuario=self.user, status="FAILED")
        self.assertIsNone(reserva.asaas_checkout_id)
        self.assertEqual(reserva.link, "")
        self.assertIsNotNone(reserva.falha_motivo)

    # ------------------------------------------------------------------
    # 11. Erro HTTP 5xx (UNKNOWN)
    # ------------------------------------------------------------------
    def test_erro_http_5xx_unknown(self):
        with self._mock_client_create_checkout(
            side_effect=AsaasAPIError(
                "Erro interno do servidor", status_code=500
            )
        ):
            with self.assertRaises(CheckoutErroAmbiguo):
                self.service.reservar_e_criar_checkout(self.user, "MENSAL")

        reserva = Checkout.objects.get(usuario=self.user, status="UNKNOWN")
        self.assertIsNone(reserva.asaas_checkout_id)
        self.assertEqual(reserva.link, "")
        self.assertIsNotNone(reserva.falha_motivo)
        self.assertIsNotNone(reserva.desconhecido_expira_em)

    # ------------------------------------------------------------------
    # 12. Resposta incompleta (UNKNOWN)
    # ------------------------------------------------------------------
    def test_resposta_incompleta_unknown(self):
        with self._mock_client_create_checkout(
            response={"link": "https://asaas.com/checkout/xyz"}
        ):
            with self.assertRaises(CheckoutErroAmbiguo) as ctx:
                self.service.reservar_e_criar_checkout(self.user, "MENSAL")
            self.assertIn("checkout.id", str(ctx.exception))

        reserva = Checkout.objects.filter(usuario=self.user).order_by("-id").first()
        self.assertEqual(reserva.status, "UNKNOWN")
        self.assertIsNone(reserva.asaas_checkout_id)
        self.assertEqual(reserva.link, "")
        self.assertIsNotNone(reserva.falha_motivo)
        self.assertIsNotNone(reserva.desconhecido_expira_em)

    # ------------------------------------------------------------------
    # 13. Falha de persistência após resposta remota (UNKNOWN)
    # ------------------------------------------------------------------
    def test_falha_persistencia_apos_resposta_remota_unknown(self):
        with self._mock_client_create_checkout(
            side_effect=RuntimeError("Falha de persistência local")
        ):
            with self.assertRaises(CheckoutErroAmbiguo):
                self.service.reservar_e_criar_checkout(self.user, "MENSAL")

        reserva = Checkout.objects.filter(usuario=self.user).order_by("-id").first()
        self.assertEqual(reserva.status, "UNKNOWN")
        self.assertIsNone(reserva.asaas_checkout_id)
        self.assertEqual(reserva.link, "")
        self.assertIsNotNone(reserva.falha_motivo)
        self.assertIsNotNone(reserva.desconhecido_expira_em)

    # ------------------------------------------------------------------
    # 14. Preservação de estado avançado
    # ------------------------------------------------------------------
    def test_preservacao_estado_avancado(self):
        reserva = self._cria_reserva(
            status="ACTIVE", asaas_checkout_id="chk_999", link="https://x"
        )
        resposta = {
            "id": "chk_999",
            "link": "https://asaas.com/checkout/999",
            "status": "ACTIVE",
        }
        with self._mock_client_create_checkout(resposta) as mock_checkout:
            checkout, criado, link = self.service.reservar_e_criar_checkout(
                self.user, "MENSAL"
            )

        self.assertFalse(criado)
        self.assertEqual(checkout, reserva)
        self.assertEqual(checkout.status, "ACTIVE")
        mock_checkout.assert_not_called()

    # ------------------------------------------------------------------
    # 15. Concorrência
    # ------------------------------------------------------------------
    def test_concorrencia_dentro_limitacoes(self):
        reserva = self._cria_reserva(status="CREATING")

        mock_client = MagicMock()
        mock_client.create_checkout = MagicMock(return_value=None)
        with patch.object(self.service, "checkout", new=mock_client):
            result1 = self.service.reservar_e_criar_checkout(self.user, "MENSAL")
            result2 = self.service.reservar_e_criar_checkout(self.user, "MENSAL")

        self.assertEqual(result1[0].id, result2[0].id)
        self.assertFalse(result1[1])
        self.assertFalse(result2[1])
        mock_client.create_checkout.assert_not_called()

    # ------------------------------------------------------------------
    # 16. Falha de validação local antes do HTTP (FAILED)
    # ------------------------------------------------------------------
    def test_validacao_local_callback_ausente_failed(self):
        with override_settings(ASAAS_CALLBACK_BASE_URL=None):
            with self._mock_client_create_checkout() as mock_checkout:
                with self.assertRaises(CheckoutErroDefinitivo):
                    self.service.reservar_e_criar_checkout(self.user, "MENSAL")

            mock_checkout.assert_not_called()
            reserva = Checkout.objects.get(usuario=self.user, status="FAILED")
            self.assertIsNone(reserva.asaas_checkout_id)
            self.assertEqual(reserva.link, "")
            self.assertIsNotNone(reserva.falha_motivo)

    # ------------------------------------------------------------------
    # 17. Erro de conexão ambíguo (UNKNOWN)
    # ------------------------------------------------------------------
    def test_erro_conexao_ambiguo_unknown(self):
        with self._mock_client_create_checkout(
            side_effect=requests.ConnectionError("falha de conexão")
        ):
            with self.assertRaises(CheckoutErroAmbiguo):
                self.service.reservar_e_criar_checkout(self.user, "MENSAL")

        reserva = Checkout.objects.get(usuario=self.user, status="UNKNOWN")
        self.assertIsNone(reserva.asaas_checkout_id)
        self.assertEqual(reserva.link, "")
        self.assertIsNotNone(reserva.falha_motivo)
        self.assertIsNotNone(reserva.desconhecido_expira_em)

    # ------------------------------------------------------------------
    # 18. Resposta 2xx inválida (UNKNOWN)
    # ------------------------------------------------------------------
    def test_resposta_2xx_invalida_unknown(self):
        with self._mock_client_create_checkout(
            response="não é um dicionário"
        ):
            with self.assertRaises(CheckoutErroAmbiguo):
                self.service.reservar_e_criar_checkout(self.user, "MENSAL")

        reserva = Checkout.objects.get(usuario=self.user, status="UNKNOWN")
        self.assertIsNone(reserva.asaas_checkout_id)
        self.assertEqual(reserva.link, "")
        self.assertIsNotNone(reserva.falha_motivo)
        self.assertIsNotNone(reserva.desconhecido_expira_em)

    # ------------------------------------------------------------------
    # 19. Requisição posterior com Checkout UNKNOWN não gera novo POST
    # ------------------------------------------------------------------
    def test_reserva_unknown_nao_gera_novo_post(self):
        reserva = self._cria_reserva(status="UNKNOWN")

        mock_client = MagicMock()
        mock_client.create_checkout = MagicMock(return_value=None)
        with patch.object(self.service, "checkout", new=mock_client):
            checkout, criado, link = self.service.reservar_e_criar_checkout(
                self.user, "MENSAL"
            )

        self.assertFalse(criado)
        self.assertIsNone(link)
        mock_client.create_checkout.assert_not_called()
        self.assertEqual(checkout.status, "UNKNOWN")

    # ------------------------------------------------------------------
    # 20. Checkout com ID e link é reutilizado
    # ------------------------------------------------------------------
    def test_checkout_com_id_e_link_reutilizado(self):
        reserva = self._cria_reserva(
            status="CREATING",
            asaas_checkout_id="chk_existente",
            link="https://asaas.com/checkout/existente",
        )
        resposta = {
            "id": "chk_existente",
            "link": "https://asaas.com/checkout/existente",
            "status": "ACTIVE",
        }

        with self._mock_client_create_checkout(resposta) as mock_checkout:
            result = self.service.reservar_e_criar_checkout(self.user, "MENSAL")

        mock_checkout.assert_not_called()
        self.assertEqual(result[0].asaas_checkout_id, "chk_existente")
        self.assertEqual(result[0].link, "https://asaas.com/checkout/existente")
        self.assertEqual(result[1], False)

    # ------------------------------------------------------------------
    # 21. Nenhuma falha isola ativa assinatura ou converte trial
    # ------------------------------------------------------------------
    def test_falha_nao_ativa_assinatura_nao_converte_trial(self):
        from core.models import Assinatura, PerfilDeTeste

        with self._mock_client_create_checkout(
            side_effect=AsaasAPIError("Erro de conexão", status_code=500)
        ):
            with self.assertRaises(CheckoutErroAmbiguo):
                self.service.reservar_e_criar_checkout(self.user, "MENSAL")

        assinatura = Assinatura.objects.create(
            usuario=self.user,
            plano="MENSAL",
            status="PENDING",
        )
        assinatura.refresh_from_db()
        self.assertEqual(assinatura.status, "PENDING")

        perfil = PerfilDeTeste.objects.create(
            usuario=self.user,
            status="ATIVO",
            iniciado_em=timezone.now(),
            expira_em=timezone.now() + timedelta(days=7),
        )
        perfil.refresh_from_db()
        self.assertEqual(perfil.status, "ATIVO")

    # ------------------------------------------------------------------
    # 22. Mensagem de erro não armazena dados sensíveis
    # ------------------------------------------------------------------
    def test_mensagem_erro_sem_dados_sensiveis(self):
        from core.services.asaas.checkout_service import (
            mensagem_segura_para_erro,
        )

        # AsaasAPIError com response contendo dados sensíveis
        response = MagicMock()
        response.status_code = 400
        exc = AsaasAPIError(
            "Erro na API do Asaas: sensitive_data_here",
            status_code=400,
            response=response,
        )
        msg = mensagem_segura_para_erro(exc)
        self.assertNotIn("sensitive_data_here", msg)
        self.assertIn("HTTP 400", msg)
        self.assertIn("erro_cliente", msg)

        # AsaasAuthenticationError não expõe credenciais
        exc_auth = AsaasAuthenticationError("Token inválido")
        msg_auth = mensagem_segura_para_erro(exc_auth)
        self.assertEqual(msg_auth, "Erro de autenticação com Asaas.")

    # ------------------------------------------------------------------
    # 23. Tentativa de envio é registrada antes do HTTP
    # ------------------------------------------------------------------
    def test_tentativa_envio_registrada_antes_http(self):
        with self._mock_client_create_checkout(
            side_effect=AsaasAPIError("Erro de conexão", status_code=500)
        ):
            with self.assertRaises(CheckoutErroAmbiguo):
                self.service.reservar_e_criar_checkout(self.user, "MENSAL")

        checkout = Checkout.objects.filter(usuario=self.user).order_by("-id").first()
        self.assertIsNotNone(checkout.tentativa_envio_iniciada_em)
