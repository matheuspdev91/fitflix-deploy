from django.test import TestCase, override_settings
from django.urls import reverse
import json
from core.services.asaas.subscription_service import SubscriptionService
from unittest.mock import patch, MagicMock
from django.db import IntegrityError
from core.models import Assinatura, Checkout, WebhookEvent, PagamentoAsaas

from django.contrib.auth import get_user_model
from core.services.asaas.client import AsaasClient
from core.services.asaas.exceptions import AsaasAuthenticationError, AsaasAPIError
from datetime import date
import requests
import certifi
import requests.certs as requests_certs

User = get_user_model()


@override_settings(SECURE_SSL_REDIRECT=False)
class WebhookTests(TestCase):

    def setUp(self):
        self.user = User.objects.create_user(
            username="test_webhook@example.com",
            email="test_webhook@example.com",
            asaas_customer_id="cus_12345"
        )
        self.valid_token = "whsec_token123"

    def post_webhook(self, data, token=None):
        headers = {}
        if token:
            headers["HTTP_ASAAS_ACCESS_TOKEN"] = token
        return self.client.post(
            reverse("core:asaas_webhook"),
            data=json.dumps(data) if data else "",
            content_type="application/json",
            **headers
        )

    @override_settings(ASAAS_WEBHOOK_TOKEN="whsec_token123")
    def test_webhook_rejeita_get(self):
        resp = self.client.get(reverse("core:asaas_webhook"))
        self.assertEqual(resp.status_code, 405)

    @patch.dict('os.environ', {'ASAAS_WEBHOOK_TOKEN': 'whsec_token123'})
    def test_webhook_rejeita_token_invalido(self):
        resp = self.post_webhook({}, token="invalid")
        self.assertEqual(resp.status_code, 401)

    @patch.dict('os.environ', {'ASAAS_WEBHOOK_TOKEN': 'whsec_token123'})
    def test_webhook_rejeita_token_ausente(self):
        resp = self.post_webhook({})
        self.assertEqual(resp.status_code, 401)

    @patch.dict('os.environ', {'ASAAS_WEBHOOK_TOKEN': 'whsec_token123'})
    def test_webhook_rejeita_json_invalido(self):
        headers = {"HTTP_ASAAS_ACCESS_TOKEN": "whsec_token123"}
        resp = self.client.post(
            reverse("core:asaas_webhook"),
            data="not a json",
            content_type="application/json",
            **headers
        )
        self.assertEqual(resp.status_code, 400)

    @patch.dict('os.environ', {'ASAAS_WEBHOOK_TOKEN': 'whsec_token123'})
    def test_webhook_processa_payment_confirmed(self):

        Assinatura.objects.create(
            usuario=self.user,
            asaas_subscription_id="sub_123",
            status="PENDING",
        )

        payload = {
            "id": "evt_001",
            "event": "PAYMENT_CONFIRMED",
            "payment": {
                "id": "pay_001",
                "customer": "cus_12345",
                "subscription": "sub_123",
                "value": 60.00,
                "dueDate": "2026-08-20",
            }
        }

        resp = self.post_webhook(payload, token=self.valid_token)
        self.assertEqual(resp.status_code, 200)

        assinatura = Assinatura.objects.get(usuario=self.user)
        self.assertEqual(assinatura.status, "PENDING")

        pagamento = PagamentoAsaas.objects.get(
            asaas_payment_id="pay_001"
        )

        self.assertEqual(pagamento.status, "CONFIRMED")

        evt = WebhookEvent.objects.get(event_id="evt_001")
        self.assertEqual(evt.status, "PROCESSED")

    @patch.dict('os.environ', {'ASAAS_WEBHOOK_TOKEN': 'whsec_token123'})
    def test_webhook_processa_payment_refunded(self):
        assinatura = Assinatura.objects.create(
            usuario=self.user,
            asaas_subscription_id="sub_003",
            status="ACTIVE",
        )

        payload = {
            "id": "evt_003",
            "event": "PAYMENT_REFUNDED",
            "payment": {
                "id": "pay_003",
                "customer": "cus_12345",
                "subscription": "sub_003",
                "value": 99.90,
                "dueDate": "2026-08-20",
            },
        }

        resp = self.post_webhook(
            payload,
            token=self.valid_token,
        )

        self.assertEqual(resp.status_code, 200)

        assinatura.refresh_from_db()

        self.assertEqual(
            assinatura.status,
            "ACTIVE",
        )

        pagamento = PagamentoAsaas.objects.get(
            asaas_payment_id="pay_003"
        )

        self.assertEqual(
            pagamento.status,
            "REFUNDED",
        )

    @patch.dict('os.environ', {'ASAAS_WEBHOOK_TOKEN': 'whsec_token123'})
    def test_webhook_processa_payment_received(self):
        assinatura = Assinatura.objects.create(
            usuario=self.user,
            asaas_subscription_id="sub_123",
            status="PENDING",
        )

        payload = {
            "id": "evt_002",
            "event": "PAYMENT_RECEIVED",
            "payment": {
                "id": "pay_002",
                "customer": "cus_12345",
                "subscription": "sub_123",
                "value": 99.90,
                "dueDate": "2026-08-20",
                "paymentDate": "2026-08-21",
            }
        }
        resp = self.post_webhook(
            payload,
            token=self.valid_token,
        )

        self.assertEqual(resp.status_code, 200)

        assinatura.refresh_from_db()

        self.assertEqual(
            assinatura.status,
            "ACTIVE",
        )

        pagamento = PagamentoAsaas.objects.get(
            asaas_payment_id="pay_002"
        )

        self.assertEqual(
            pagamento.status,
            "RECEIVED",
        )

        self.assertEqual(
            pagamento.recebido_em.strftime("%Y-%m-%d"),
            "2026-08-21",
        )

    @patch.dict('os.environ', {'ASAAS_WEBHOOK_TOKEN': 'whsec_token123'})
    def test_webhook_evento_desconhecido_retorna_200(self):
        payload = {
            "id": "evt_004",
            "event": "EVENTO_QUALQUER",
            "payment": {
                "id": "pay_004",
                "customer": "cus_12345"
            }
        }
        resp = self.post_webhook(payload, token=self.valid_token)
        self.assertEqual(resp.status_code, 200)

        evt = WebhookEvent.objects.get(event_id="evt_004")
        self.assertEqual(evt.status, "IGNORED")

    @patch.dict('os.environ', {'ASAAS_WEBHOOK_TOKEN': 'whsec_token123'})
    def test_webhook_idempotencia_evento_duplicado(self):

        Assinatura.objects.create(
            usuario=self.user,
            asaas_subscription_id="sub_005",
            status="ACTIVE",
        )

        payload = {
            "id": "evt_005",
            "event": "PAYMENT_CONFIRMED",
            "payment": {
                "id": "pay_005",
                "customer": "cus_12345",
                "subscription": "sub_005",
                "value": 99.90,
                "dueDate": "2026-08-20",
            }
        }

        # Envia primeira vez
        resp1 = self.post_webhook(payload, token=self.valid_token)
        self.assertEqual(resp1.status_code, 200)

        # Envia segunda vez
        resp2 = self.post_webhook(payload, token=self.valid_token)
        self.assertEqual(resp2.status_code, 200)

        # Deve haver apenas 1 evento no banco
        self.assertEqual(WebhookEvent.objects.filter(
            event_id="evt_005").count(), 1)

    @patch.dict('os.environ', {'ASAAS_WEBHOOK_TOKEN': 'whsec_token123'})
    def test_webhook_evento_fora_de_ordem(self):

        Assinatura.objects.create(
            usuario=self.user,
            asaas_subscription_id="sub_006",
            status="ACTIVE",
        )
        # Atrasado chega primeiro
        payload1 = {
            "id": "evt_006",
            "event": "PAYMENT_OVERDUE",
            "payment": {
                "id": "pay_006",
                "customer": "cus_12345",
                "subscription": "sub_006",
                "value": 99.90,
                "dueDate": "2026-08-20",
            }
        }

        self.post_webhook(payload1, token=self.valid_token)

        assinatura = Assinatura.objects.get(usuario=self.user)
        self.assertEqual(assinatura.status, "ACTIVE")

        # Pago chega depois (isso deve ser permitido OVERDUE -> ACTIVE)
        payload2 = {
            "id": "evt_007",
            "event": "PAYMENT_CONFIRMED",
            "payment": {
                "id": "pay_006",
                "customer": "cus_12345",
                "subscription": "sub_006",
                "value": 99.90,
                "dueDate": "2026-08-20",
            }
        }

        self.post_webhook(payload2, token=self.valid_token)
        assinatura.refresh_from_db()
        self.assertEqual(assinatura.status, "ACTIVE")

        # Se depois chega outro OVERDUE, ele deve ignorar se o status for CANCELLED,
        # mas ACTIVE -> OVERDUE funciona.
        # Vamos testar CANCELLED -> OVERDUE (não deve regredir)
        assinatura.status = "CANCELLED"
        assinatura.save()

        payload3 = {
            "id": "evt_008",
            "event": "PAYMENT_OVERDUE",
            "payment": {"id": "pay_006", "customer": "cus_12345"}
        }
        self.post_webhook(payload3, token=self.valid_token)
        assinatura.refresh_from_db()
        self.assertEqual(assinatura.status, "CANCELLED")  # Continuou CANCELLED

    @patch.dict(
        "os.environ",
        {"ASAAS_WEBHOOK_TOKEN": "whsec_token123"},
    )
    def test_payment_overdue_atualiza_pagamento_sem_inativar_assinatura(self):
        assinatura = Assinatura.objects.create(
            usuario=self.user,
            asaas_subscription_id="sub_123",
            status="ACTIVE",
        )

        payload = {
            "id": "evt_overdue_001",
            "event": "PAYMENT_OVERDUE",
            "payment": {
                "id": "pay_overdue_001",
                "customer": "cus_12345",
                "subscription": "sub_123",
                "value": 99.90,
                "dueDate": "2026-08-20",
            },
        }

        response = self.post_webhook(
            payload,
            token=self.valid_token,
        )

        self.assertEqual(response.status_code, 200)

        assinatura.refresh_from_db()

        self.assertEqual(
            assinatura.status,
            "ACTIVE",
        )

        pagamento = PagamentoAsaas.objects.get(
            asaas_payment_id="pay_overdue_001"
        )

        self.assertEqual(
            pagamento.status,
            "OVERDUE",
        )


    @patch.dict('os.environ', {'ASAAS_WEBHOOK_TOKEN': 'whsec_token123'})
    def test_payment_received_para_assinatura_cancelada_nao_reativa(self):
        assinatura = Assinatura.objects.create(
            usuario=self.user,
            asaas_subscription_id="sub_123",
            status="CANCELLED",
        )
        payload = {
            "id": "evt_018",
            "event": "PAYMENT_RECEIVED",
            "payment": {
                "id": "pay_018",
                "customer": "cus_12345",
                "subscription": "sub_123",
                "value": 60.00,
            }
        }
        resp = self.post_webhook(payload, token=self.valid_token)
        self.assertEqual(resp.status_code, 200)
        assinatura.refresh_from_db()
        # Pagamento RECEIVED está registrado, mas assinatura não retorna
        # para ACTIVE.
        self.assertEqual(assinatura.status, "CANCELLED")
        pagamento = PagamentoAsaas.objects.get(asaas_payment_id="pay_018")
        self.assertEqual(pagamento.status, "RECEIVED")

    @patch.dict('os.environ', {'ASAAS_WEBHOOK_TOKEN': 'whsec_token123'})
    def test_evento_duplicado_idem_nao_duplica_lados(self):
        # Assinatura e pagamento são criados apenas uma vez mesmo
        # enviando o mesmo webhook duas vezes.
        Assinatura.objects.create(
            usuario=self.user,
            asaas_subscription_id="sub_005",
            status="ACTIVE",
        )
        payload = {
            "id": "evt_019",
            "event": "PAYMENT_CONFIRMED",
            "payment": {
                "id": "pay_019",
                "customer": "cus_12345",
                "subscription": "sub_005",
                "value": 99.90,
                "dueDate": "2026-08-20",
            }
        }
        # Envia duas vezes
        self.post_webhook(payload, token=self.valid_token)
        self.post_webhook(payload, token=self.valid_token)
        # Apenas 1 WebhookEvent
        self.assertEqual(WebhookEvent.objects.filter(
            event_id="evt_019"
        ).count(), 1)
        # Pagamento não duplicado
        self.assertEqual(PagamentoAsaas.objects.filter(
            asaas_payment_id="pay_019"
        ).count(), 1)
        # Assinatura não alterada duas vezes
        assinatura = Assinatura.objects.get(usuario=self.user)
        self.assertEqual(assinatura.status, "ACTIVE")


    @patch.dict('os.environ', {'ASAAS_WEBHOOK_TOKEN': 'whsec_token123'})
    def test_subscription_valido_com_customer_correspondente_ativa_assinatura(self):
        assinatura = Assinatura.objects.create(
            usuario=self.user,
            asaas_subscription_id="sub_123",
            status="PENDING",
        )
        payload = {
            "id": "evt_010",
            "event": "PAYMENT_RECEIVED",
            "payment": {
                "id": "pay_010",
                "customer": "cus_12345",
                "subscription": "sub_123",
                "value": 60.00,
                "dueDate": "2026-08-20",
                "paymentDate": "2026-08-21",
            }
        }
        resp = self.post_webhook(payload, token=self.valid_token)
        self.assertEqual(resp.status_code, 200)
        assinatura.refresh_from_db()
        self.assertEqual(assinatura.status, "ACTIVE")
        pagamento = PagamentoAsaas.objects.get(asaas_payment_id="pay_010")
        self.assertEqual(pagamento.status, "RECEIVED")

    @patch.dict('os.environ', {'ASAAS_WEBHOOK_TOKEN': 'whsec_token123'})
    def test_subscription_valido_com_customer_divergente_ignora(self):
        # Assinatura de outro usuário
        outra_assinatura = Assinatura.objects.create(
            usuario=User.objects.create_user(
                username="outro@example.com",
                email="outro@example.com",
                asaas_customer_id="cus_outro",
            ),
            asaas_subscription_id="sub_delinquente",
            status="PENDING",
        )
        payload = {
            "id": "evt_011",
            "event": "PAYMENT_RECEIVED",
            "payment": {
                "id": "pay_011",
                "customer": "cus_12345",
                "subscription": "sub_delinquente",
                "value": 60.00,
            }
        }
        resp = self.post_webhook(payload, token=self.valid_token)
        self.assertEqual(resp.status_code, 200)
        outra_assinatura.refresh_from_db()
        self.assertNotEqual(outra_assinatura.status, "ACTIVE")
        pagamento = PagamentoAsaas.objects.filter(
            asaas_payment_id="pay_011"
        ).first()
        self.assertIsNone(pagamento)

    @patch.dict('os.environ', {'ASAAS_WEBHOOK_TOKEN': 'whsec_token123'})
    def test_subscription_inexistente_ignora(self):
        payload = {
            "id": "evt_012",
            "event": "PAYMENT_RECEIVED",
            "payment": {
                "id": "pay_012",
                "customer": "cus_12345",
                "subscription": "sub_inexistente",
                "value": 60.00,
            }
        }
        resp = self.post_webhook(payload, token=self.valid_token)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(WebhookEvent.objects.count(), 1)
        evt = WebhookEvent.objects.get(event_id="evt_012")
        self.assertEqual(evt.status, "IGNORED")

    @patch.dict('os.environ', {'ASAAS_WEBHOOK_TOKEN': 'whsec_token123'})
    def test_customer_inexistente_ignora(self):
        assinatura = Assinatura.objects.create(
            usuario=self.user,
            asaas_subscription_id="sub_123",
            status="PENDING",
        )
        payload = {
            "id": "evt_013",
            "event": "PAYMENT_RECEIVED",
            "payment": {
                "id": "pay_013",
                "customer": "cus_nao_existe",
                "subscription": "sub_123",
                "value": 60.00,
            }
        }
        resp = self.post_webhook(payload, token=self.valid_token)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(WebhookEvent.objects.count(), 1)
        evt = WebhookEvent.objects.get(event_id="evt_013")
        self.assertEqual(evt.status, "IGNORED")

    @patch.dict('os.environ', {'ASAAS_WEBHOOK_TOKEN': 'whsec_token123'})
    def test_customer_ausente_sem_subscription_ignora(self):
        payload = {
            "id": "evt_014",
            "event": "PAYMENT_RECEIVED",
            "payment": {
                "id": "pay_014",
                "value": 60.00,
            }
        }
        resp = self.post_webhook(payload, token=self.valid_token)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(WebhookEvent.objects.count(), 1)
        evt = WebhookEvent.objects.get(event_id="evt_014")
        self.assertEqual(evt.status, "IGNORED")

    @patch.dict('os.environ', {'ASAAS_WEBHOOK_TOKEN': 'whsec_token123'})
    def test_subscription_ausente_com_customer_e_assinatura_existe_processa(self):
        assinatura = Assinatura.objects.create(
            usuario=self.user,
            asaas_subscription_id="sub_123",
            status="PENDING",
        )
        payload = {
            "id": "evt_015",
            "event": "PAYMENT_RECEIVED",
            "payment": {
                "id": "pay_015",
                "customer": "cus_12345",
                "value": 60.00,
            }
        }
        resp = self.post_webhook(payload, token=self.valid_token)
        self.assertEqual(resp.status_code, 200)
        assinatura.refresh_from_db()
        self.assertEqual(assinatura.status, "ACTIVE")
        pagamento = PagamentoAsaas.objects.get(asaas_payment_id="pay_015")
        self.assertEqual(pagamento.status, "RECEIVED")

    @patch.dict('os.environ', {'ASAAS_WEBHOOK_TOKEN': 'whsec_token123'})
    def test_subscription_ausente_sem_assinatura_local_ignora(self):
        payload = {
            "id": "evt_016",
            "event": "PAYMENT_RECEIVED",
            "payment": {
                "id": "pay_016",
                "customer": "cus_12345",
                "value": 60.00,
            }
        }
        resp = self.post_webhook(payload, token=self.valid_token)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(WebhookEvent.objects.count(), 1)
        evt = WebhookEvent.objects.get(event_id="evt_016")
        self.assertEqual(evt.status, "IGNORED")

    @patch.dict('os.environ', {'ASAAS_WEBHOOK_TOKEN': 'whsec_token123'})
    def test_nenhuma_associacao_incorreta_criada(self):
        # Pagamento para assinatura de outro usuário não deve
        # associar nenhum pagamento.
        outra_assinatura = Assinatura.objects.create(
            usuario=User.objects.create_user(
                username="outro@example.com",
                email="outro@example.com",
                asaas_customer_id="cus_outro",
            ),
            asaas_subscription_id="sub_mutacao",
            status="PENDING",
        )
        payload = {
            "id": "evt_017",
            "event": "PAYMENT_RECEIVED",
            "payment": {
                "id": "pay_017",
                "customer": "cus_12345",
                "subscription": "sub_mutacao",
                "value": 60.00,
            }
        }
        resp = self.post_webhook(payload, token=self.valid_token)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(WebhookEvent.objects.count(), 1)
        evt = WebhookEvent.objects.get(event_id="evt_017")
        self.assertEqual(evt.status, "IGNORED")
        # Nenhum pagamento foi criado.
        self.assertEqual(PagamentoAsaas.objects.count(), 0)
        # A assinatura de outro usuário não foi alterada.
        outra_assinatura.refresh_from_db()
        self.assertNotEqual(outra_assinatura.status, "ACTIVE")

    # ------------------------------------------------------------------
    # Eventos CHECKOUT_*
    # ------------------------------------------------------------------
    @patch.dict('os.environ', {'ASAAS_WEBHOOK_TOKEN': 'whsec_token123'})
    def test_checkout_created_atualiza_status_para_ativo(self):
        checkout = Checkout.objects.create(
            usuario=self.user,
            asaas_checkout_id="chk_created",
            link="https://asaas.com/checkoutSession/show?id=chk_created",
            external_reference="fitflix-checkout-created-uuid",
            plano="MENSAL",
            ciclo="MONTHLY",
            valor=60.00,
            billing_type="CREDIT_CARD",
            status="CREATING",
            link_expira_em="2026-01-08T00:00:00Z",
            reserva_expira_em="2026-01-08T00:00:00Z",
        )

        payload = {
            "id": "evt_checkout_created",
            "event": "CHECKOUT_CREATED",
            "checkout": {
                "id": "chk_created",
                "status": "ACTIVE",
            }
        }

        resp = self.post_webhook(payload, token=self.valid_token)
        self.assertEqual(resp.status_code, 200)

        checkout.refresh_from_db()
        self.assertEqual(checkout.status, "ACTIVE")

    @patch.dict('os.environ', {'ASAAS_WEBHOOK_TOKEN': 'whsec_token123'})
    def test_checkout_paid_atualiza_status_para_pago(self):
        checkout = Checkout.objects.create(
            usuario=self.user,
            asaas_checkout_id="chk_paid",
            link="https://asaas.com/checkoutSession/show?id=chk_paid",
            external_reference="fitflix-checkout-paid-uuid",
            plano="MENSAL",
            ciclo="MONTHLY",
            valor=60.00,
            billing_type="CREDIT_CARD",
            status="CREATING",
            link_expira_em="2026-01-08T00:00:00Z",
            reserva_expira_em="2026-01-08T00:00:00Z",
        )

        payload = {
            "id": "evt_checkout_paid",
            "event": "CHECKOUT_PAID",
            "checkout": {
                "id": "chk_paid",
                "status": "PAID",
            }
        }

        resp = self.post_webhook(payload, token=self.valid_token)
        self.assertEqual(resp.status_code, 200)

        checkout.refresh_from_db()
        self.assertEqual(checkout.status, "PAID")

    @patch.dict('os.environ', {'ASAAS_WEBHOOK_TOKEN': 'whsec_token123'})
    def test_checkout_canceled_atualiza_status_para_cancelado(self):
        checkout = Checkout.objects.create(
            usuario=self.user,
            asaas_checkout_id="chk_canceled",
            link="https://asaas.com/checkoutSession/show?id=chk_canceled",
            external_reference="fitflix-checkout-canceled-uuid",
            plano="MENSAL",
            ciclo="MONTHLY",
            valor=60.00,
            billing_type="CREDIT_CARD",
            status="ACTIVE",
            link_expira_em="2026-01-08T00:00:00Z",
            reserva_expira_em="2026-01-08T00:00:00Z",
        )

        payload = {
            "id": "evt_checkout_canceled",
            "event": "CHECKOUT_CANCELED",
            "checkout": {
                "id": "chk_canceled",
                "status": "CANCELED",
            }
        }

        resp = self.post_webhook(payload, token=self.valid_token)
        self.assertEqual(resp.status_code, 200)

        checkout.refresh_from_db()
        self.assertEqual(checkout.status, "CANCELED")

    @patch.dict('os.environ', {'ASAAS_WEBHOOK_TOKEN': 'whsec_token123'})
    def test_checkout_expired_atualiza_status_para_expirado(self):
        checkout = Checkout.objects.create(
            usuario=self.user,
            asaas_checkout_id="chk_expired",
            link="https://asaas.com/checkoutSession/show?id=chk_expired",
            external_reference="fitflix-checkout-expired-uuid",
            plano="MENSAL",
            ciclo="MONTHLY",
            valor=60.00,
            billing_type="CREDIT_CARD",
            status="ACTIVE",
            link_expira_em="2026-01-08T00:00:00Z",
            reserva_expira_em="2026-01-08T00:00:00Z",
        )

        payload = {
            "id": "evt_checkout_expired",
            "event": "CHECKOUT_EXPIRED",
            "checkout": {
                "id": "chk_expired",
                "status": "EXPIRED",
            }
        }

        resp = self.post_webhook(payload, token=self.valid_token)
        self.assertEqual(resp.status_code, 200)

        checkout.refresh_from_db()
        self.assertEqual(checkout.status, "EXPIRED")

    @patch.dict('os.environ', {'ASAAS_WEBHOOK_TOKEN': 'whsec_token123'})
    def test_checkout_nao_encontrado_localmente_ignorado(self):
        payload = {
            "id": "evt_checkout_nao_encontrado",
            "event": "CHECKOUT_PAID",
            "checkout": {
                "id": "chk_inexistente",
                "status": "PAID",
            }
        }

        resp = self.post_webhook(payload, token=self.valid_token)
        self.assertEqual(resp.status_code, 200)

        evt = WebhookEvent.objects.get(event_id="evt_checkout_nao_encontrado")
        self.assertEqual(evt.status, "IGNORED")

    @patch.dict('os.environ', {'ASAAS_WEBHOOK_TOKEN': 'whsec_token123'})
    def test_checkout_estado_terminal_nao_regrede(self):
        checkout = Checkout.objects.create(
            usuario=self.user,
            asaas_checkout_id="chk_terminal",
            link="https://asaas.com/checkoutSession/show?id=chk_terminal",
            external_reference="fitflix-checkout-terminal-uuid",
            plano="MENSAL",
            ciclo="MONTHLY",
            valor=60.00,
            billing_type="CREDIT_CARD",
            status="PAID",
            link_expira_em="2026-01-08T00:00:00Z",
            reserva_expira_em="2026-01-08T00:00:00Z",
        )

        # Tenta regredir para CREATING via CHECKOUT_CREATED
        payload = {
            "id": "evt_checkout_regredir",
            "event": "CHECKOUT_CREATED",
            "checkout": {
                "id": "chk_terminal",
                "status": "CREATING",
            }
        }

        resp = self.post_webhook(payload, token=self.valid_token)
        self.assertEqual(resp.status_code, 200)

        checkout.refresh_from_db()
        self.assertEqual(checkout.status, "PAID")

    @patch.dict('os.environ', {'ASAAS_WEBHOOK_TOKEN': 'whsec_token123'})
    def test_checkout_idempotente_evento_duplicado(self):
        checkout = Checkout.objects.create(
            usuario=self.user,
            asaas_checkout_id="chk_idem",
            link="https://asaas.com/checkoutSession/show?id=chk_idem",
            external_reference="fitflix-checkout-idem-uuid",
            plano="MENSAL",
            ciclo="MONTHLY",
            valor=60.00,
            billing_type="CREDIT_CARD",
            status="CREATING",
            link_expira_em="2026-01-08T00:00:00Z",
            reserva_expira_em="2026-01-08T00:00:00Z",
        )

        payload = {
            "id": "evt_checkout_idem",
            "event": "CHECKOUT_PAID",
            "checkout": {
                "id": "chk_idem",
                "status": "PAID",
            }
        }

        # Primeira vez
        resp1 = self.post_webhook(payload, token=self.valid_token)
        self.assertEqual(resp1.status_code, 200)
        checkout.refresh_from_db()
        self.assertEqual(checkout.status, "PAID")

        # Segunda vez - idempotente
        resp2 = self.post_webhook(payload, token=self.valid_token)
        self.assertEqual(resp2.status_code, 200)
        checkout.refresh_from_db()
        self.assertEqual(checkout.status, "PAID")

        # Apenas 1 evento no banco
        self.assertEqual(WebhookEvent.objects.filter(
            event_id="evt_checkout_idem"
        ).count(), 1)

    # ------------------------------------------------------------------
    # Associação Checkout × Assinatura via SUBSCRIPTION_CREATED
    # ------------------------------------------------------------------
    @patch.dict('os.environ', {'ASAAS_WEBHOOK_TOKEN': 'whsec_token123'})
    def test_subscription_created_associa_checkout_paid_unico(self):
        # Um único checkout PAID do usuário deve ser associado.
        checkout = Checkout.objects.create(
            usuario=self.user,
            asaas_checkout_id="chk_assoc",
            link="https://asaas.com/checkoutSession/show?id=chk_assoc",
            external_reference="fitflix-checkout-assoc-uuid",
            plano="MENSAL",
            ciclo="MONTHLY",
            valor=60.00,
            billing_type="CREDIT_CARD",
            status="PAID",
            link_expira_em="2026-01-08T00:00:00Z",
            reserva_expira_em="2026-01-08T00:00:00Z",
        )

        payload = {
            "id": "evt_sub_created_assoc",
            "event": "SUBSCRIPTION_CREATED",
            "subscription": {
                "id": "sub_assoc",
                "customer": "cus_12345",
                "status": "ACTIVE",
            }
        }

        resp = self.post_webhook(payload, token=self.valid_token)
        self.assertEqual(resp.status_code, 200)

        checkout.refresh_from_db()
        self.assertEqual(checkout.assinatura_id, self.user.assinatura.id)

        # Assinatura não deve ser ativada por SUBSCRIPTION_CREATED.
        assinatura = Assinatura.objects.get(usuario=self.user)
        self.assertEqual(assinatura.status, "PENDING")

    @patch.dict('os.environ', {'ASAAS_WEBHOOK_TOKEN': 'whsec_token123'})
    def test_subscription_created_nao_associa_checkout_outro_usuario(self):
        outro_user = User.objects.create_user(
            username="outro_assoc",
            email="outro_assoc@fitflix.com",
            tipo_usuario="PERSONAL",
            asaas_customer_id="cus_outro_assoc",
        )
        checkout_outro = Checkout.objects.create(
            usuario=outro_user,
            asaas_checkout_id="chk_outro_assoc",
            link="https://asaas.com/checkoutSession/show?id=chk_outro_assoc",
            external_reference="fitflix-checkout-outro-assoc-uuid",
            plano="MENSAL",
            ciclo="MONTHLY",
            valor=60.00,
            billing_type="CREDIT_CARD",
            status="PAID",
            link_expira_em="2026-01-08T00:00:00Z",
            reserva_expira_em="2026-01-08T00:00:00Z",
        )

        # Assinatura do self.user (customer cus_12345).
        payload = {
            "id": "evt_sub_created_outro",
            "event": "SUBSCRIPTION_CREATED",
            "subscription": {
                "id": "sub_outro_assoc",
                "customer": "cus_12345",
                "status": "ACTIVE",
            }
        }

        resp = self.post_webhook(payload, token=self.valid_token)
        self.assertEqual(resp.status_code, 200)

        checkout_outro.refresh_from_db()
        self.assertIsNone(checkout_outro.assinatura_id)

    @patch.dict('os.environ', {'ASAAS_WEBHOOK_TOKEN': 'whsec_token123'})
    def test_subscription_created_zero_candidatos_sem_associacao(self):
        # Nenhum checkout PAID do usuário.
        payload = {
            "id": "evt_sub_created_zero",
            "event": "SUBSCRIPTION_CREATED",
            "subscription": {
                "id": "sub_zero",
                "customer": "cus_12345",
                "status": "ACTIVE",
            }
        }

        resp = self.post_webhook(payload, token=self.valid_token)
        self.assertEqual(resp.status_code, 200)

        # Nenhum checkout foi alterado.
        self.assertEqual(
            Checkout.objects.filter(usuario=self.user).exclude(
                assinatura__isnull=True
            ).count(),
            0,
        )

    @patch.dict('os.environ', {'ASAAS_WEBHOOK_TOKEN': 'whsec_token123'})
    def test_subscription_created_estado_nao_elegivel_nao_associa(self):
        # Checkouts em estados não-elegíveis (CANCELED, EXPIRED, FAILED,
        # CONVERTED) não devem ser associados. Esses estados não entram na
        # constraint de banco, portanto podem coexistir para o mesmo usuário.
        for status in ("CANCELED", "EXPIRED", "FAILED", "CONVERTED"):
            Checkout.objects.create(
                usuario=self.user,
                asaas_checkout_id=f"chk_nao_elegivel_{status.lower()}",
                link=f"https://asaas.com/checkoutSession/show?id=chk_nao_elegivel_{status.lower()}",
                external_reference=f"fitflix-checkout-nao-elegivel-{status.lower()}-uuid",
                plano="MENSAL",
                ciclo="MONTHLY",
                valor=60.00,
                billing_type="CREDIT_CARD",
                status=status,
                link_expira_em="2026-01-08T00:00:00Z",
                reserva_expira_em="2026-01-08T00:00:00Z",
            )

        payload = {
            "id": "evt_sub_nao_elegivel",
            "event": "SUBSCRIPTION_CREATED",
            "subscription": {
                "id": "sub_nao_elegivel",
                "customer": "cus_12345",
                "status": "ACTIVE",
            }
        }

        resp = self.post_webhook(payload, token=self.valid_token)
        self.assertEqual(resp.status_code, 200)

        # Nenhum checkout deve ser associado.
        self.assertEqual(
            Checkout.objects.filter(
                usuario=self.user, assinatura__isnull=False
            ).count(),
            0,
        )

    @patch.dict('os.environ', {'ASAAS_WEBHOOK_TOKEN': 'whsec_token123'})
    def test_subscription_created_nao_sobrescreve_vinculo_existente(self):
        outra_assinatura = Assinatura.objects.create(
            usuario=self.user,
            asaas_subscription_id="sub_existente",
            plano="ANUAL",
            status="ACTIVE",
        )
        checkout = Checkout.objects.create(
            usuario=self.user,
            asaas_checkout_id="chk_so_vinculo",
            link="https://asaas.com/checkoutSession/show?id=chk_so_vinculo",
            external_reference="fitflix-checkout-so-vinculo-uuid",
            plano="MENSAL",
            ciclo="MONTHLY",
            valor=60.00,
            billing_type="CREDIT_CARD",
            status="PAID",
            link_expira_em="2026-01-08T00:00:00Z",
            reserva_expira_em="2026-01-08T00:00:00Z",
            assinatura=outra_assinatura,
        )

        payload = {
            "id": "evt_sub_created_so_vinculo",
            "event": "SUBSCRIPTION_CREATED",
            "subscription": {
                "id": "sub_novo",
                "customer": "cus_12345",
                "status": "ACTIVE",
            }
        }

        resp = self.post_webhook(payload, token=self.valid_token)
        self.assertEqual(resp.status_code, 200)

        checkout.refresh_from_db()
        self.assertEqual(checkout.assinatura_id, outra_assinatura.id)

    @patch.dict('os.environ', {'ASAAS_WEBHOOK_TOKEN': 'whsec_token123'})
    def test_subscription_created_nao_ativa_assinatura(self):
        # Assinatura PENDING deve permanecer PENDING após SUBSCRIPTION_CREATED.
        Assinatura.objects.create(
            usuario=self.user,
            asaas_subscription_id="sub_nao_ativa",
            plano="MENSAL",
            status="PENDING",
        )

        Checkout.objects.create(
            usuario=self.user,
            asaas_checkout_id="chk_nao_ativa",
            link="https://asaas.com/checkoutSession/show?id=chk_nao_ativa",
            external_reference="fitflix-checkout-nao-ativa-uuid",
            plano="MENSAL",
            ciclo="MONTHLY",
            valor=60.00,
            billing_type="CREDIT_CARD",
            status="PAID",
            link_expira_em="2026-01-08T00:00:00Z",
            reserva_expira_em="2026-01-08T00:00:00Z",
        )

        payload = {
            "id": "evt_sub_nao_ativa",
            "event": "SUBSCRIPTION_CREATED",
            "subscription": {
                "id": "sub_nao_ativa",
                "customer": "cus_12345",
                "status": "ACTIVE",
            }
        }

        resp = self.post_webhook(payload, token=self.valid_token)
        self.assertEqual(resp.status_code, 200)

        assinatura = Assinatura.objects.get(usuario=self.user)
        self.assertEqual(assinatura.status, "PENDING")

    @patch.dict('os.environ', {'ASAAS_WEBHOOK_TOKEN': 'whsec_token123'})
    def test_subscription_created_nao_converte_trial(self):
        # O trial não deve ser convertido por SUBSCRIPTION_CREATED.
        from core.models import PerfilDeTeste
        from django.utils import timezone
        from datetime import timedelta

        perfil = PerfilDeTeste.objects.create(
            usuario=self.user,
            status="ATIVO",
            iniciado_em=timezone.now(),
            expira_em=timezone.now() + timedelta(days=7),
        )

        Checkout.objects.create(
            usuario=self.user,
            asaas_checkout_id="chk_trial_nao",
            link="https://asaas.com/checkoutSession/show?id=chk_trial_nao",
            external_reference="fitflix-checkout-trial-nao-uuid",
            plano="MENSAL",
            ciclo="MONTHLY",
            valor=60.00,
            billing_type="CREDIT_CARD",
            status="PAID",
            link_expira_em="2026-01-08T00:00:00Z",
            reserva_expira_em="2026-01-08T00:00:00Z",
        )

        payload = {
            "id": "evt_sub_trial_nao",
            "event": "SUBSCRIPTION_CREATED",
            "subscription": {
                "id": "sub_trial_nao",
                "customer": "cus_12345",
                "status": "ACTIVE",
            }
        }

        resp = self.post_webhook(payload, token=self.valid_token)
        self.assertEqual(resp.status_code, 200)

        perfil.refresh_from_db()
        self.assertEqual(perfil.status, "ATIVO")

    @patch.dict('os.environ', {'ASAAS_WEBHOOK_TOKEN': 'whsec_token123'})
    def test_subscription_created_idempotente_evento_duplicado(self):
        checkout = Checkout.objects.create(
            usuario=self.user,
            asaas_checkout_id="chk_sub_idem",
            link="https://asaas.com/checkoutSession/show?id=chk_sub_idem",
            external_reference="fitflix-checkout-sub-idem-uuid",
            plano="MENSAL",
            ciclo="MONTHLY",
            valor=60.00,
            billing_type="CREDIT_CARD",
            status="PAID",
            link_expira_em="2026-01-08T00:00:00Z",
            reserva_expira_em="2026-01-08T00:00:00Z",
        )

        payload = {
            "id": "evt_sub_idem",
            "event": "SUBSCRIPTION_CREATED",
            "subscription": {
                "id": "sub_idem",
                "customer": "cus_12345",
                "status": "ACTIVE",
            }
        }

        resp1 = self.post_webhook(payload, token=self.valid_token)
        self.assertEqual(resp1.status_code, 200)
        checkout.refresh_from_db()
        self.assertEqual(checkout.assinatura_id, self.user.assinatura.id)

        resp2 = self.post_webhook(payload, token=self.valid_token)
        self.assertEqual(resp2.status_code, 200)
        checkout.refresh_from_db()
        self.assertEqual(checkout.assinatura_id, self.user.assinatura.id)

        self.assertEqual(WebhookEvent.objects.filter(
            event_id="evt_sub_idem"
        ).count(), 1)

    @patch.dict('os.environ', {'ASAAS_WEBHOOK_TOKEN': 'whsec_token123'})
    def test_subscription_created_fora_de_ordem_antes_do_checkout_paid(self):
        # SUBSCRIPTION_CREATED chega antes do checkout estar PAID:
        # não deve associar (checkout ainda em CREATING).
        checkout = Checkout.objects.create(
            usuario=self.user,
            asaas_checkout_id="chk_fora_ordem",
            link="https://asaas.com/checkoutSession/show?id=chk_fora_ordem",
            external_reference="fitflix-checkout-fora-ordem-uuid",
            plano="MENSAL",
            ciclo="MONTHLY",
            valor=60.00,
            billing_type="CREDIT_CARD",
            status="CREATING",
            link_expira_em="2026-01-08T00:00:00Z",
            reserva_expira_em="2026-01-08T00:00:00Z",
        )

        payload = {
            "id": "evt_sub_fora_ordem",
            "event": "SUBSCRIPTION_CREATED",
            "subscription": {
                "id": "sub_fora_ordem",
                "customer": "cus_12345",
                "status": "ACTIVE",
            }
        }

        resp = self.post_webhook(payload, token=self.valid_token)
        self.assertEqual(resp.status_code, 200)

        checkout.refresh_from_db()
        self.assertIsNone(checkout.assinatura_id)
        self.assertEqual(checkout.status, "CREATING")

    @patch.dict('os.environ', {'ASAAS_WEBHOOK_TOKEN': 'whsec_token123'})
    def test_payment_received_continua_funcionando(self):
        # PAYMENT_RECEIVED deve continuar ativando a assinatura.
        Assinatura.objects.create(
            usuario=self.user,
            asaas_subscription_id="sub_pg_recebido",
            plano="MENSAL",
            status="PENDING",
        )

        payload = {
            "id": "evt_pg_recebido",
            "event": "PAYMENT_RECEIVED",
            "payment": {
                "id": "pay_recebido",
                "customer": "cus_12345",
                "subscription": "sub_pg_recebido",
                "value": 60.00,
                "dueDate": "2026-08-20",
                "paymentDate": "2026-08-21",
            }
        }

        resp = self.post_webhook(payload, token=self.valid_token)
        self.assertEqual(resp.status_code, 200)

        assinatura = Assinatura.objects.get(usuario=self.user)
        self.assertEqual(assinatura.status, "ACTIVE")

        pagamento = PagamentoAsaas.objects.get(asaas_payment_id="pay_recebido")
        self.assertEqual(pagamento.status, "RECEIVED")


class AsaasClientTests(TestCase):

    @patch.dict(
        'os.environ',
        {
            'ASAAS_ENVIRONMENT': 'sandbox',
            'ASAAS_SANDBOX_API_KEY': '123',
        }
    )
    def test_client_seleciona_sandbox_corretamente(self):
        client = AsaasClient()

        self.assertEqual(
            client.base_url,
            "https://api-sandbox.asaas.com/v3"
        )
        self.assertEqual(
            client.api_key,
            "123"
        )

    @patch.dict(
        'os.environ',
        {
            'ASAAS_ENVIRONMENT': 'production',
            'ASAAS_PRODUCTION_API_KEY': '456',
        }
    )
    def test_client_seleciona_producao_corretamente(self):
        client = AsaasClient()

        self.assertEqual(
            client.base_url,
            "https://api.asaas.com/v3"
        )
        self.assertEqual(
            client.api_key,
            "456"
        )

    @patch.dict(
        'os.environ',
        {
            'ASAAS_ENVIRONMENT': 'sandbox',
            'ASAAS_SANDBOX_API_KEY': '',
        }
    )
    def test_client_falha_sem_api_key(self):
        with self.assertRaises(RuntimeError):
            AsaasClient()

    @patch.dict(
        'os.environ',
        {
            'ASAAS_ENVIRONMENT': 'sandbox',
            'ASAAS_SANDBOX_API_KEY': '123',
        }
    )
    @patch('core.services.asaas.client.requests.request')
    def test_client_get_payment(self, mock_request):
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "id": "pay_123"
        }
        mock_request.return_value = mock_response

        client = AsaasClient()
        data = client.get_payment("pay_123")

        self.assertEqual(
            data["id"],
            "pay_123"
        )

        mock_request.assert_called_with(
            "GET",
            "https://api-sandbox.asaas.com/v3/payments/pay_123",
            headers={
                "access_token": "123",
                "Content-Type": "application/json",
                "User-Agent": "Fitflix/1.0"
            },
            timeout=10
        )

    @patch.dict(
        'os.environ',
        {'ASAAS_ENVIRONMENT': 'sandbox', 'ASAAS_SANDBOX_API_KEY': 'test-key'},
    )
    @patch('core.services.asaas.client.requests.request')
    def test_client_converte_erro_http(self, mock_request):
        response = MagicMock()
        response.text = "erro simulado"
        mock_request.side_effect = requests.HTTPError(response=response)

        with self.assertRaises(AsaasAPIError):
            AsaasClient().get_account()

    @patch.dict(
        'os.environ',
        {'ASAAS_ENVIRONMENT': 'sandbox', 'ASAAS_SANDBOX_API_KEY': 'test-key'},
    )
    @patch('core.services.asaas.client.requests.request')
    def test_client_converte_timeout(self, mock_request):
        mock_request.side_effect = requests.Timeout("timeout simulado")

        with self.assertRaises(AsaasAPIError):
            AsaasClient().get_account()

    @patch.dict(
        'os.environ',
        {'ASAAS_ENVIRONMENT': 'sandbox', 'ASAAS_SANDBOX_API_KEY': 'test-key'},
    )
    @patch('core.services.asaas.client.requests.request')
    def test_client_converte_falha_de_conexao(self, mock_request):
        mock_request.side_effect = requests.ConnectionError("falha simulada")

        with self.assertRaises(AsaasAPIError):
            AsaasClient().get_account()

    @patch.dict(
        'os.environ',
        {'ASAAS_ENVIRONMENT': 'sandbox', 'ASAAS_SANDBOX_API_KEY': 'test-key'},
    )
    @patch('core.services.asaas.client.requests.request')
    def test_client_converte_erro_de_certificado_tls(self, mock_request):
        mock_request.side_effect = requests.exceptions.SSLError(
            "falha TLS simulada"
        )

        with self.assertRaises(AsaasAPIError):
            AsaasClient().get_account()

    @patch.dict(
        'os.environ',
        {'ASAAS_ENVIRONMENT': 'sandbox', 'ASAAS_SANDBOX_API_KEY': 'test-key'},
    )
    @patch('core.services.asaas.client.requests.request')
    def test_client_mantem_validacao_tls_habilitada(self, mock_request):
        response = MagicMock()
        response.status_code = 200
        response.json.return_value = {"id": "account-test"}
        mock_request.return_value = response

        AsaasClient().get_account()

        self.assertNotIn("verify", mock_request.call_args.kwargs)
        verify_settings = requests.Session().merge_environment_settings(
            "https://api-sandbox.asaas.com/v3",
            {},
            None,
            None,
            None,
        )
        self.assertIs(verify_settings["verify"], True)
        self.assertEqual(requests_certs.where(), certifi.where())

    @patch.dict(
        'os.environ',
        {
            'ASAAS_ENVIRONMENT': 'sandbox',
            'ASAAS_SANDBOX_API_KEY': '123',
        }
    )
    @patch('core.services.asaas.client.requests.request')
    def test_client_create_subscription(self, mock_request):
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "id": "sub_123",
            "status": "ACTIVE",
        }
        mock_request.return_value = mock_response

        client = AsaasClient()

        payload = {
            "customer": "cus_12345",
            "billingType": "PIX",
            "value": 99.90,
            "cycle": "MONTHLY",
            "nextDueDate": "2026-09-01",
            "description": "Fitflix - Plano Mensal",
        }

        data = client.create_subscription(payload)

        self.assertEqual(
            data["id"],
            "sub_123",
        )

        mock_request.assert_called_with(
            "POST",
            "https://api-sandbox.asaas.com/v3/subscriptions",
            headers={
                "access_token": "123",
                "Content-Type": "application/json",
                "User-Agent": "Fitflix/1.0",
            },
            json=payload,
            timeout=10,
        )

    @patch.dict(
        'os.environ',
        {
            'ASAAS_ENVIRONMENT': 'sandbox',
            'ASAAS_SANDBOX_API_KEY': '123',
        }
    )
    @patch('core.services.asaas.client.requests.request')
    def test_client_create_checkout(self, mock_request):
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "id": "chk_123",
            "link": "https://app.asaas.com/checkout/abc",
            "status": "ACTIVE",
        }
        mock_request.return_value = mock_response

        client = AsaasClient()
        payload = {
            "billingTypes": ["CREDIT_CARD"],
            "chargeTypes": ["RECURRENT"],
            "subscription": {
                "cycle": "MONTHLY",
                "nextDueDate": "2026-09-01",
                "endDate": "2027-09-01",
            },
            "callback": {
                "successUrl": "/assinatura/checkout/confirmado/",
                "cancelUrl": "/assinatura/checkout/cancelado/",
                "expiredUrl": "/assinatura/checkout/expirado/",
            },
            "minutesToExpire": 10,
            "items": [
                {
                    "name": "FitFlix - Plano MENSAL",
                    "description": "Fitflix - Plano Mensal",
                    "quantity": 1,
                    "value": 60.00,
                }
            ],
            "externalReference": "fitflix-checkout-1-uuid",
        }

        data = client.create_checkout(payload)

        self.assertEqual(data["id"], "chk_123")
        self.assertEqual(data["link"], "https://app.asaas.com/checkout/abc")
        self.assertEqual(data["status"], "ACTIVE")

        mock_request.assert_called_with(
            "POST",
            "https://api-sandbox.asaas.com/v3/checkouts",
            headers={
                "access_token": "123",
                "Content-Type": "application/json",
                "User-Agent": "Fitflix/1.0",
            },
            json=payload,
            timeout=10,
        )

    @patch.dict(
        'os.environ',
        {
            'ASAAS_ENVIRONMENT': 'sandbox',
            'ASAAS_SANDBOX_API_KEY': '123',
        }
    )
    @patch('core.services.asaas.client.requests.request')
    def test_client_create_checkout_http_error(self, mock_request):
        response = MagicMock()
        response.text = "erro simulado"
        mock_request.side_effect = requests.HTTPError(response=response)

        with self.assertRaises(AsaasAPIError):
            AsaasClient().create_checkout({})

    @patch.dict(
        'os.environ',
        {
            'ASAAS_ENVIRONMENT': 'sandbox',
            'ASAAS_SANDBOX_API_KEY': '123',
        }
    )
    @patch('core.services.asaas.client.requests.request')
    def test_client_create_checkout_auth_error(self, mock_request):
        response = MagicMock()
        response.status_code = 401
        response.text = "unauthorized"
        mock_request.return_value = response

        with self.assertRaises(AsaasAuthenticationError):
            AsaasClient().create_checkout({})

    @patch.dict(
        'os.environ',
        {
            'ASAAS_ENVIRONMENT': 'sandbox',
            'ASAAS_SANDBOX_API_KEY': '123',
        }
    )
    @patch('core.services.asaas.client.requests.request')
    def test_client_create_checkout_timeout(self, mock_request):
        mock_request.side_effect = requests.Timeout("timeout simulado")

        with self.assertRaises(AsaasAPIError):
            AsaasClient().create_checkout({})

    @patch.dict(
        'os.environ',
        {
            'ASAAS_ENVIRONMENT': 'sandbox',
            'ASAAS_SANDBOX_API_KEY': '123',
        }
    )
    @patch('core.services.asaas.client.requests.request')
    def test_client_create_checkout_no_real_call(self, mock_request):
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "id": "chk_123",
            "link": "https://app.asaas.com/checkout/abc",
            "status": "ACTIVE",
        }
        mock_request.return_value = mock_response

        AsaasClient().create_checkout({})

        mock_request.assert_called_once()
        called_url = mock_request.call_args.args[1]
        self.assertIn("/v3/checkouts", called_url)
        self.assertNotIn("api-sandbox.asaas.com/v3/checkouts?real=", called_url)


class SubscriptionServiceTests(TestCase):

    def setUp(self):
        self.user = User.objects.create_user(
            username="subscription@example.com",
            email="subscription@example.com",
        )

        self.client_mock = MagicMock()
        self.service = SubscriptionService(
            client=self.client_mock
        )

    def test_cria_assinatura_mensal(self):
        self.client_mock.create_customer.return_value = {
            "id": "cus_123"
        }

        self.client_mock.create_subscription.return_value = {
            "id": "sub_123",
            "status": "ACTIVE",
        }

        assinatura, response = self.service.create_subscription(
            user=self.user,
            plano="MENSAL",
            customer_data={
                "name": "Usuario Teste",
                "email": self.user.email,
                "cpfCnpj": "12345678909",
            },
            billing_type="PIX",
            next_due_date="2026-09-01",
        )

        self.assertEqual(
            assinatura.plano,
            "MENSAL",
        )

        self.assertEqual(
            assinatura.status,
            "PENDING",
        )

        self.assertEqual(
            assinatura.asaas_subscription_id,
            "sub_123",
        )

        self.user.refresh_from_db()

        self.assertEqual(
            self.user.asaas_customer_id,
            "cus_123",
        )

        self.client_mock.create_customer.assert_called_once()

        self.client_mock.create_subscription.assert_called_once_with(
            {
                "customer": "cus_123",
                "billingType": "PIX",
                "value": 60.00,
                "cycle": "MONTHLY",
                "nextDueDate": "2026-09-01",
                "description": "Fitflix - Plano Mensal",
                "externalReference": f"fitflix-user-{self.user.pk}",
            }
        )

    def test_reutiliza_customer_asaas_existente(self):
        self.user.asaas_customer_id = "cus_existente"
        self.user.save(
            update_fields=["asaas_customer_id"]
        )

        self.client_mock.create_subscription.return_value = {
            "id": "sub_456",
            "status": "ACTIVE",
        }

        assinatura, response = self.service.create_subscription(
            user=self.user,
            plano="MENSAL",
            billing_type="PIX",
            next_due_date="2026-09-01",
        )

        self.assertEqual(
            assinatura.asaas_subscription_id,
            "sub_456",
        )

        self.assertEqual(
            assinatura.plano,
            "MENSAL",
        )

        self.assertEqual(
            assinatura.status,
            "PENDING",
        )

        self.client_mock.create_customer.assert_not_called()

        self.client_mock.create_subscription.assert_called_once_with(
            {
                "customer": "cus_existente",
                "billingType": "PIX",
                "value": 60.00,
                "cycle": "MONTHLY",
                "nextDueDate": "2026-09-01",
                "description": "Fitflix - Plano Mensal",
                "externalReference": f"fitflix-user-{self.user.pk}",
            }
        )

    def test_nao_permite_nova_assinatura_com_status_pending(self):
        Assinatura.objects.create(
            usuario=self.user,
            asaas_subscription_id="sub_pending",
            plano="MENSAL",
            status="PENDING",
        )

        with self.assertRaises(ValueError) as context:
            self.service.create_subscription(
                user=self.user,
                plano="MENSAL",
                customer_data={
                    "name": "Usuario Teste",
                    "email": self.user.email,
                    "cpfCnpj": "12345678909",
                },
            )

        self.assertEqual(
            str(context.exception),
            "Usuário já possui uma assinatura ativa ou pendente.",
        )

        self.client_mock.create_customer.assert_not_called()
        self.client_mock.create_subscription.assert_not_called()

    def test_nao_permite_nova_assinatura_com_status_active(self):
        Assinatura.objects.create(
            usuario=self.user,
            asaas_subscription_id="sub_active",
            plano="MENSAL",
            status="ACTIVE",
        )

        with self.assertRaises(ValueError) as context:
            self.service.create_subscription(
                user=self.user,
                plano="MENSAL",
                customer_data={
                    "name": "Usuario Teste",
                    "email": self.user.email,
                    "cpfCnpj": "12345678909",
                },
            )

        self.assertEqual(
            str(context.exception),
            "Usuário já possui uma assinatura ativa ou pendente.",
        )

        self.client_mock.create_customer.assert_not_called()
        self.client_mock.create_subscription.assert_not_called()

    def test_cria_assinatura_anual(self):
        self.client_mock.create_customer.return_value = {
            "id": "cus_anual_123"
        }

        self.client_mock.create_subscription.return_value = {
            "id": "sub_anual_123",
            "status": "ACTIVE",
        }

        assinatura, response = self.service.create_subscription(
            user=self.user,
            plano="ANUAL",
            customer_data={
                "name": "Usuario Teste",
                "email": self.user.email,
                "cpfCnpj": "12345678909",
            },
            billing_type="PIX",
            next_due_date="2026-09-01",
        )

        self.assertEqual(
            assinatura.plano,
            "ANUAL",
        )

        self.assertEqual(
            assinatura.status,
            "PENDING",
        )

        self.assertEqual(
            assinatura.asaas_subscription_id,
            "sub_anual_123",
        )

        self.user.refresh_from_db()

        self.assertEqual(
            self.user.asaas_customer_id,
            "cus_anual_123",
        )

        self.client_mock.create_subscription.assert_called_once_with(
            {
                "customer": "cus_anual_123",
                "billingType": "PIX",
                "value": 500.00,
                "cycle": "YEARLY",
                "nextDueDate": "2026-09-01",
                "description": "Fitflix - Plano Anual",
                "externalReference": f"fitflix-user-{self.user.pk}",
            }
        )


class PagamentoAsaasTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="pagamento@example.com",
            email="pagamento@example.com",
            asaas_customer_id="cus_pagamento_123",
        )

        self.assinatura = Assinatura.objects.create(
            usuario=self.user,
            asaas_subscription_id="sub_123",
            status="ACTIVE",
        )

    def test_assinatura_pode_ter_varios_pagamentos(self):
        pagamento1 = PagamentoAsaas.objects.create(
            assinatura=self.assinatura,
            asaas_payment_id="pay_001",
            valor="99.90",
        )

        pagamento2 = PagamentoAsaas.objects.create(
            assinatura=self.assinatura,
            asaas_payment_id="pay_002",
            valor="99.90",
        )

        self.assertEqual(
            self.assinatura.pagamentos.count(),
            2,
        )

        self.assertEqual(
            pagamento1.status,
            "PENDING",
        )

        self.assertEqual(
            pagamento2.status,
            "PENDING",
        )

    def test_asaas_payment_id_deve_ser_unico(self):
        PagamentoAsaas.objects.create(
            assinatura=self.assinatura,
            asaas_payment_id="pay_unico",
            valor="99.90",
        )

        with self.assertRaises(IntegrityError):
            PagamentoAsaas.objects.create(
                assinatura=self.assinatura,
                asaas_payment_id="pay_unico",
                valor="99.90",
            )


@override_settings(SECURE_SSL_REDIRECT=False, RATELIMIT_ENABLE=False)
class CriarAssinaturaViewTests(TestCase):

    def setUp(self):
        self.user = User.objects.create_user(
            username="checkout@example.com",
            email="checkout@example.com",
            tipo_usuario="PERSONAL",
        )

    @patch("core.views.SubscriptionService")
    def test_cria_assinatura_mensal(self, mock_service):
        self.client.force_login(self.user)

        mock_assinatura = MagicMock()
        mock_assinatura.id = 1
        mock_assinatura.asaas_subscription_id = "sub_123"
        mock_assinatura.plano = "MENSAL"
        mock_assinatura.status = "PENDING"

        mock_service.return_value.create_subscription.return_value = (
            mock_assinatura,
            {
                "id": "sub_123",
                "status": "ACTIVE",
            },
        )

        response = self.client.post(
            "/api/assinatura/criar/",
            data=json.dumps({
                "plano": "MENSAL",
                "billing_type": "PIX",
            }),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 201)

        data = response.json()

        self.assertTrue(data["success"])
        self.assertEqual(data["assinatura_id"], 1)
        self.assertEqual(
            data["asaas_subscription_id"],
            "sub_123",
        )
        self.assertEqual(data["plano"], "MENSAL")
        self.assertEqual(data["status"], "PENDING")

        mock_service.return_value.create_subscription.assert_called_once()

    @patch("core.views.SubscriptionService")
    def test_rejeita_plano_invalido(self, mock_service):
        self.client.force_login(self.user)

        response = self.client.post(
            "/api/assinatura/criar/",
            data=json.dumps({
                "plano": "DIARIO",
                "billing_type": "PIX",
            }),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 400)

        data = response.json()

        self.assertEqual(
            data["error"],
            "Plano inválido.",
        )

        mock_service.return_value.create_subscription.assert_not_called()

    @patch("core.views.SubscriptionService")
    def test_rejeita_get(self, mock_service):
        self.client.force_login(self.user)

        response = self.client.get(
            "/api/assinatura/criar/"
        )

        self.assertEqual(response.status_code, 405)

        data = response.json()

        self.assertEqual(
            data["error"],
            "Método não permitido.",
        )

        mock_service.return_value.create_subscription.assert_not_called()

    def test_rejeita_usuario_nao_autenticado(self):
        response = self.client.post(
            "/api/assinatura/criar/",
            data=json.dumps({
                "plano": "MENSAL",
                "billing_type": "PIX",
            }),
            content_type="application/json",
        )

        self.assertNotEqual(response.status_code, 201)

    @patch("core.views.timezone.localdate")
    @patch("core.views.SubscriptionService")
    def test_cria_assinatura_anual(
        self,
        mock_service,
        mock_localdate,
    ):
        mock_localdate.return_value = date(2026, 8, 24)

        self.client.force_login(self.user)

        mock_assinatura = MagicMock()
        mock_assinatura.id = 2
        mock_assinatura.asaas_subscription_id = "sub_anual_123"
        mock_assinatura.plano = "ANUAL"
        mock_assinatura.status = "PENDING"

        mock_service.return_value.create_subscription.return_value = (
            mock_assinatura,
            {
                "id": "sub_anual_123",
                "status": "ACTIVE",
            },
        )

        response = self.client.post(
            "/api/assinatura/criar/",
            data=json.dumps({
                "plano": "ANUAL",
                "billing_type": "PIX",
            }),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 201)

        mock_service.return_value.create_subscription.assert_called_once_with(
            user=self.user,
            plano="ANUAL",
            billing_type="PIX",
            next_due_date="2026-08-25",
        )
    @patch("core.views.SubscriptionService")
    def test_aceita_billing_type_undefined(self, mock_service):
        self.client.force_login(self.user)

        mock_assinatura = MagicMock()
        mock_assinatura.id = 1
        mock_assinatura.asaas_subscription_id = "sub_undefined"
        mock_assinatura.plano = "MENSAL"
        mock_assinatura.status = "PENDING"

        mock_service.return_value.create_subscription.return_value = (
            mock_assinatura,
            {"id": "sub_undefined", "status": "ACTIVE"},
        )

        response = self.client.post(
            "/api/assinatura/criar/",
            data=json.dumps({
                "plano": "MENSAL",
                "billing_type": "UNDEFINED",
            }),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 201)

    @patch("core.views.SubscriptionService")
    def test_aceita_billing_type_boleto(self, mock_service):
        self.client.force_login(self.user)

        mock_assinatura = MagicMock()
        mock_assinatura.id = 1
        mock_assinatura.asaas_subscription_id = "sub_boleto"
        mock_assinatura.plano = "MENSAL"
        mock_assinatura.status = "PENDING"

        mock_service.return_value.create_subscription.return_value = (
            mock_assinatura,
            {"id": "sub_boleto", "status": "ACTIVE"},
        )

        response = self.client.post(
            "/api/assinatura/criar/",
            data=json.dumps({
                "plano": "MENSAL",
                "billing_type": "BOLETO",
            }),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 201)

    @patch("core.views.SubscriptionService")
    def test_aceita_billing_type_pix(self, mock_service):
        self.client.force_login(self.user)

        mock_assinatura = MagicMock()
        mock_assinatura.id = 1
        mock_assinatura.asaas_subscription_id = "sub_pix"
        mock_assinatura.plano = "MENSAL"
        mock_assinatura.status = "PENDING"

        mock_service.return_value.create_subscription.return_value = (
            mock_assinatura,
            {"id": "sub_pix", "status": "ACTIVE"},
        )

        response = self.client.post(
            "/api/assinatura/criar/",
            data=json.dumps({
                "plano": "MENSAL",
                "billing_type": "PIX",
            }),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 201)

    @patch("core.views.SubscriptionService")
    def test_aceita_billing_type_credit_card(self, mock_service):
        self.client.force_login(self.user)

        mock_assinatura = MagicMock()
        mock_assinatura.id = 1
        mock_assinatura.asaas_subscription_id = "sub_cc"
        mock_assinatura.plano = "MENSAL"
        mock_assinatura.status = "PENDING"

        mock_service.return_value.create_subscription.return_value = (
            mock_assinatura,
            {"id": "sub_cc", "status": "ACTIVE"},
        )

        response = self.client.post(
            "/api/assinatura/criar/",
            data=json.dumps({
                "plano": "MENSAL",
                "billing_type": "CREDIT_CARD",
            }),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 201)

    @patch("core.views.SubscriptionService")
    def test_rejeita_billing_type_invalido(self, mock_service):
        self.client.force_login(self.user)

        response = self.client.post(
            "/api/assinatura/criar/",
            data=json.dumps({
                "plano": "MENSAL",
                "billing_type": "INVALIDO",
            }),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("billing_type inválido", response.json()["error"])

        mock_service.return_value.create_subscription.assert_not_called()

    @patch("core.views.SubscriptionService")
    def test_usa_billing_type_padrao_pix_quando_ausente(self, mock_service):
        self.client.force_login(self.user)

        mock_assinatura = MagicMock()
        mock_assinatura.id = 1
        mock_assinatura.asaas_subscription_id = "sub_default"
        mock_assinatura.plano = "MENSAL"
        mock_assinatura.status = "PENDING"

        mock_service.return_value.create_subscription.return_value = (
            mock_assinatura,
            {"id": "sub_default", "status": "ACTIVE"},
        )

        response = self.client.post(
            "/api/assinatura/criar/",
            data=json.dumps({
                "plano": "MENSAL",
            }),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 201)

        call_args = mock_service.return_value.create_subscription.call_args
        self.assertEqual(call_args[1]["billing_type"], "PIX")

    @patch("core.views.SubscriptionService")
    def test_rejeita_billing_type_debit_card(self, mock_service):
        self.client.force_login(self.user)

        mock_assinatura = MagicMock()
        mock_assinatura.id = 1
        mock_assinatura.asaas_subscription_id = "sub_dc"
        mock_assinatura.plano = "MENSAL"
        mock_assinatura.status = "PENDING"

        mock_service.return_value.create_subscription.return_value = (
            mock_assinatura,
            {"id": "sub_dc", "status": "ACTIVE"},
        )

        response = self.client.post(
            "/api/assinatura/criar/",
            data=json.dumps({
                "plano": "MENSAL",
                "billing_type": "DEBIT_CARD",
            }),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 400)

    @patch("core.views.SubscriptionService")
    def test_rejeita_billing_type_ted(self, mock_service):
        self.client.force_login(self.user)

        mock_assinatura = MagicMock()
        mock_assinatura.id = 1
        mock_assinatura.asaas_subscription_id = "sub_ted"
        mock_assinatura.plano = "MENSAL"
        mock_assinatura.status = "PENDING"

        mock_service.return_value.create_subscription.return_value = (
            mock_assinatura,
            {"id": "sub_ted", "status": "ACTIVE"},
        )

        response = self.client.post(
            "/api/assinatura/criar/",
            data=json.dumps({
                "plano": "MENSAL",
                "billing_type": "TED",
            }),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 400)

    @patch("core.views.SubscriptionService")
    def test_rejeita_billing_type_transferencia(self, mock_service):
        self.client.force_login(self.user)

        mock_assinatura = MagicMock()
        mock_assinatura.id = 1
        mock_assinatura.asaas_subscription_id = "sub_tf"
        mock_assinatura.plano = "MENSAL"
        mock_assinatura.status = "PENDING"

        mock_service.return_value.create_subscription.return_value = (
            mock_assinatura,
            {"id": "sub_tf", "status": "ACTIVE"},
        )

        response = self.client.post(
            "/api/assinatura/criar/",
            data=json.dumps({
                "plano": "MENSAL",
                "billing_type": "TRANSFERENCIA",
            }),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 400)
