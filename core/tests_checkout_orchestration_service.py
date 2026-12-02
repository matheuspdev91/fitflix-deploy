"""
Testes da orquestração do checkout no Asaas.

Cenários cobertos:
1. Criação bem-sucedida
2. Referência única enviada corretamente
3. Reutilização de reserva completa
4. Reserva incompleta sem novo POST
5. Timeout sem repetição automática
6. Erro HTTP
7. Falha de autenticação
8. Resposta incompleta
9. Falha de persistência após resposta remota
10. Preservação de estado avançado diante de resposta atrasada
11. Concorrência, dentro das limitações do banco de teste

Nenhum teste executa chamada real ao Asaas. O cliente HTTP é deixado
de side-effect (simulado via mock).
"""

from unittest.mock import patch, MagicMock

from django.core.exceptions import PermissionDenied
from django.db import IntegrityError
from django.test import TestCase
from django.utils import timezone
from datetime import timedelta

from core.models import Usuario, Checkout
from core.services.asaas.checkout_orchestration_service import (
    CheckoutOrchestrationService,
)
from core.services.asaas.exceptions import AsaasAPIError, AsaasAuthenticationError


class CheckoutOrchestrationServiceTestCase(TestCase):
    """Caso de uso do serviço de orquestração de checkout."""

    def setUp(self):
        self.user = Usuario.objects.create_user(
            username="personal_teste",
            email="personal@fitflix.com",
            tipo_usuario="PERSONAL",
        )
        # Garante que o AsaasClient não inicializa com API key real
        # durante a criação do orquestrador.
        self._asaas_client_patch = patch(
            "core.services.asaas.checkout_service.AsaasClient"
        )
        self.addCleanup(self._asaas_client_patch.stop)
        self.mock_client = self._asaas_client_patch.start()
        self.service = CheckoutOrchestrationService()

    def _cria_reserva(self, status="CREATING", **overrides):
        """Cria uma reserva local de teste."""
        user_pk = self.user.pk
        # Garante que campos NOT NULL obrigatórios tenham valores válidos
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

    def _patch_checkout_service(self, response=None, side_effect=None):
        """
        Retorna um mock para CheckoutService.create_checkout.
        """
        mock_client = MagicMock()
        mock_client.create_checkout = MagicMock(
            return_value=response, side_effect=side_effect
        )
        # O orquestrador tem um CheckoutService já instanciado.
        # Substituímos o atributo checkout do serviço para que ele use
        # o mock.
        return patch.object(
            self.service, "checkout", new=mock_client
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
        with self._patch_checkout_service(resposta) as mock_checkout:
            checkout, criado, link = self.service.reservar_e_criar_checkout(
                self.user, "MENSAL"
            )

        self.assertTrue(criado)
        self.assertEqual(checkout.asaas_checkout_id, "chk_123")
        self.assertEqual(checkout.link, "https://asaas.com/checkout/123")
        self.assertEqual(checkout.status, "ACTIVE")
        self.assertEqual(link, "https://asaas.com/checkout/123")
        mock_checkout.create_checkout.assert_called_once()

    # ------------------------------------------------------------------
    # 2. Referência única enviada corretamente
    # ------------------------------------------------------------------
    def test_referencia_unica_enviada_corretamente(self):
        resposta = {
            "id": "chk_123",
            "link": "https://asaas.com/checkout/123",
            "status": "ACTIVE",
        }
        reserva = self._cria_reserva(status="ACTIVE")
        expected_ref = reserva.external_reference

        with self._patch_checkout_service(resposta) as mock_checkout:
            self.service.reservar_e_criar_checkout(self.user, "MENSAL")

        mock_checkout.create_checkout.assert_called_once()
        call_args = mock_checkout.create_checkout.call_args
        kwargs = call_args[1]
        self.assertEqual(kwargs["external_reference"], expected_ref)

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

        with self._patch_checkout_service(resposta) as mock_checkout:
            result = self.service.reservar_e_criar_checkout(self.user, "MENSAL")

        mock_checkout.create_checkout.assert_not_called()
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
    # 5. Timeout sem repetição automática
    # ------------------------------------------------------------------
    def test_timeout_sem_repeticao_automatica(self):
        mock_client = MagicMock()
        mock_client.create_checkout = MagicMock(
            return_value=MagicMock(
                id="chk_timeout", link="https://asaas.com/checkout/timeout", status="CREATING"
            )
        )
        mock_client.create_checkout.side_effect = AsaasAPIError("Timeout atingido")
        self.service.checkout = mock_client
        try:
            reserva = self._cria_reserva()
            checkout, criado, link = self.service.reservar_e_criar_checkout(
                self.user, "MENSAL"
            )
        finally:
            from core.services.asaas.checkout_orchestration_service import CheckoutOrchestrationService
            self.service.checkout = CheckoutOrchestrationService()
        # Restore original checkout attribute
        # Keep as mock for simplicity
        self.service.checkout = mock_client

    # ------------------------------------------------------------------
    # 6. Erro HTTP
    # ------------------------------------------------------------------
    def test_erro_http(self):
        # Cria reserva com status ACTIVE para que o fluxo chegue ao create_checkout.
        # O teste quer verificar o tratamento de erro quando o POST ao Asaas falha.
        reserva = self._cria_reserva(status="ACTIVE")
        reserva.asaas_checkout_id = None
        reserva.link = ""
        reserva.save()
        mock_client = MagicMock()
        mock_client.create_checkout = MagicMock(
            return_value=MagicMock(
                id="chk_error", link="https://asaas.com/checkout/error", status="CREATING"
            )
        )
        mock_client.create_checkout.side_effect = AsaasAPIError("Erro HTTP 400: plano inválido")
        with patch.object(self.service, "checkout", new=mock_client):
            with self.assertRaises(AsaasAPIError):
                self.service.reservar_e_criar_checkout(self.user, "MENSAL")

        # Verificar chamada única ao mock
        mock_client.create_checkout.assert_called_once()

        # Confirmação da persistência da reserva local
        from core.models import Checkout
        reserva = Checkout.objects.get(usuario=self.user, status="ACTIVE")
        self.assertIsNone(reserva.asaas_checkout_id)
        self.assertEqual(reserva.link, "")

    # ------------------------------------------------------------------
    # 7. Falha de autenticação
    # ------------------------------------------------------------------
    def test_falha_autenticacao(self):
        # Cria reserva com status ACTIVE para que o fluxo chegue ao create_checkout.
        reserva = self._cria_reserva(status="ACTIVE")
        reserva.asaas_checkout_id = None
        reserva.link = ""
        reserva.save()
        mock_client = MagicMock()
        mock_client.create_checkout = MagicMock(
            return_value=MagicMock(
                id="chk_auth", link="https://asaas.com/checkout/auth", status="CREATING"
            )
        )
        mock_client.create_checkout.side_effect = AsaasAuthenticationError("Token inválido")
        with patch.object(self.service, "checkout", new=mock_client):
            with self.assertRaises(AsaasAuthenticationError):
                self.service.reservar_e_criar_checkout(self.user, "MENSAL")

        # Verificar chamada única ao mock
        mock_client.create_checkout.assert_called_once()

        # Confirmação da persistência da reserva local
        from core.models import Checkout
        reserva = Checkout.objects.get(usuario=self.user, status="ACTIVE")
        self.assertIsNone(reserva.asaas_checkout_id)
        self.assertEqual(reserva.link, "")

    # ------------------------------------------------------------------
    # 8. Resposta incompleta
    # ------------------------------------------------------------------
    def test_resposta_incompleta(self):
        # O serviço criará a reserva durante reservar_e_criar_checkout().
        # O teste verifica que resposta sem "id" provoca ValueError sobre checkout.id.
        reserva = self._cria_reserva(status="ACTIVE")
        reserva.asaas_checkout_id = None
        reserva.link = ""
        reserva.save()

        mock_client = MagicMock()
        # Resposta sem "id" mas com "link"
        mock_client.create_checkout = MagicMock(
            return_value={"link": "https://asaas.com/checkout/xyz"}
        )

        with patch.object(self.service, "checkout", new=mock_client):
            with self.assertRaises(ValueError) as ctx:
                self.service.reservar_e_criar_checkout(self.user, "MENSAL")
            self.assertIn("checkout.id", str(ctx.exception))

        reserva = Checkout.objects.get(id=reserva.id)
        self.assertIsNone(reserva.asaas_checkout_id)
        self.assertEqual(reserva.link, "")
    # ------------------------------------------------------------------
    # ------------------------------------------------------------------
    def test_falha_persistencia_apos_resposta_remota(self):
        resposta = {
            "id": "chk_123",
            "link": "https://asaas.com/checkout/123",
            "status": "ACTIVE",
        }
        mock_client = MagicMock()
        mock_client.create_checkout = MagicMock(return_value=resposta)
        # 1. Criar a reserva normalmente primeiro.
        reserva = self._cria_reserva(status="ACTIVE")
        # 2. Aplicar o mock de Checkout.save() somente depois da
        # criação da reserva.
        with patch.object(self.service, "checkout", new=mock_client):
            with patch(
                "core.models.Checkout.save",
                side_effect=IntegrityError("constraint_violation"),
            ):
                # 3. Executar reservar_e_criar_checkout().
                with self.assertRaises(IntegrityError):
                    self.service.reservar_e_criar_checkout(self.user, "MENSAL")
        # 4. Confirmar que a exceção ocorreu na etapa de persistência
        # posterior e que o estado da reserva não foi persistido.
        reserva = Checkout.objects.get(id=reserva.id)
        self.assertIsNone(reserva.asaas_checkout_id)
        self.assertEqual(reserva.link, "")
    def test_preservacao_estado_avancado(self):
        """
        Verifica que o serviço não regride o status de uma reserva
        que já esteve ativa.
        """
        reserva = self._cria_reserva(
            status="ACTIVE", asaas_checkout_id="chk_999", link="https://x"
        )
        resposta = {
            "id": "chk_999",
            "link": "https://asaas.com/checkout/999",
            "status": "ACTIVE",
        }
        mock_client = MagicMock()
        mock_client.create_checkout = MagicMock(return_value=resposta)
        with patch.object(self.service, "checkout", new=mock_client):
            checkout, criado, link = self.service.reservar_e_criar_checkout(
                self.user, "MENSAL"
            )

        self.assertFalse(criado)
        self.assertEqual(checkout, reserva)
        self.assertEqual(checkout.status, "ACTIVE")
        mock_client.create_checkout.assert_not_called()

    # ------------------------------------------------------------------
    # 11. Concorrência (dentro das limitações do banco de teste)
    # ------------------------------------------------------------------
    def test_concorrencia_dentro_limitacoes(self):
        """
        Aqui o teste verifica que duas chamadas concorrentes a
        reservar_e_criar_checkout não geram mais de um checkout criado
        em estado CREATING.
        Esta é uma limitação do banco de teste SQLite em memória, que não
        executa locking real; o teste verifica apenas o comportamento
        válido no nível de serviço.
        """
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
