"""Testes das views de callback do checkout hospedado Asaas.

As páginas de callback são públicas, informativas e não alteram
nenhum estado comercial (Checkout, Assinatura, PagamentoAsaas, trial).
Nenhuma chamada ao Asaas é executada.
"""

from django.test import TestCase
from django.urls import reverse

from core.models import Assinatura, Checkout, PagamentoAsaas, PerfilDeTeste
from django.contrib.auth import get_user_model

User = get_user_model()


class CheckoutCallbackViewTests(TestCase):
    """Testes das views checkout_confirmado, checkout_cancelado, checkout_expirado."""

    def setUp(self):
        self.user = User.objects.create_user(
            username="callback_teste",
            email="callback@fitflix.com",
            tipo_usuario="PERSONAL",
        )
        self.assinatura = Assinatura.objects.create(
            usuario=self.user,
            plano="MENSAL",
            status="PENDING",
        )
        self.checkout = Checkout.objects.create(
            usuario=self.user,
            asaas_checkout_id="chk_123",
            link="https://asaas.com/checkoutSession/show?id=chk_123",
            external_reference="fitflix-checkout-1-uuid",
            plano="MENSAL",
            ciclo="MONTHLY",
            valor=60.00,
            billing_type="CREDIT_CARD",
            status="CREATING",
            link_expira_em="2026-01-08T00:00:00Z",
            reserva_expira_em="2026-01-08T00:00:00Z",
        )
        self.pagamento = PagamentoAsaas.objects.create(
            assinatura=self.assinatura,
            asaas_payment_id="pay_123",
            valor=60.00,
            status="PENDING",
        )
        self.perfil = PerfilDeTeste.objects.create(
            usuario=self.user,
            status="ATIVO",
            iniciado_em="2026-01-01T00:00:00Z",
            expira_em="2026-01-08T00:00:00Z",
        )

    def _snapshot_estado(self):
        return {
            "assinatura_status": Assinatura.objects.get(pk=self.assinatura.pk).status,
            "checkout_status": Checkout.objects.get(pk=self.checkout.pk).status,
            "pagamento_status": PagamentoAsaas.objects.get(pk=self.pagamento.pk).status,
            "perfil_status": PerfilDeTeste.objects.get(pk=self.perfil.pk).status,
        }

    # ------------------------------------------------------------------
    # GET nas três rotas retorna HTTP 200
    # ------------------------------------------------------------------
    def test_checkout_confirmado_retorna_200(self):
        response = self.client.get(reverse("core:checkout_confirmado"))
        self.assertEqual(response.status_code, 200)

    def test_checkout_cancelado_retorna_200(self):
        response = self.client.get(reverse("core:checkout_cancelado"))
        self.assertEqual(response.status_code, 200)

    def test_checkout_expirado_retorna_200(self):
        response = self.client.get(reverse("core:checkout_expirado"))
        self.assertEqual(response.status_code, 200)

    # ------------------------------------------------------------------
    # Mensagens distintas e coerentes
    # ------------------------------------------------------------------
    def test_checkout_confirmado_mensagem(self):
        response = self.client.get(reverse("core:checkout_confirmado"))
        self.assertContains(response, "Checkout confirmado")
        self.assertContains(response, "retorno do seu checkout foi recebido")

    def test_checkout_cancelado_mensagem(self):
        response = self.client.get(reverse("core:checkout_cancelado"))
        self.assertContains(response, "Contratação não concluída")
        self.assertContains(response, "cancelou o checkout")

    def test_checkout_expirado_mensagem(self):
        response = self.client.get(reverse("core:checkout_expirado"))
        self.assertContains(response, "Checkout expirado")
        self.assertContains(response, "prazo do seu checkout hospedado expirou")

    # ------------------------------------------------------------------
    # Acesso sem autenticação funciona
    # ------------------------------------------------------------------
    def test_confirmado_sem_autenticacao(self):
        self.client.logout()
        response = self.client.get(reverse("core:checkout_confirmado"))
        self.assertEqual(response.status_code, 200)

    def test_cancelado_sem_autenticacao(self):
        self.client.logout()
        response = self.client.get(reverse("core:checkout_cancelado"))
        self.assertEqual(response.status_code, 200)

    def test_expirado_sem_autenticacao(self):
        self.client.logout()
        response = self.client.get(reverse("core:checkout_expirado"))
        self.assertEqual(response.status_code, 200)

    # ------------------------------------------------------------------
    # Parâmetros GET arbitrários não afetam o resultado
    # ------------------------------------------------------------------
    def test_confirmado_com_parametros_get_arbitrarios(self):
        response = self.client.get(
            reverse("core:checkout_confirmado"),
            {"checkout_id": "chk_999", "status": "paid", "assinatura": "active"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Checkout confirmado")

    # ------------------------------------------------------------------
    # Nenhum callback altera estado comercial
    # ------------------------------------------------------------------
    def test_confirmado_nao_ativa_assinatura(self):
        antes = self._snapshot_estado()
        self.client.get(reverse("core:checkout_confirmado"))
        depois = self._snapshot_estado()
        self.assertEqual(antes, depois)

    def test_cancelado_nao_altera_assinatura(self):
        antes = self._snapshot_estado()
        self.client.get(reverse("core:checkout_cancelado"))
        depois = self._snapshot_estado()
        self.assertEqual(antes, depois)

    def test_expirado_nao_altera_assinatura(self):
        antes = self._snapshot_estado()
        self.client.get(reverse("core:checkout_expirado"))
        depois = self._snapshot_estado()
        self.assertEqual(antes, depois)

    def test_callbacks_nao_alteram_trial(self):
        antes = self._snapshot_estado()
        self.client.get(reverse("core:checkout_confirmado"))
        self.client.get(reverse("core:checkout_cancelado"))
        self.client.get(reverse("core:checkout_expirado"))
        depois = self._snapshot_estado()
        self.assertEqual(antes, depois)

    def test_callbacks_nao_modificam_checkout_nem_pagamento(self):
        antes_checkout = self.checkout.status
        antes_pagamento = self.pagamento.status
        self.client.get(reverse("core:checkout_confirmado"))
        self.client.get(reverse("core:checkout_cancelado"))
        self.client.get(reverse("core:checkout_expirado"))
        self.checkout.refresh_from_db()
        self.pagamento.refresh_from_db()
        self.assertEqual(self.checkout.status, antes_checkout)
        self.assertEqual(self.pagamento.status, antes_pagamento)
