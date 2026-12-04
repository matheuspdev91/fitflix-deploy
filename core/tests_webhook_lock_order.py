"""Testes de regressão para a ordem de bloqueios no WebhookHandler.

Escopo: corrigir inversões de ordem de bloqueios transacionais
(Usuario → Assinatura → Checkout/PagamentoAsaas).

Estes testes verificam comportamento (estado do banco e retorno), não
apenas se select_for_update foi chamado. Não afirmam eliminação
definitiva de deadlocks com SQLite.
"""

from unittest.mock import patch

from django.test import TestCase, override_settings

from core.models import Assinatura, Checkout, PagamentoAsaas, Usuario, WebhookEvent
from core.services.asaas.webhook_handler import WebhookHandler

User = Usuario


class _BaseWebhookLockTests(TestCase):
    """Utilitários para montar payloads."""

    def _criar_usuario(self, email, customer_id):
        return User.objects.create_user(
            username=email,
            email=email,
            asaas_customer_id=customer_id,
        )

    def _payment_payload(self, event_id, event_type, **overrides):
        payment = {
            "id": event_id.replace("evt_", "pay_"),
            "customer": "cus_lock_001",
            "subscription": "sub_lock_001",
            "value": 60.00,
            "dueDate": "2026-08-20",
        }
        payment.update(overrides)
        return {
            "id": event_id,
            "event": event_type,
            "payment": payment,
        }

    def _checkout_payload(self, event_id, event_type, checkout_id="chk_lock_001"):
        return {
            "id": event_id,
            "event": event_type,
            "checkout": {"id": checkout_id},
        }

    def _run(self, payload):
        return WebhookHandler.process(payload)


class GetAssinaturaFromPaymentLockOrderTests(_BaseWebhookLockTests):
    """Testes para _get_assinatura_from_payment."""

    @override_settings(ASAAS_WEBHOOK_TOKEN="x")
    def test_caminho_com_subscription_id_processa_quando_associacao_ok(self):
        """Caminho com subscription_id: Usuario → Assinatura."""
        usuario = self._criar_usuario("lock_a@example.com", "cus_lock_001")
        Assinatura.objects.create(
            usuario=usuario,
            asaas_subscription_id="sub_lock_001",
            status="PENDING",
        )

        payload = self._payment_payload("evt_lock_sub_ok", "PAYMENT_CONFIRMED")
        resultado = self._run(payload)
        self.assertTrue(resultado)

        evento = WebhookEvent.objects.get(event_id="evt_lock_sub_ok")
        self.assertEqual(evento.status, "PROCESSED")
        assinatura = Assinatura.objects.get(asaas_subscription_id="sub_lock_001")
        self.assertEqual(assinatura.usuario_id, usuario.id)

    @override_settings(ASAAS_WEBHOOK_TOKEN="x")
    def test_assinatura_inexistente_retorna_none_e_ignora_evento(self):
        """Assinatura inexistente: não há fallback por customer."""
        self._criar_usuario("lock_inex@example.com", "cus_lock_001")

        payload = self._payment_payload(
            "evt_lock_sub_inex", "PAYMENT_CONFIRMED",
            subscription="sub_nao_existe",
        )
        resultado = self._run(payload)
        self.assertTrue(resultado)

        evento = WebhookEvent.objects.get(event_id="evt_lock_sub_inex")
        self.assertEqual(evento.status, "IGNORED")
        self.assertEqual(PagamentoAsaas.objects.count(), 0)

    @override_settings(ASAAS_WEBHOOK_TOKEN="x")
    def test_customer_divergente_do_usuario_da_assinatura_ignora(self):
        """Usuário/customer diverge: não associa pagamento de outro usuário."""
        dono = self._criar_usuario("lock_dono@example.com", "cus_dono")
        Assinatura.objects.create(
            usuario=dono,
            asaas_subscription_id="sub_dono",
            status="PENDING",
        )
        # customer do pagamento é de outro usuário.
        payload = self._payment_payload(
            "evt_lock_diverge", "PAYMENT_RECEIVED",
            subscription="sub_dono",
            customer="cus_outro_diverge",
        )
        resultado = self._run(payload)
        self.assertTrue(resultado)

        evento = WebhookEvent.objects.get(event_id="evt_lock_diverge")
        self.assertEqual(evento.status, "IGNORED")
        dono_assinatura = Assinatura.objects.get(asaas_subscription_id="sub_dono")
        self.assertNotEqual(dono_assinatura.status, "ACTIVE")
        self.assertEqual(PagamentoAsaas.objects.count(), 0)

    @override_settings(ASAAS_WEBHOOK_TOKEN="x")
    def test_associacao_alterada_antes_de_processar_revalida(self):
        """
        Associação alterada antes de adquirir os bloqueios: revalida e
        trata com segurança (agora a assinatura pertence ao usuário do
        customer).
        """
        usuario = self._criar_usuario("lock_assoc@example.com", "cus_lock_001")
        outro = self._criar_usuario("lock_outro_assoc@example.com", "cus_outro_assoc")

        assinatura = Assinatura.objects.create(
            usuario=outro,
            asaas_subscription_id="sub_assoc_alt",
            status="PENDING",
        )
        # Reatribui a assinatura para o usuário do customer antes de processar.
        assinatura.usuario = usuario
        assinatura.save(update_fields=["usuario_id"])

        payload = self._payment_payload(
            "evt_lock_assoc_alt", "PAYMENT_RECEIVED",
            subscription="sub_assoc_alt",
            customer="cus_lock_001",
        )
        resultado = self._run(payload)
        self.assertTrue(resultado)

        assinatura.refresh_from_db()
        self.assertEqual(assinatura.usuario_id, usuario.id)
        self.assertEqual(assinatura.status, "ACTIVE")

    @override_settings(ASAAS_WEBHOOK_TOKEN="x")
    def test_preserva_fallback_por_customer_id_sem_subscription(self):
        """Preservação do fallback existente por customer_id (sem subscription)."""
        usuario = self._criar_usuario("lock_fb@example.com", "cus_lock_001")
        Assinatura.objects.create(
            usuario=usuario,
            asaas_subscription_id="sub_lock_001",
            status="PENDING",
        )

        payload = {
            "id": "evt_lock_fallback",
            "event": "PAYMENT_RECEIVED",
            "payment": {
                "id": "pay_lock_fallback",
                "customer": "cus_lock_001",
                # sem subscription
                "value": 60.00,
                "dueDate": "2026-08-20",
            },
        }
        resultado = self._run(payload)
        self.assertTrue(resultado)

        assinatura = Assinatura.objects.get(asaas_subscription_id="sub_lock_001")
        self.assertEqual(assinatura.status, "ACTIVE")
        pagamento = PagamentoAsaas.objects.get(asaas_payment_id="pay_lock_fallback")
        self.assertEqual(pagamento.status, "RECEIVED")

    @override_settings(ASAAS_WEBHOOK_TOKEN="x")
    def test_usuario_inexistente_para_customer_sem_subscription_ignora(self):
        """Usuário inexistente no fallback por customer: ignora."""
        payload = {
            "id": "evt_lock_user_inex",
            "event": "PAYMENT_RECEIVED",
            "payment": {
                "id": "pay_lock_user_inex",
                "customer": "cus_nao_existe",
                "value": 60.00,
            },
        }
        resultado = self._run(payload)
        self.assertTrue(resultado)

        evento = WebhookEvent.objects.get(event_id="evt_lock_user_inex")
        self.assertEqual(evento.status, "IGNORED")


class HandleCheckoutLockOrderTests(_BaseWebhookLockTests):
    """Testes para _handle_checkout."""

    @override_settings(ASAAS_WEBHOOK_TOKEN="x")
    def test_checkout_existente_transicao_ativa(self):
        """Checkout existente: transição CREATING → ACTIVE."""
        usuario = self._criar_usuario("lock_chk_a@example.com", "cus_chk_a")
        checkout = Checkout.objects.create(
            usuario=usuario,
            asaas_checkout_id="chk_lock_chk_a",
            link="https://asaas.com/x?id=chk_lock_chk_a",
            external_reference="fitflix-lock-chk-a-uuid",
            plano="MENSAL", ciclo="MONTHLY", valor=60.00,
            billing_type="CREDIT_CARD", status="CREATING",
            link_expira_em="2026-01-08T00:00:00Z",
            reserva_expira_em="2026-01-08T00:00:00Z",
        )

        payload = self._checkout_payload(
            "evt_lock_chk_created", "CHECKOUT_CREATED",
            checkout_id="chk_lock_chk_a",
        )
        resultado = self._run(payload)
        self.assertTrue(resultado)

        checkout.refresh_from_db()
        self.assertEqual(checkout.status, "ACTIVE")

    @override_settings(ASAAS_WEBHOOK_TOKEN="x")
    def test_checkout_inexistente_ignorado(self):
        """Checkout inexistente: evento ignorado, sem criação."""
        self._criar_usuario("lock_chk_inex@example.com", "cus_chk_inex")

        payload = {
            "id": "evt_lock_chk_inex",
            "event": "CHECKOUT_PAID",
            "checkout": {"id": "chk_nao_existe"},
        }
        resultado = self._run(payload)
        self.assertTrue(resultado)

        evento = WebhookEvent.objects.get(event_id="evt_lock_chk_inex")
        self.assertEqual(evento.status, "IGNORED")

    @override_settings(ASAAS_WEBHOOK_TOKEN="x")
    def test_associacao_alterada_antes_de_bloqueios_revalida_usuario(self):
        """
        Associação alterada antes de adquirir os bloqueios: revalida que o
        Checkout continua pertencendo ao usuário esperado.
        """
        usuario = self._criar_usuario("lock_chk_assoc@example.com", "cus_chk_assoc")
        outro = self._criar_usuario("lock_chk_outro@example.com", "cus_chk_outro")

        checkout = Checkout.objects.create(
            usuario=outro,
            asaas_checkout_id="chk_lock_assoc",
            link="https://asaas.com/x?id=chk_lock_assoc",
            external_reference="fitflix-lock-chk-assoc-uuid",
            plano="MENSAL", ciclo="MONTHLY", valor=60.00,
            billing_type="CREDIT_CARD", status="CREATING",
            link_expira_em="2026-01-08T00:00:00Z",
            reserva_expira_em="2026-01-08T00:00:00Z",
        )
        # Reatribui o checkout para o usuário esperado antes de processar.
        checkout.usuario = usuario
        checkout.save(update_fields=["usuario_id"])

        payload = self._checkout_payload(
            "evt_lock_chk_assoc_alt", "CHECKOUT_PAID",
            checkout_id="chk_lock_assoc",
        )
        resultado = self._run(payload)
        self.assertTrue(resultado)

        checkout.refresh_from_db()
        self.assertEqual(checkout.status, "PAID")
        self.assertEqual(checkout.usuario_id, usuario.id)

    @override_settings(ASAAS_WEBHOOK_TOKEN="x")
    def test_preserva_todas_as_transicoes_checkout(self):
        """Preservação das transições CHECKOUT_CREATED, PAID, CANCELED, EXPIRED."""
        casos = [
            ("CHECKOUT_CREATED", "ACTIVE"),
            ("CHECKOUT_PAID", "PAID"),
            ("CHECKOUT_CANCELED", "CANCELED"),
            ("CHECKOUT_EXPIRED", "EXPIRED"),
        ]
        for evento, esperado in casos:
            usuario = self._criar_usuario(
                f"lock_trans_{evento.lower()}@example.com",
                f"cus_trans_{evento.lower()}",
            )
            checkout = Checkout.objects.create(
                usuario=usuario,
                asaas_checkout_id=f"chk_trans_{evento.lower()}",
                link=f"https://asaas.com/x?id=chk_trans_{evento.lower()}",
                external_reference=f"fitflix-trans-{evento.lower()}-uuid",
                plano="MENSAL", ciclo="MONTHLY", valor=60.00,
                billing_type="CREDIT_CARD", status="CREATING",
                link_expira_em="2026-01-08T00:00:00Z",
                reserva_expira_em="2026-01-08T00:00:00Z",
            )
            payload = {
                "id": f"evt_trans_{evento.lower()}",
                "event": evento,
                "checkout": {"id": checkout.asaas_checkout_id},
            }
            self._run(payload)
            checkout.refresh_from_db()
            self.assertEqual(checkout.status, esperado, f"Falhou para {evento}")

    @override_settings(ASAAS_WEBHOOK_TOKEN="x")
    def test_preserva_estados_terminais_nao_regredem(self):
        """Estados terminais (PAID, CANCELED, EXPIRED) não regredem."""
        usuario = self._criar_usuario("lock_term@example.com", "cus_term")
        checkout = Checkout.objects.create(
            usuario=usuario,
            asaas_checkout_id="chk_term_lock",
            link="https://asaas.com/x?id=chk_term_lock",
            external_reference="fitflix-term-lock-uuid",
            plano="MENSAL", ciclo="MONTHLY", valor=60.00,
            billing_type="CREDIT_CARD", status="PAID",
            link_expira_em="2026-01-08T00:00:00Z",
            reserva_expira_em="2026-01-08T00:00:00Z",
        )

        # Tenta regredir PAID → CREATING via CHECKOUT_CREATED.
        payload = {
            "id": "evt_term_lock_regredir",
            "event": "CHECKOUT_CREATED",
            "checkout": {"id": "chk_term_lock"},
        }
        self._run(payload)
        checkout.refresh_from_db()
        self.assertEqual(checkout.status, "PAID")

        # PAID → PAID (mesmo estado) é permitido.
        payload2 = {
            "id": "evt_term_lock_mesmo",
            "event": "CHECKOUT_PAID",
            "checkout": {"id": "chk_term_lock"},
        }
        self._run(payload2)
        checkout.refresh_from_db()
        self.assertEqual(checkout.status, "PAID")
