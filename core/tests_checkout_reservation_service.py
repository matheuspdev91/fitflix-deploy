"""Testes funcionais do CheckoutReservationService.

Cobertura:
- Acesso (PERSONAL autorizado; ALUNO/ADMIN não autorizados)
- Validação de plano e billing_type
- Bloqueio por Assinatura ACTIVE
- Criação completa da reserva e external_reference única
- Retorno idempotente da reserva existente (sem gerar novo UUID)
- Estados em andamento que bloqueiam; estados terminais que permitem
- IntegrityError controlado: recuperação da reserva ou propagação
- Ausência de chamadas HTTP nem instanciação de AsaasClient

Nenhum teste executa chamada real ao Asaas. O cliente HTTP é deixado de
side-effect (nunca instanciado neste camada).
"""

from datetime import timedelta
from decimal import Decimal
import uuid
from contextlib import contextmanager
from unittest.mock import patch, MagicMock

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError
from django.test import TestCase
from django.utils import timezone

from core.models import Assinatura, Checkout, Usuario
from core.services.asaas.checkout_reservation_service import (
    CheckoutReservationService,
)




class CheckoutReservationServiceTestCase(TestCase):
    """Caso de uso do serviço de reserva persistente de Checkout."""

    def setUp(self):
        self.service = CheckoutReservationService()
        self.user = Usuario.objects.create_user(
            username="personal_teste",
            email="personal@fitflix.com",
            tipo_usuario="PERSONAL",
        )
        self.pk = self.user.pk
        self.expected_expira_em = timezone.now() + timedelta(hours=24)
        self.expected_link_expira_em = timezone.now() + timedelta(minutes=10)

    # ------------------------------------------------------------------
    # Auxiliares
    # ------------------------------------------------------------------
    def _cria_reserva(self, status="CREATING", usuario=None, external_reference=None):
        if usuario is None:
            usuario = self.user
        if external_reference is None:
            external_reference = "fitflix-checkout-{pk}-{uuid}".format(
                pk=usuario.pk, uuid=str(uuid.uuid4())
            )
        return Checkout.objects.create(
            usuario=usuario,
            asaas_checkout_id=None,
            link="",
            external_reference=external_reference or "fitflix-checkout-{pk}-fixture".format(pk=self.pk),
            plano="MENSAL",
            ciclo="MONTHLY",
            valor=Decimal("60.00"),
            billing_type="CREDIT_CARD",
            status=status,
            link_expira_em=self.expected_link_expira_em,
            reserva_expira_em=self.expected_expira_em,
            desconhecido_expira_em=None,
            tentativa_envio_iniciada_em=None,
            assinatura=None,
            falha_motivo=None,
        )

    def _cria_assinatura_ativa(self):
        Assinatura.objects.create(
            usuario=self.user,
            plano="MENSAL",
            status="ACTIVE",
        )

    # ------------------------------------------------------------------
    # 1. Acesso
    # ------------------------------------------------------------------
    def test_personal_autorizado(self):
        resultado, criou = self.service.reservar_checkout(self.user, "MENSAL")
        self.assertTrue(criou)
        reserva = resultado
        self.assertEqual(reserva.usuario_id, self.pk)
        self.assertEqual(reserva.status, "CREATING")
        self.assertIsNotNone(reserva.id)

    def test_aluno_nao_autorizado(self):
        aluno = Usuario.objects.create_user(
            username="aluno_teste",
            email="aluno@fitflix.com",
            tipo_usuario="ALUNO",
        )
        with self.assertRaises(PermissionDenied):
            self.service.reservar_checkout(aluno, "MENSAL")

    def test_admin_nao_autorizado(self):
        admin = Usuario.objects.create_user(
            username="admin_teste",
            email="admin@fitflix.com",
            tipo_usuario="ADMIN",
        )
        with self.assertRaises(PermissionDenied):
            self.service.reservar_checkout(admin, "MENSAL")

    # ------------------------------------------------------------------
    # 2. Plano e billing_type
    # ------------------------------------------------------------------
    def test_plano_invalido(self):
        reserva = Usuario.objects.create_user(
            username="personal_teste2",
            email="personal2@fitflix.com",
            tipo_usuario="PERSONAL",
        )
        with self.assertRaises(ValueError):
            self.service.reservar_checkout(reserva, "INVALIDO")

    def test_billing_type_diferente_de_credit_card(self):
        reserva = Usuario.objects.create_user(
            username="personal_teste3",
            email="personal3@fitflix.com",
            tipo_usuario="PERSONAL",
        )
        with self.assertRaises(ValueError) as ctx:
            self.service.reservar_checkout(reserva, "MENSAL", billing_type="PIX")
        self.assertIn("CREDIT_CARD", str(ctx.exception))

    # ------------------------------------------------------------------
    # 3. Bloqueio por assinatura ACTIVE
    # ------------------------------------------------------------------
    def test_bloqueio_por_assinatura_ativa(self):
        reserva = Usuario.objects.create_user(
            username="personal_teste4",
            email="personal4@fitflix.com",
            tipo_usuario="PERSONAL",
        )
        Assinatura.objects.create(
            usuario=reserva,
            plano="MENSAL",
            status="ACTIVE",
        )
        with self.assertRaises(ValidationError) as ctx:
            self.service.reservar_checkout(reserva, "MENSAL")
        self.assertIn("assinatura ativa", str(ctx.exception))

    # ------------------------------------------------------------------
    # 4. Criação completa da reserva
    # ------------------------------------------------------------------
    def test_criacao_completa_reserva(self):
        resultado, criou = self.service.reservar_checkout(self.user, "MENSAL")
        self.assertTrue(criou)
        reserva = resultado
        self.assertEqual(reserva.usuario_id, self.pk)
        self.assertEqual(reserva.plano, "MENSAL")
        self.assertEqual(reserva.ciclo, "MONTHLY")
        self.assertEqual(reserva.valor, Decimal("60.00"))
        self.assertEqual(reserva.billing_type, "CREDIT_CARD")
        self.assertEqual(reserva.status, "CREATING")
        self.assertAlmostEqual(reserva.link_expira_em, self.expected_link_expira_em, delta=timedelta(minutes=1))
        self.assertAlmostEqual(reserva.reserva_expira_em, self.expected_expira_em, delta=timedelta(hours=1))

    # ------------------------------------------------------------------
    # 5. external_reference única
    # ------------------------------------------------------------------
    def test_external_reference_unica_por_tentativa(self):
        self.service.reservar_checkout(self.user, "MENSAL")
        primeira = Checkout.objects.get(usuario=self.user, status="CREATING")
        self.assertRegex(primeira.external_reference, r"^fitflix-checkout-{pk}-[0-9a-f-]+$".format(pk=self.pk))

        # Libera o estado em andamento para uma nova tentativa.
        primeira.status = "EXPIRED"
        primeira.save(update_fields=["status"])

        self.service.reservar_checkout(self.user, "MENSAL")
        segunda = Checkout.objects.get(usuario=self.user, status="CREATING")
        self.assertNotEqual(primeira.external_reference, segunda.external_reference)
        self.assertRegex(segunda.external_reference, r"^fitflix-checkout-{pk}-[0-9a-f-]+$".format(pk=self.pk))

    # ------------------------------------------------------------------
    # 6. Retorno da reserva existente sem gerar novo UUID
    # ------------------------------------------------------------------
    def test_retorno_reserva_existente_sem_novo_uuid(self):
        self.service.reservar_checkout(self.user, "MENSAL")
        self.assertEqual(Checkout.objects.filter(usuario=self.user, status="CREATING").count(), 1)
        reserva_original = Checkout.objects.get(usuario=self.user, status="CREATING")
        referencia_original = reserva_original.external_reference

        with patch(
            "core.services.asaas.checkout_reservation_service.uuid4",
            return_value="uuid-sem-novo-gerado",
        ) as mock_uuid:
            resultado, criou = self.service.reservar_checkout(self.user, "MENSAL")

        self.assertFalse(criou)
        self.assertEqual(resultado, reserva_original)
        self.assertEqual(resultado.external_reference, referencia_original)
        self.assertEqual(mock_uuid.call_count, 0)

    # ------------------------------------------------------------------
    # 7. Estados em andamento que impedem nova reserva
    # ------------------------------------------------------------------
    def test_estados_em_andamento_bloqueiam_nova_reserva(self):
        blocados = ("CREATING", "UNKNOWN", "ACTIVE", "PAID")
        for status in blocados:
            usuario = Usuario.objects.create_user(
                username="user_bloqueio_{}".format(status),
                email="user_{}@fitflix.com".format(status),
                tipo_usuario="PERSONAL",
            )
            self._cria_reserva(status=status, usuario=usuario)
            resultado, criou = self.service.reservar_checkout(usuario, "MENSAL")
            self.assertFalse(criou)
            self.assertEqual(resultado.status, status)

    # ------------------------------------------------------------------
    # 8. Estados terminais que permitem nova reserva
    # ------------------------------------------------------------------
    def test_estados_terminais_permitem_nova_reserva(self):
        terminais = ("CONVERTED", "CANCELED", "EXPIRED", "FAILED")
        for status in terminais:
            usuario = Usuario.objects.create_user(
                username="user_terminal_{}".format(status),
                email="user_terminal_{}@fitflix.com".format(status),
                tipo_usuario="PERSONAL",
            )
            self._cria_reserva(status=status, usuario=usuario)
            resultado, criou = self.service.reservar_checkout(usuario, "MENSAL")
            self.assertTrue(criou)
            self.assertEqual(resultado.status, "CREATING")


    @contextmanager
    def _forcar_violation_de_integridade(self):
        """Força IntegrityError na gravação de Checkout, simulando concorrência.

        Usa a subistituição de Checkout.save para provocar o erro de
        integridade dentro de transaction.atomic(), sem executar threads
        nem concorrência real no banco de dados.
        """
        from core.models import Checkout as CheckoutModel

        original_save = CheckoutModel.save

        def _raise_integrity(*args, **kwargs):
            raise IntegrityError("constraint_violation_simulada")

        CheckoutModel.save = _raise_integrity
        try:
            yield
        finally:
            CheckoutModel.save = original_save

    # ------------------------------------------------------------------
    # 9. IntegrityError controlado
    # ------------------------------------------------------------------
    def test_integrity_error_propaga_quando_nao_ha_reserva(self):
        with patch(
            "core.models.Checkout.objects.select_for_update",
            return_value=MagicMock(),
        ) as mock_select:
            mock_select.return_value.filter.return_value.first.return_value = None
            with self._forcar_violation_de_integridade():
                with self.assertRaises(IntegrityError):
                    self.service.reservar_checkout(self.user, "MENSAL")
        self.assertEqual(Checkout.objects.filter(usuario=self.user).count(), 0)

    def test_integrity_error_recupera_reserva_existente(self):
        reserva_concorrente = self._cria_reserva(status="CREATING")
        with patch(
            "core.models.Checkout.objects.select_for_update",
            return_value=MagicMock(),
        ) as mock_select:
            mock_select.return_value.filter.return_value.first.return_value = None
            with self._forcar_violation_de_integridade():
                resultado, criou = self.service.reservar_checkout(self.user, "MENSAL")
        self.assertFalse(criou)
        self.assertEqual(resultado.status, "CREATING")
        self.assertIsNotNone(resultado.id)
        self.assertEqual(resultado, reserva_concorrente)

    # ------------------------------------------------------------------
    # 10. Ausência de chamadas HTTP / instanciação de AsaasClient
    # ------------------------------------------------------------------
    def test_sem_chamadas_http_nem_cliente_asaas(self):
        source = open("core/services/asaas/checkout_reservation_service.py", encoding="utf-8").read()
        self.assertNotIn("AsaasClient", source)
        self.assertNotIn("requests.", source)
        self.assertNotIn("httpx.", source)
        self.assertNotIn(".post(", source)

        resultado, criou = self.service.reservar_checkout(self.user, "MENSAL")
        self.assertTrue(criou)
        self.assertIsNotNone(resultado.id)
