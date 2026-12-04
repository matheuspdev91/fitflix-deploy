from datetime import timedelta, timezone as dt_timezone

from unittest.mock import Mock, patch

from django.core.exceptions import PermissionDenied
from django.test import TestCase, override_settings
from django.utils import timezone

from core.models import Usuario
from core.services.asaas.checkout_service import (
    CheckoutService,
    CheckoutErroAmbiguo,
    CheckoutErroDefinitivo,
)
from core.services.asaas.subscription_service import PLANOS, SubscriptionService


@override_settings(ASAAS_CALLBACK_BASE_URL="https://fitflix.shardweb.app")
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

    def _response(self, checkout_id="chk_123", link=None, status="ACTIVE"):
        checkout = {"id": checkout_id, "status": status}
        if link is not None:
            checkout["link"] = link
        return {"checkout": checkout}

    def _response_plain(self, checkout_id="chk_123", status="ACTIVE"):
        """Resposta sem a chave envolvente 'checkout'."""
        checkout = {"id": checkout_id, "status": status}
        return checkout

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
        with self.assertRaises(CheckoutErroDefinitivo):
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
        with self.assertRaises(CheckoutErroDefinitivo):
            self.service.create_checkout(
                self.user, "INVALIDO", external_reference="fitflix-user-1-checkout"
            )

    # ------------------------------------------------------------------
    # Billing type
    # ------------------------------------------------------------------
    def test_billing_type_nao_permitido(self):
        with self.assertRaises(CheckoutErroDefinitivo):
            self.service.create_checkout(
                self.user,
                "MENSAL",
                billing_type="PIX",
                external_reference="fitflix-user-1-checkout",
            )

    # ------------------------------------------------------------------
    # Preço e ciclo sempre vêm de PLANOS
    # ------------------------------------------------------------------
    def test_preço_vem_de_planos(self):
        self.mock_client.create_checkout.return_value = self._response()
        self.service.create_checkout(self.user, "MENSAL", external_reference="fitflix-user-1-checkout")
        call_args = self.mock_client.create_checkout.call_args
        data = call_args[0][0]  # primeiro argumento posicional é o payload
        self.assertEqual(data["subscription"]["cycle"], PLANOS["MENSAL"]["cycle"])
        self.assertEqual(data["items"][0]["value"], float(PLANOS["MENSAL"]["value"]))

    def test_plano_mensal_envia_cycle_monthly(self):
        self.mock_client.create_checkout.return_value = self._response()
        self.service.create_checkout(self.user, "MENSAL", external_reference="ref-1")
        data = self.mock_client.create_checkout.call_args[0][0]
        self.assertEqual(data["subscription"]["cycle"], "MONTHLY")

    def test_plano_anual_envia_cycle_yearly(self):
        self.mock_client.create_checkout.return_value = self._response()
        self.service.create_checkout(self.user, "ANUAL", external_reference="ref-2")
        data = self.mock_client.create_checkout.call_args[0][0]
        self.assertEqual(data["subscription"]["cycle"], "YEARLY")

    def test_nenhum_plano_envia_end_date(self):
        self.mock_client.create_checkout.return_value = self._response()
        self.service.create_checkout(self.user, "MENSAL", external_reference="ref-3")
        data = self.mock_client.create_checkout.call_args[0][0]
        self.assertNotIn("endDate", data["subscription"])

        self.service.create_checkout(self.user, "ANUAL", external_reference="ref-4")
        data = self.mock_client.create_checkout.call_args[0][0]
        self.assertNotIn("endDate", data["subscription"])

    # ------------------------------------------------------------------
    # Callbacks — validação da URL-base (leitura dinâmica de settings)
    # ------------------------------------------------------------------
    @override_settings(ASAAS_CALLBACK_BASE_URL="https://fitflix.shardweb.app")
    def test_callback_https_valido_callbacks_absolutos(self):
        self.mock_client.create_checkout.return_value = self._response()
        self.service.create_checkout(
            self.user, "MENSAL", external_reference="ref-callback-https"
        )
        data = self.mock_client.create_checkout.call_args[0][0]
        self.assertEqual(
            data["callback"]["successUrl"],
            "https://fitflix.shardweb.app/assinatura/checkout/confirmado/",
        )
        self.assertEqual(
            data["callback"]["cancelUrl"],
            "https://fitflix.shardweb.app/assinatura/checkout/cancelado/",
        )
        self.assertEqual(
            data["callback"]["expiredUrl"],
            "https://fitflix.shardweb.app/assinatura/checkout/expirado/",
        )

    @override_settings(ASAAS_CALLBACK_BASE_URL="https://dominio.com/app/asaas")
    def test_callback_com_prefixo_de_caminho(self):
        self.mock_client.create_checkout.return_value = self._response()
        self.service.create_checkout(
            self.user, "MENSAL", external_reference="ref-callback-prefixo"
        )
        data = self.mock_client.create_checkout.call_args[0][0]
        self.assertEqual(
            data["callback"]["successUrl"],
            "https://dominio.com/app/asaas/assinatura/checkout/confirmado/",
        )

    @override_settings(ASAAS_CALLBACK_BASE_URL="https://dominio.com/")
    def test_callback_com_barra_final(self):
        self.mock_client.create_checkout.return_value = self._response()
        self.service.create_checkout(
            self.user, "MENSAL", external_reference="ref-callback-barra"
        )
        data = self.mock_client.create_checkout.call_args[0][0]
        # Não deve haver barra duplicada.
        self.assertNotIn("//assinatura", data["callback"]["successUrl"])
        self.assertEqual(
            data["callback"]["successUrl"],
            "https://dominio.com/assinatura/checkout/confirmado/",
        )

    @override_settings(ASAAS_CALLBACK_BASE_URL=None)
    def test_callback_configuracao_ausente_erro_antes_do_cliente(self):
        service = CheckoutService(client=Mock())
        with self.assertRaises(CheckoutErroDefinitivo) as ctx:
            service.create_checkout(
                self.user, "MENSAL", external_reference="ref-callback-ausente"
            )
        self.assertIn("ASAAS_CALLBACK_BASE_URL", str(ctx.exception))
        service.client.create_checkout.assert_not_called()

    @override_settings(ASAAS_CALLBACK_BASE_URL="")
    def test_callback_configuracao_vazia_erro_antes_do_cliente(self):
        service = CheckoutService(client=Mock())
        with self.assertRaises(CheckoutErroDefinitivo) as ctx:
            service.create_checkout(
                self.user, "MENSAL", external_reference="ref-callback-vazio"
            )
        self.assertIn("ASAAS_CALLBACK_BASE_URL", str(ctx.exception))
        service.client.create_checkout.assert_not_called()

    @override_settings(ASAAS_CALLBACK_BASE_URL="http://dominio-sem-ssl.com")
    def test_callback_http_rejeitado(self):
        service = CheckoutService(client=Mock())
        with self.assertRaises(CheckoutErroDefinitivo) as ctx:
            service.create_checkout(
                self.user, "MENSAL", external_reference="ref-callback-http"
            )
        self.assertIn("HTTPS", str(ctx.exception))
        service.client.create_checkout.assert_not_called()

    @override_settings(ASAAS_CALLBACK_BASE_URL="sem-dominio")
    def test_callback_sem_dominio_rejeitado(self):
        service = CheckoutService(client=Mock())
        with self.assertRaises(CheckoutErroDefinitivo) as ctx:
            service.create_checkout(
                self.user, "MENSAL", external_reference="ref-callback-nodomain"
            )
        self.assertIn("HTTPS", str(ctx.exception))
        service.client.create_checkout.assert_not_called()

    @override_settings(ASAAS_CALLBACK_BASE_URL="https://usuario:senha@dominio.com")
    def test_callback_com_credenciais_rejeitado(self):
        service = CheckoutService(client=Mock())
        with self.assertRaises(CheckoutErroDefinitivo) as ctx:
            service.create_checkout(
                self.user, "MENSAL", external_reference="ref-callback-credenciais"
            )
        self.assertIn("credenciais", str(ctx.exception))
        service.client.create_checkout.assert_not_called()

    @override_settings(ASAAS_CALLBACK_BASE_URL="https://dominio.com/?x=1")
    def test_callback_com_query_string_rejeitado(self):
        service = CheckoutService(client=Mock())
        with self.assertRaises(CheckoutErroDefinitivo) as ctx:
            service.create_checkout(
                self.user, "MENSAL", external_reference="ref-callback-query"
            )
        self.assertIn("query string", str(ctx.exception))
        service.client.create_checkout.assert_not_called()

    @override_settings(ASAAS_CALLBACK_BASE_URL="https://dominio.com/#secao")
    def test_callback_com_fragmento_rejeitado(self):
        service = CheckoutService(client=Mock())
        with self.assertRaises(CheckoutErroDefinitivo) as ctx:
            service.create_checkout(
                self.user, "MENSAL", external_reference="ref-callback-fragmento"
            )
        self.assertIn("fragmento", str(ctx.exception))
        service.client.create_checkout.assert_not_called()

    @override_settings(ASAAS_CALLBACK_BASE_URL="https://fitflix.shardweb.app")
    def test_callback_alterado_sem_recarregar_modulo(self):
        """override_settings altera o valor em tempo de execução, sem recarregar o módulo."""
        self.mock_client.create_checkout.return_value = self._response()
        self.service.create_checkout(
            self.user, "MENSAL", external_reference="ref-callback-dinamico"
        )
        data = self.mock_client.create_checkout.call_args[0][0]
        self.assertEqual(
            data["callback"]["successUrl"],
            "https://fitflix.shardweb.app/assinatura/checkout/confirmado/",
        )

    # ------------------------------------------------------------------
    # Erros de resposta da API
    # ------------------------------------------------------------------
    def test_erro_http_asaas(self):
        self.mock_client.create_checkout.side_effect = Exception("HTTP 500")
        with self.assertRaises(CheckoutErroAmbiguo):
            self.service.create_checkout(
                self.user,
                "MENSAL",
                external_reference="fitflix-user-1-checkout",
            )

    def test_resposta_nao_e_dicionario(self):
        self.mock_client.create_checkout.return_value = "não é um dicionário"
        with self.assertRaises(CheckoutErroAmbiguo):
            self.service.create_checkout(
                self.user,
                "MENSAL",
                external_reference="fitflix-user-1-checkout",
            )

    def test_resposta_sem_id(self):
        resp = {"checkout": {"status": "ACTIVE"}}
        self.mock_client.create_checkout.return_value = resp
        with self.assertRaises(CheckoutErroAmbiguo):
            self.service.create_checkout(
                self.user,
                "MENSAL",
                external_reference="fitflix-user-1-checkout",
            )

    def test_checkout_como_string(self):
        resp = {"checkout": "não é um dicionário"}
        self.mock_client.create_checkout.return_value = resp
        with self.assertRaises(CheckoutErroAmbiguo):
            self.service.create_checkout(
                self.user, "MENSAL", external_reference="ref-checkout-string"
            )

    def test_checkout_como_lista(self):
        resp = {"checkout": [1, 2, 3]}
        self.mock_client.create_checkout.return_value = resp
        with self.assertRaises(CheckoutErroAmbiguo):
            self.service.create_checkout(
                self.user, "MENSAL", external_reference="ref-checkout-lista"
            )

    def test_id_numerico_rejeitado(self):
        resp = {"checkout": {"id": 12345, "status": "ACTIVE"}}
        self.mock_client.create_checkout.return_value = resp
        with self.assertRaises(CheckoutErroAmbiguo):
            self.service.create_checkout(
                self.user, "MENSAL", external_reference="ref-id-numerico"
            )

    def test_id_vazio_rejeitado(self):
        resp = {"checkout": {"id": "   ", "status": "ACTIVE"}}
        self.mock_client.create_checkout.return_value = resp
        with self.assertRaises(CheckoutErroAmbiguo):
            self.service.create_checkout(
                self.user, "MENSAL", external_reference="ref-id-vazio"
            )

    def test_id_com_espacos_laterais_normalizado(self):
        resp = {"checkout": {"id": "  chk_999  ", "status": "ACTIVE"}}
        self.mock_client.create_checkout.return_value = resp
        result = self.service.create_checkout(
            self.user, "MENSAL", external_reference="ref-id-espacos"
        )
        self.assertEqual(result["id"], "chk_999")
        self.assertEqual(
            result["link"],
            "https://asaas.com/checkoutSession/show?id=chk_999",
        )

    def test_id_caracteres_especiais_url_codificada(self):
        resp = {"checkout": {"id": "chk_abc def!@#", "status": "ACTIVE"}}
        self.mock_client.create_checkout.return_value = resp
        result = self.service.create_checkout(
            self.user, "MENSAL", external_reference="ref-id-especial"
        )
        self.assertEqual(result["id"], "chk_abc def!@#")
        self.assertIn("id=", result["link"])
        self.assertNotIn(" ", result["link"])

    def test_resposta_com_id_monta_link_sem_exigir_link_na_resposta(self):
        resp = {"checkout": {"id": "chk_999", "status": "ACTIVE"}}
        self.mock_client.create_checkout.return_value = resp
        result = self.service.create_checkout(
            self.user, "MENSAL", external_reference="fitflix-user-1-checkout"
        )
        self.assertEqual(result["id"], "chk_999")
        self.assertEqual(
            result["link"],
            "https://asaas.com/checkoutSession/show?id=chk_999",
        )
        self.assertEqual(result["status"], "ACTIVE")

    def test_resposta_plana_sem_chave_checkout(self):
        self.mock_client.create_checkout.return_value = self._response_plain()
        result = self.service.create_checkout(
            self.user, "MENSAL", external_reference="fitflix-user-1-checkout"
        )
        self.assertEqual(result["id"], "chk_123")

    # ------------------------------------------------------------------
    # Formato de nextDueDate
    # ------------------------------------------------------------------
    def test_next_de_date_formato_yyyymmdd_hhmmss(self):
        self.mock_client.create_checkout.return_value = self._response()
        with patch(
            "core.services.asaas.checkout_service.timezone"
        ) as mock_tz:
            mock_tz.now.return_value = timezone.datetime(
                2026, 12, 3, 10, 30, 0, tzinfo=dt_timezone.utc
            )
            self.service.create_checkout(
                self.user, "MENSAL", external_reference="ref-nextdue"
            )
            data = self.mock_client.create_checkout.call_args[0][0]
            self.assertEqual(
                data["subscription"]["nextDueDate"],
                "2026-12-04 10:30:00",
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

    def test_criacao_nao_modifica_assinatura_nem_trial_no_banco(self):
        """Criação de checkout não altera status de assinatura nem trial."""
        from core.models import Assinatura, PerfilDeTeste

        self.mock_client.create_checkout.return_value = self._response()

        assinatura = Assinatura.objects.create(
            usuario=self.user,
            plano="MENSAL",
            status="PENDING",
        )
        PerfilDeTeste.objects.create(
            usuario=self.user,
            status="ATIVO",
            iniciado_em=timezone.now(),
            expira_em=timezone.now() + timedelta(days=7),
        )

        self.service.create_checkout(
            self.user, "MENSAL", external_reference="ref-nao-modifica-banco"
        )

        assinatura.refresh_from_db()
        self.assertEqual(assinatura.status, "PENDING")

        perfil = self.user.perfil_de_teste
        self.assertEqual(perfil.status, "ATIVO")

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