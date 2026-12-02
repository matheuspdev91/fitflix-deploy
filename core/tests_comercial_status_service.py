"""
Testes unitários para ComercialStatusService.

Cobre todas as combinações de trial e assinatura definidas na máquina de
estados comercial, incluindo o limite exato de expiração do trial.

Este arquivo NÃO modifica:
- core/decorators.py
- core/views.py
- core/urls.py
- Templates
- Modelos
- Migrations
- Webhook Asaas
- SubscriptionService
- PerfilDeTesteService
"""

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AbstractUser
from django.test import TestCase, override_settings
from django.utils import timezone

from core.models import Assinatura, PerfilDeTeste, Usuario
from core.services.comercial.status_service import (
    ComercialStatusService,
    SituacaoComercial,
)


@override_settings(
    FITFLIX_TRIAL_LAUNCH_AT=None,  # Desabilita a regra de lancamento official
)
class ComercialStatusServiceTests(TestCase):
    """
    Testa a classificacao da regra comercial para todos os estados
    possiveis de trial e assinatura.
    """

    def setUp(self):
        self.user_model = get_user_model()
        self.service = ComercialStatusService()

        # Criar um usuario PERSONAL para os testes
        self.personal = self.user_model.objects.create_user(
            username="personal@example.com",
            email="personal@example.com",
            password="senha123",
            tipo_usuario="PERSONAL",
        )

        # Criar um usuario ALUNO para os testes
        self.aluno = self.user_model.objects.create_user(
            username="aluno@example.com",
            email="aluno@example.com",
            password="senha123",
            tipo_usuario="ALUNO",
        )

        # Criar um usuario ADMIN para os testes
        self.admin = self.user_model.objects.create_user(
            username="admin@example.com",
            email="admin@example.com",
            password="senha123",
            tipo_usuario="ADMIN",
        )

    # ------------------------------------------------------------------
    # AUXILIARES DE DATA
    # ------------------------------------------------------------------

    @classmethod
    def _agora(cls, dias=0, horas=0, minutos=0, segundos=0):
        """Instante timezone-aware controlado."""
        from datetime import timedelta

        from django.utils import timezone

        base = timezone.now()
        return base + timedelta(
            days=dias,
            hours=horas,
            minutes=minutos,
            seconds=segundos,
        )

    def _criar_perfil_teste(
        self,
        usuario,
        status="ATIVO",
        expira_em=None,
    ):
        """
        Cria um PerfilDeTeste com os valores controlados.

        Args:
            usuario: instancia do usuario
            status: ATIVO, CONVERTIDO, ENCERRADO ou CANCELADO
            expira_em: instante de expiracao (datetime aware).
                      Se None, usa agora + 7 dias.
        """
        from datetime import timedelta

        from django.utils import timezone

        if expira_em is None:
            expira_em = self._agora(dias=7)

        perfil, created = PerfilDeTeste.objects.get_or_create(
            usuario=usuario,
            defaults={
                "status": status,
                "iniciado_em": self._agora(),
                "expira_em": expira_em,
                "finalizado_em": None,
                "convertido_em": None,
            },
        )
        return perfil

    def _criar_assinatura(
        self,
        usuario,
        status="NAO_POSSUI",
    ):
        """
        Cria ou retorna a assinatura do usuario.

        Se status == "NAO_POSSUI", nao cria a assinatura.
        """
        if status == "NAO_POSSUI":
            Assinatura.objects.filter(usuario=usuario).delete()
            return None

        assinatura, created = Assinatura.objects.get_or_create(
            usuario=usuario,
            defaults={"status": status, "plano": "MENSAL"},
        )
        return assinatura

    # ------------------------------------------------------------------
    # TESTES BÁSICOS
    # ------------------------------------------------------------------

    def test_personal_sem_trial_sem_assinatura(self):
        """PERSONAL sem trial e sem assinatura => SEM_TRIAL, acesso negado."""
        perfil = None
        assinatura = None

        status = self.service.get_status_comercial(self.personal)
        self.assertEqual(status.situacao, SituacaoComercial.SEM_TRIAL)
        self.assertFalse(status.tem_acesso_comercial)
        self.assertEqual(status.tipo_usuario, "PERSONAL")

    def test_personal_trial_ativo_valido(self):
        """PERSONAL com trial ATIVO e valido => TRIAL_ATIVO, acesso True."""
        self._criar_perfil_teste(self.personal, status="ATIVO")

        status = self.service.get_status_comercial(self.personal)
        self.assertEqual(status.situacao, SituacaoComercial.TRIAL_ATIVO)
        self.assertTrue(status.tem_acesso_comercial)

    def test_personal_trial_ativo_com_pending(self):
        """Trial ATIVO + assinatura PENDING => TRIAL_ATIVO, acesso True."""
        self._criar_perfil_teste(self.personal, status="ATIVO")
        self._criar_assinatura(self.personal, status="PENDING")

        status = self.service.get_status_comercial(self.personal)
        self.assertEqual(status.situacao, SituacaoComercial.TRIAL_ATIVO)
        self.assertTrue(status.tem_acesso_comercial)

    def test_personal_trial_ativo_com_overdue(self):
        """Trial ATIVO + assinatura OVERDUE => TRIAL_ATIVO, acesso True."""
        self._criar_perfil_teste(self.personal, status="ATIVO")
        self._criar_assinatura(self.personal, status="OVERDUE")

        status = self.service.get_status_comercial(self.personal)
        self.assertEqual(status.situacao, SituacaoComercial.TRIAL_ATIVO)
        self.assertTrue(status.tem_acesso_comercial)

    def test_personal_trial_ativo_com_cancelled(self):
        """Trial ATIVO + assinatura CANCELLED => TRIAL_ATIVO, acesso True."""
        self._criar_perfil_teste(self.personal, status="ATIVO")
        self._criar_assinatura(self.personal, status="CANCELLED")

        status = self.service.get_status_comercial(self.personal)
        self.assertEqual(status.situacao, SituacaoComercial.TRIAL_ATIVO)
        self.assertTrue(status.tem_acesso_comercial)

    def test_personal_trial_expirado_sem_assinatura(self):
        """Trial expirado sem assinatura => TRIAL_EXPIRADO, acesso False."""
        agora = self._agora()
        expira_em = agora - timedelta(days=1)
        self._criar_perfil_teste(self.personal, status="ATIVO", expira_em=expira_em)

        status = self.service.get_status_comercial(self.personal)
        self.assertEqual(status.situacao, SituacaoComercial.TRIAL_EXPIRADO)
        self.assertFalse(status.tem_acesso_comercial)

    def test_personal_trial_expirado_com_active(self):
        """Trial expirado com assinatura ACTIVE => ASSINATURA_ATIVA, acesso True."""
        agora = self._agora()
        expira_em = agora - timedelta(days=1)
        self._criar_perfil_teste(self.personal, status="ATIVO", expira_em=expira_em)
        self._criar_assinatura(self.personal, status="ACTIVE")

        status = self.service.get_status_comercial(self.personal)
        self.assertEqual(status.situacao, SituacaoComercial.ASSINATURA_ATIVA)
        self.assertTrue(status.tem_acesso_comercial)

    def test_personal_trial_convertido_com_active(self):
        """Trial CONVERTIDO + assinatura ACTIVE => ASSINATURA_ATIVA, acesso True."""
        agora = self._agora()
        expira_em = agora + timedelta(days=7)
        self._criar_perfil_teste(self.personal, status="CONVERTIDO", expira_em=expira_em)
        self._criar_assinatura(self.personal, status="ACTIVE")

        status = self.service.get_status_comercial(self.personal)
        self.assertEqual(status.situacao, SituacaoComercial.ASSINATURA_ATIVA)
        self.assertTrue(status.tem_acesso_comercial)

    def test_personal_trial_convertido_com_pending(self):
        """Trial CONVERTIDO + assinatura PENDING => PAGAMENTO_PENDENTE, acesso False."""
        agora = self._agora()
        expira_em = agora + timedelta(days=7)
        self._criar_perfil_teste(self.personal, status="CONVERTIDO", expira_em=expira_em)
        self._criar_assinatura(self.personal, status="PENDING")

        status = self.service.get_status_comercial(self.personal)
        self.assertEqual(status.situacao, SituacaoComercial.PAGAMENTO_PENDENTE)
        self.assertFalse(status.tem_acesso_comercial)

    def test_personal_trial_convertido_com_overdue(self):
        """Trial CONVERTIDO + assinatura OVERDUE => ASSINATURA_VENCIDA, acesso False."""
        agora = self._agora()
        expira_em = agora + timedelta(days=7)
        self._criar_perfil_teste(self.personal, status="CONVERTIDO", expira_em=expira_em)
        self._criar_assinatura(self.personal, status="OVERDUE")

        status = self.service.get_status_comercial(self.personal)
        self.assertEqual(status.situacao, SituacaoComercial.ASSINATURA_VENCIDA)
        self.assertFalse(status.tem_acesso_comercial)

    def test_personal_trial_convertido_com_cancelled(self):
        """Trial CONVERTIDO + assinatura CANCELLED => ASSINATURA_CANCELADA, acesso False."""
        agora = self._agora()
        expira_em = agora + timedelta(days=7)
        self._criar_perfil_teste(self.personal, status="CONVERTIDO", expira_em=expira_em)
        self._criar_assinatura(self.personal, status="CANCELLED")

        status = self.service.get_status_comercial(self.personal)
        self.assertEqual(status.situacao, SituacaoComercial.ASSINATURA_CANCELADA)
        self.assertFalse(status.tem_acesso_comercial)

    def test_personal_trial_cancelado_sem_assinatura(self):
        """Trial CANCELADO sem assinatura => SEM_TRIAL, acesso False."""
        self._criar_perfil_teste(self.personal, status="CANCELADO")

        status = self.service.get_status_comercial(self.personal)
        self.assertEqual(status.situacao, SituacaoComercial.SEM_TRIAL)
        self.assertFalse(status.tem_acesso_comercial)

    def test_personal_trial_cancelado_com_active(self):
        """Trial CANCELADO + assinatura ACTIVE => ASSINATURA_ATIVA, acesso True."""
        agora = self._agora()
        expira_em = agora + timedelta(days=7)
        self._criar_perfil_teste(self.personal, status="CANCELADO", expira_em=expira_em)
        self._criar_assinatura(self.personal, status="ACTIVE")

        status = self.service.get_status_comercial(self.personal)
        self.assertEqual(status.situacao, SituacaoComercial.ASSINATURA_ATIVA)
        self.assertTrue(status.tem_acesso_comercial)

    def test_personal_trial_cancelado_com_pending(self):
        """Trial CANCELADO + assinatura PENDING => PAGAMENTO_PENDENTE, acesso False."""
        agora = self._agora()
        expira_em = agora + timedelta(days=7)
        self._criar_perfil_teste(self.personal, status="CANCELADO", expira_em=expira_em)
        self._criar_assinatura(self.personal, status="PENDING")

        status = self.service.get_status_comercial(self.personal)
        self.assertEqual(status.situacao, SituacaoComercial.PAGAMENTO_PENDENTE)
        self.assertFalse(status.tem_acesso_comercial)

    def test_personal_trial_cancelado_com_overdue(self):
        """Trial CANCELADO + assinatura OVERDUE => ASSINATURA_VENCIDA, acesso False."""
        agora = self._agora()
        expira_em = agora + timedelta(days=7)
        self._criar_perfil_teste(self.personal, status="CANCELADO", expira_em=expira_em)
        self._criar_assinatura(self.personal, status="OVERDUE")

        status = self.service.get_status_comercial(self.personal)
        self.assertEqual(status.situacao, SituacaoComercial.ASSINATURA_VENCIDA)
        self.assertFalse(status.tem_acesso_comercial)

    def test_personal_trial_cancelado_com_cancelled(self):
        """Trial CANCELADO + assinatura CANCELLED => ASSINATURA_CANCELADA, acesso False."""
        agora = self._agora()
        expira_em = agora + timedelta(days=7)
        self._criar_perfil_teste(self.personal, status="CANCELADO", expira_em=expira_em)
        self._criar_assinatura(self.personal, status="CANCELLED")

        status = self.service.get_status_comercial(self.personal)
        self.assertEqual(status.situacao, SituacaoComercial.ASSINATURA_CANCELADA)
        self.assertFalse(status.tem_acesso_comercial)

    def test_personal_sem_trial_com_active(self):
        """Sem trial + assinatura ACTIVE => ASSINATURA_ATIVA, acesso True."""
        self._criar_assinatura(self.personal, status="ACTIVE")

        status = self.service.get_status_comercial(self.personal)
        self.assertEqual(status.situacao, SituacaoComercial.ASSINATURA_ATIVA)
        self.assertTrue(status.tem_acesso_comercial)

    def test_personal_sem_trial_com_pending(self):
        """Sem trial + assinatura PENDING => PAGAMENTO_PENDENTE, acesso False."""
        self._criar_assinatura(self.personal, status="PENDING")

        status = self.service.get_status_comercial(self.personal)
        self.assertEqual(status.situacao, SituacaoComercial.PAGAMENTO_PENDENTE)
        self.assertFalse(status.tem_acesso_comercial)

    def test_personal_sem_trial_com_overdue(self):
        """Sem trial + assinatura OVERDUE => ASSINATURA_VENCIDA, acesso False."""
        self._criar_assinatura(self.personal, status="OVERDUE")

        status = self.service.get_status_comercial(self.personal)
        self.assertEqual(status.situacao, SituacaoComercial.ASSINATURA_VENCIDA)
        self.assertFalse(status.tem_acesso_comercial)

    def test_personal_sem_trial_com_cancelled(self):
        """Sem trial + assinatura CANCELLED => ASSINATURA_CANCELADA, acesso False."""
        self._criar_assinatura(self.personal, status="CANCELLED")

        status = self.service.get_status_comercial(self.personal)
        self.assertEqual(status.situacao, SituacaoComercial.ASSINATURA_CANCELADA)
        self.assertFalse(status.tem_acesso_comercial)

    # ------------------------------------------------------------------
    # TESTES DE FALHA / LIMITE
    # ------------------------------------------------------------------

    def test_personal_limite_exato_expiracao(self):
        """
        No limite exato: agora == expira_em => trial expirado.
        Usa datetime com precisao de segundo.

        Comparacao de tempo: o relogio e congelado durante a verificacao
        para garantir que timezone.now() retornado pelo servico seja
        EXATAMENTE igual a expira_em, eliminando qualquer variacao de
        relogio entre a captura do agora e a consulta no servico.
        """
        from unittest.mock import patch

        agora_fixo = self._agora()
        with patch(
            "django.utils.timezone.now",
            return_value=agora_fixo,
        ):
            self._criar_perfil_teste(
                self.personal,
                status="ATIVO",
                expira_em=agora_fixo,
            )

            status = self.service.get_status_comercial(self.personal)

        self.assertEqual(status.situacao, SituacaoComercial.TRIAL_EXPIRADO)
        self.assertFalse(status.tem_acesso_comercial)

    def test_aluno_sem_acesso_comercial(self):
        """ALUNO nao recebe acesso comercial."""
        status = self.service.get_status_comercial(self.aluno)
        self.assertEqual(status.situacao, SituacaoComercial.SEM_TRIAL)
        self.assertFalse(status.tem_acesso_comercial)
        self.assertEqual(status.tipo_usuario, "ALUNO")

    def test_admin_sem_acesso_comercial(self):
        """ADMIN nao recebe acesso comercial."""
        status = self.service.get_status_comercial(self.admin)
        self.assertEqual(status.situacao, SituacaoComercial.SEM_TRIAL)
        self.assertFalse(status.tem_acesso_comercial)
        self.assertEqual(status.tipo_usuario, "ADMIN")

    def test_usuario_nao_e_pessoa(self):
        """
        Usuario sem tipo_usuario definido (ou com valor inesperado)
        nao recebe acesso comercial.
        """
        usuario = self.user_model.objects.create_user(
            username="outro@example.com",
            email="outro@example.com",
            password="senha123",
            # tipo_usuario nao configurado, mas get_user_model retorna um
            # Usuario com default PERSONAL. Para testar, criar um usuario
            # com um valor invalido.
            tipo_usuario="INVALIDO",
        )

        status = self.service.get_status_comercial(usuario)
        self.assertEqual(status.situacao, SituacaoComercial.SEM_TRIAL)
        self.assertFalse(status.tem_acesso_comercial)
        self.assertEqual(status.tipo_usuario, "INVALIDO")
