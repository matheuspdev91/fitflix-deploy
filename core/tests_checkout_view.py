"""Testes da view de checkout (início da contratação).

Todos os testes utilizam mocks da orquestração; nenhuma chamada real
ao Asaas é executada.
"""

from unittest.mock import patch, MagicMock

from django.test import TestCase, override_settings
from django.urls import reverse
import json

from core.models import Usuario


@override_settings(RATELIMIT_ENABLE=False)
class CriarCheckoutViewTests(TestCase):
    """Testes da view criar_checkout."""

    def setUp(self):
        self.user = Usuario.objects.create_user(
            username="personal_teste",
            email="personal@fitflix.com",
            tipo_usuario="PERSONAL",
        )
        self.aluno = Usuario.objects.create_user(
            username="aluno_teste",
            email="aluno@fitflix.com",
            tipo_usuario="ALUNO",
        )
        self.url = reverse("core:criar_checkout")

    def _post(self, data, user=None, token=None):
        client = self.client
        if user is not None:
            client.force_login(user)
        return client.post(
            self.url,
            data=json.dumps(data),
            content_type="application/json",
        )

    # ------------------------------------------------------------------
    # Usuário não autenticado
    # ------------------------------------------------------------------
    def test_usuario_nao_autenticado_redireciona_login(self):
        response = self._post({"plano": "MENSAL"})
        self.assertEqual(response.status_code, 302)
        self.assertIn("login", response["Location"])

    # ------------------------------------------------------------------
    # Usuário ALUNO (não PERSONAL)
    # ------------------------------------------------------------------
    def test_usuario_aluno_nao_pode_criar_checkout(self):
        response = self._post({"plano": "MENSAL"}, user=self.aluno)
        self.assertEqual(response.status_code, 403)

    # ------------------------------------------------------------------
    # Usuário PERSONAL com plano válido
    # ------------------------------------------------------------------
    @patch("core.views.CheckoutOrchestrationService")
    def test_personal_plano_valido_retorna_json_com_link(self, mock_service):
        self.client.force_login(self.user)
        mock_instance = mock_service.return_value
        mock_instance.reservar_e_criar_checkout.return_value = (
            MagicMock(id=1, status="ACTIVE"),
            True,
            "https://asaas.com/checkout/abc",
        )

        response = self._post({"plano": "MENSAL"})

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertTrue(data["success"])
        self.assertEqual(data["link"], "https://asaas.com/checkout/abc")
        self.assertEqual(data["checkout_id"], 1)
        mock_instance.reservar_e_criar_checkout.assert_called_once_with(
            user=self.user,
            plano="MENSAL",
            billing_type="CREDIT_CARD",
        )

    # ------------------------------------------------------------------
    # Plano inválido
    # ------------------------------------------------------------------
    @patch("core.views.CheckoutOrchestrationService")
    def test_plano_invalido_retorna_400(self, mock_service):
        self.client.force_login(self.user)
        response = self._post({"plano": "INVALIDO"})
        self.assertEqual(response.status_code, 400)
        self.assertIn("Plano inválido", response.json()["error"])
        mock_service.assert_not_called()

    # ------------------------------------------------------------------
    # Forma de pagamento inválida
    # ------------------------------------------------------------------
    @patch("core.views.CheckoutOrchestrationService")
    def test_billing_type_invalido_retorna_400(self, mock_service):
        self.client.force_login(self.user)
        response = self._post({"plano": "MENSAL", "billing_type": "PIX"})
        self.assertEqual(response.status_code, 400)
        self.assertIn("CREDIT_CARD", response.json()["error"])
        mock_service.assert_not_called()

    # ------------------------------------------------------------------
    # Reutilização de checkout existente
    # ------------------------------------------------------------------
    @patch("core.views.CheckoutOrchestrationService")
    def test_reutilizacao_checkout_existente(self, mock_service):
        self.client.force_login(self.user)
        mock_instance = mock_service.return_value
        mock_instance.reservar_e_criar_checkout.return_value = (
            MagicMock(id=5, status="ACTIVE"),
            False,
            "https://asaas.com/checkout/existente",
        )

        response = self._post({"plano": "ANUAL"})

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertTrue(data["success"])
        self.assertEqual(data["link"], "https://asaas.com/checkout/existente")
        self.assertEqual(data["checkout_id"], 5)
        mock_instance.reservar_e_criar_checkout.assert_called_once_with(
            user=self.user,
            plano="ANUAL",
            billing_type="CREDIT_CARD",
        )

    # ------------------------------------------------------------------
    # Reserva ambígua sem novo POST
    # ------------------------------------------------------------------
    @patch("core.views.CheckoutOrchestrationService")
    def test_reserva_ambigua_sem_link_retorna_202(self, mock_service):
        self.client.force_login(self.user)
        mock_instance = mock_service.return_value
        checkout_mock = MagicMock(id=9, status="CREATING")
        mock_instance.reservar_e_criar_checkout.return_value = (
            checkout_mock,
            False,
            None,
        )

        response = self._post({"plano": "MENSAL"})

        self.assertEqual(response.status_code, 202)
        data = response.json()
        self.assertIn("em andamento", data["error"])
        self.assertEqual(data["checkout_id"], 9)
        self.assertEqual(data["status"], "CREATING")

    # ------------------------------------------------------------------
    # Falha do Asaas
    # ------------------------------------------------------------------
    @patch("core.views.CheckoutOrchestrationService")
    def test_falha_asaas_retorna_502_sem_dados_internos(self, mock_service):
        from core.services.asaas.exceptions import AsaasAPIError

        self.client.force_login(self.user)
        mock_instance = mock_service.return_value
        mock_instance.reservar_e_criar_checkout.side_effect = AsaasAPIError(
            "Erro na API do Asaas: detalhe interno"
        )

        response = self._post({"plano": "MENSAL"})

        self.assertEqual(response.status_code, 502)
        data = response.json()
        self.assertEqual(data["error"], "Não foi possível iniciar a contratação.")
        self.assertNotIn("detalhe interno", data["error"])
        self.assertNotIn("Asaas", data["error"])

    # ------------------------------------------------------------------
    # Falha inesperada sem exposição de dados internos
    # ------------------------------------------------------------------
    @patch("core.views.CheckoutOrchestrationService")
    def test_falha_inesperada_retorna_502_generico(self, mock_service):
        self.client.force_login(self.user)
        mock_instance = mock_service.return_value
        mock_instance.reservar_e_criar_checkout.side_effect = RuntimeError(
            "algo inesperado interno"
        )

        response = self._post({"plano": "MENSAL"})

        self.assertEqual(response.status_code, 502)
        data = response.json()
        self.assertEqual(data["error"], "Não foi possível iniciar a contratação.")
        self.assertNotIn("algo inesperado interno", data["error"])

    # ------------------------------------------------------------------
    # JSON inválido
    # ------------------------------------------------------------------
    def test_json_invalido_retorna_400(self):
        self.client.force_login(self.user)
        response = self.client.post(
            self.url,
            data="not a json",
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("JSON inválido", response.json()["error"])

    # ------------------------------------------------------------------
    # Método não permitido
    # ------------------------------------------------------------------
    def test_get_nao_permitido(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 405)

    # ------------------------------------------------------------------
    # Validação de destino do checkout Asaas
    # ------------------------------------------------------------------
    @patch("core.views.CheckoutOrchestrationService")
    def test_link_https_asaas_com_valido_retorna_sucesso(self, mock_service):
        self.client.force_login(self.user)
        mock_instance = mock_service.return_value
        mock_instance.reservar_e_criar_checkout.return_value = (
            MagicMock(id=1, status="ACTIVE"),
            True,
            "https://asaas.com/checkout/abc",
        )

        response = self._post({"plano": "MENSAL"})

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertTrue(data["success"])
        self.assertEqual(data["link"], "https://asaas.com/checkout/abc")

    @patch("core.views.CheckoutOrchestrationService")
    def test_link_http_rejeitado_retorna_502(self, mock_service):
        self.client.force_login(self.user)
        mock_instance = mock_service.return_value
        mock_instance.reservar_e_criar_checkout.return_value = (
            MagicMock(id=1, status="ACTIVE"),
            True,
            "http://asaas.com/checkout/abc",
        )

        response = self._post({"plano": "MENSAL"})

        self.assertEqual(response.status_code, 502)
        data = response.json()
        self.assertEqual(
            data["error"], "Não foi possível iniciar a contratação."
        )
        self.assertNotIn("http", data["error"])

    @patch("core.views.CheckoutOrchestrationService")
    def test_dominio_diferente_rejeitado_retorna_502(self, mock_service):
        self.client.force_login(self.user)
        mock_instance = mock_service.return_value
        mock_instance.reservar_e_criar_checkout.return_value = (
            MagicMock(id=1, status="ACTIVE"),
            True,
            "https://outro-dominio.com/checkout/abc",
        )

        response = self._post({"plano": "MENSAL"})

        self.assertEqual(response.status_code, 502)
        data = response.json()
        self.assertEqual(
            data["error"], "Não foi possível iniciar a contratação."
        )

    @patch("core.views.CheckoutOrchestrationService")
    def test_dominio_semelhante_rejeitado_retorna_502(self, mock_service):
        self.client.force_login(self.user)
        mock_instance = mock_service.return_value
        mock_instance.reservar_e_criar_checkout.return_value = (
            MagicMock(id=1, status="ACTIVE"),
            True,
            "https://asaas.com.exemplo.com/checkout/abc",
        )

        response = self._post({"plano": "MENSAL"})

        self.assertEqual(response.status_code, 502)
        data = response.json()
        self.assertEqual(
            data["error"], "Não foi possível iniciar a contratação."
        )

    @patch("core.views.CheckoutOrchestrationService")
    def test_url_com_credenciais_rejeitada_retorna_502(self, mock_service):
        self.client.force_login(self.user)
        mock_instance = mock_service.return_value
        mock_instance.reservar_e_criar_checkout.return_value = (
            MagicMock(id=1, status="ACTIVE"),
            True,
            "https://usuario:senha@asaas.com/checkout/abc",
        )

        response = self._post({"plano": "MENSAL"})

        self.assertEqual(response.status_code, 502)
        data = response.json()
        self.assertEqual(
            data["error"], "Não foi possível iniciar a contratação."
        )

    @patch("core.views.CheckoutOrchestrationService")
    def test_url_sem_hostname_rejeitada_retorna_502(self, mock_service):
        self.client.force_login(self.user)
        mock_instance = mock_service.return_value
        mock_instance.reservar_e_criar_checkout.return_value = (
            MagicMock(id=1, status="ACTIVE"),
            True,
            "https:///checkout/abc",
        )

        response = self._post({"plano": "MENSAL"})

        self.assertEqual(response.status_code, 502)
        data = response.json()
        self.assertEqual(
            data["error"], "Não foi possível iniciar a contratação."
        )
