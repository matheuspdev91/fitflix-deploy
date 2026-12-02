from unittest.mock import Mock, patch

from django.core.exceptions import PermissionDenied
from django.test import TestCase

from core.models import Usuario
from core.services.asaas.checkout_service import CheckoutService
from core.services.asaas.subscription_service import PLANOS, SubscriptionService


class CheckoutServiceTestCase(TestCase):
    """Testes da camada de criação do Checkout Asaas."""

    def setUp(self):
        self.user = Usuario.objects.create(
            username="personal_teste",
            email="personal@fitflix.com",
            tipo_usuario="PERSONAL",
        )
        self.service = CheckoutService(client=Mock())
        self.mock_client = self.service.client

    def _response(self, checkout_id="chk_123", link="https://app.asaas.com/checkout/abc", status="ACTIVE"):
        return {"checkout": {"id": checkout_id, "link": link, "status": status}}

    # ------------------------------------------------------------------
    # Controle de acesso
    # ------------------------------------------------------------------
    def test_usuario_personal_executa(self):
        self.mock_client.create_checkout.return_value = self._response()
        result = self.service.create_checkout(
            self.user, "MENSAL", external_reference="fitflix-user-1-checkout"
        )
        self.assertEqual(result["id"], "chk_123")
        self.assertEqual(self.mock_client.create_checkout.call_count, 1)

    def test_usuario_nao_personal_aluno(self):
        aluno = Usuario.objects.create(
            username="aluno_teste",
            email="aluno@fitflix.com",
            tipo_usuario="ALUNO",
        )
        with self.assertRaises(PermissionDenied):
            self.service.create_checkout(
                aluno, "MENSAL", external_reference="fitflix-user-2-checkout"
            )

    # ------------------------------------------------------------------
    # Planos
    # ------------------------------------------------------------------
    def test_plano_mensal(self):
        self.mock_client.create_checkout.return_value = self._response()
        self.service.create_checkout(
            self.user, "MENSAL", external_reference="fitflix-user-1-checkout"
        )
        self.assertEqual(self.mock_client.create_checkout.call_count, 1)

    def test_plano_anual(self):
        self.mock_client.create_checkout.return_value = self._response()
        self.service.create_checkout(
            self.user, "ANUAL", external_reference="fitflix-user-1-checkout"
        )
        self.assertEqual(self.mock_client.create_checkout.call_count, 1)

    def test_plano_invalido(self):
        with self.assertRaises(ValueError):
            self.service.create_checkout(
                self.user, "INVALIDO", external_reference="fitflix-user-1-checkout"
            )

    # ------------------------------------------------------------------
    # Billing type
    # ------------------------------------------------------------------
    def test_billing_type_nao_permitido(self):
        with self.assertRaises(ValueError):
            self.service.create_checkout(
                self.user,
                "MENSAL",
                billing_type="PIX",
                external_reference="fitflix-user-1-checkout",
            )

    # ------------------------------------------------------------------
    # Preço sempre vem de PLANOS
    # ------------------------------------------------------------------
    def test_preço_vem_de_planos(self):
        self.mock_client.create_checkout.return_value = self._response()
        self.service.create_checkout(self.user, "MENSAL", external_reference="fitflix-user-1-checkout")
        call_args = self.mock_client.create_checkout.call_args
        data = call_args[0][0]  # primeiro argumento posicional é o payload
        self.assertEqual(data["subscription"]["cycle"], PLANOS["MENSAL"]["cycle"])
        self.assertEqual(data["items"][0]["value"], float(PLANOS["MENSAL"]["value"]))

    # ------------------------------------------------------------------
    # Erros de resposta da API
    # ------------------------------------------------------------------
    def test_erro_http_asaas(self):
        self.mock_client.create_checkout.side_effect = Exception("HTTP 500")
        with self.assertRaises(Exception):
            self.service.create_checkout(
                self.user,
                "MENSAL",
                external_reference="fitflix-user-1-checkout",
            )

    def test_resposta_sem_id(self):
        resp = {"checkout": {"link": "https://app.asaas.com/checkout/abc", "status": "ACTIVE"}}
        self.mock_client.create_checkout.return_value = resp
        with self.assertRaises(ValueError):
            self.service.create_checkout(
                self.user,
                "MENSAL",
                external_reference="fitflix-user-1-checkout",
            )

    def test_resposta_sem_link(self):
        resp = {"checkout": {"id": "chk_123", "status": "ACTIVE"}}
        self.mock_client.create_checkout.return_value = resp
        with self.assertRaises(ValueError):
            self.service.create_checkout(
                self.user,
                "MENSAL",
                external_reference="fitflix-user-1-checkout",
            )

    # ------------------------------------------------------------------
    # Efeitos colaterais (sem ativar assinatura, sem converter trial)
    # ------------------------------------------------------------------
    def test_não_ativa_assinatura(self):
        self.mock_client.create_checkout.return_value = self._response()
        result = self.service.create_checkout(
            self.user,
            "MENSAL",
            external_reference="fitflix-user-1-checkout",
        )
        self.assertNotIn("asaas_subscription_id", result)

    def test_não_converte_trial(self):
        self.mock_client.create_checkout.return_value = self._response()
        self.service.create_checkout(self.user, "MENSAL", external_reference="fitflix-user-1-checkout")
        self.assertFalse(getattr(self.service, "_trial_convertido", False))

    # ------------------------------------------------------------------
    # Concorrência (imutabilidade da camada; exclusão em banco pendente)
    # ------------------------------------------------------------------
    def test_concorrência_sem_duplicado_na_camada(self):
        self.mock_client.create_checkout.side_effect = [
            self._response("chk_1"), self._response("chk_2")
        ]
        result_1 = self.service.create_checkout(self.user, "MENSAL", external_reference="fitflix-user-1-checkout")
        result_2 = self.service.create_checkout(self.user, "MENSAL", external_reference="fitflix-user-1-checkout-2")
        self.assertEqual(result_1["id"], "chk_1")
        self.assertEqual(result_2["id"], "chk_2")
        # A camada não mantém estado: cada chamada retorna o checkout da API.
