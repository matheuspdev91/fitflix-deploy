"""
Testes específicos da view de status comercial (página /assinatura/status/).

Cobre:
- Controle de acesso (anônimo, PERSONAL, ALUNO, ADMIN).
- Apresentação dos sete estados comerciais.
- Idempotência da consulta GET.

As requisições usam o cliente de teste Django e não dependem de
frontend, cookies de sessão ou chamadas externas.
"""
from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.http import HttpResponseRedirect
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from core.models import (
    Aluno,
    Assinatura,
    PagamentoAsaas,
    PerfilDeTeste,
)
from core.services.comercial.status_service import (
    ComercialStatusService,
    SituacaoComercial,
)


class StatusComercialViewTests(TestCase):
    """Testes de acesso e estado da página /assinatura/status/."""

    def setUp(self):
        self.user_model = get_user_model()
        self.service = ComercialStatusService()

        self.user_personal = self.user_model.objects.create_user(
            username="personal_status@example.com",
            email="personal_status@example.com",
            password="senha123",
            tipo_usuario="PERSONAL",
        )
        self.user_aluno = self.user_model.objects.create_user(
            username="aluno_status@example.com",
            email="aluno_status@example.com",
            password="senha123",
            tipo_usuario="ALUNO",
        )
        self.user_admin = self.user_model.objects.create_user(
            username="admin_status@example.com",
            email="admin_status@example.com",
            password="senha123",
            tipo_usuario="ADMIN",
        )

        # Registro vinculado ao usuário ALUNO, necessário para o redirecionamento do painel.
        Aluno.objects.create(
            user=self.user_aluno,
            nome="Aluno de teste",
            data_nascimento=date(2000, 1, 1),
        )

    # ------------------------------------------------------------------
    # Controle de acesso
    # ------------------------------------------------------------------
    def test_anonimo_redireciona_para_login(self):
        response = self.client.get(reverse("core:assinatura_status"))
        self.assertEqual(response.status_code, 302)
        self.assertRedirects(response, reverse("core:login"))

    def test_personal_sem_acesso_permitido(self):
        self.client.login(username="personal_status@example.com", password="senha123")
        response = self.client.get(reverse("core:assinatura_status"))
        self.assertEqual(response.status_code, 200)

    def test_personal_com_acesso_permitido(self):
        self.client.login(username="personal_status@example.com", password="senha123")
        PerfilDeTeste.objects.create(
            usuario=self.user_personal,
            status="ATIVO",
            iniciado_em=timezone.now() - timedelta(days=1),
            expira_em=timezone.now() + timedelta(days=3),
        )
        response = self.client.get(reverse("core:assinatura_status"))
        self.assertEqual(response.status_code, 200)

    def test_aluno_redireciona_para_painel_aluno(self):
        self.client.login(username="aluno_status@example.com", password="senha123")
        response = self.client.get(reverse("core:assinatura_status"))
        self.assertEqual(response.status_code, 302)
        expected = reverse("core:painel_aluno", args=[self.user_aluno.aluno.id])
        self.assertEqual(response.url, expected)

    def test_aluno_sem_registro_retorna_404(self):
        user_model = get_user_model()
        usuario = user_model.objects.create_user(
            username="aluno_sem_aluno_status@example.com",
            email="aluno_sem_aluno_status@example.com",
            password="senha123",
            tipo_usuario="ALUNO",
        )
        self.client.login(username=usuario.username, password="senha123")
        response = self.client.get(reverse("core:assinatura_status"))
        self.assertEqual(response.status_code, 404)

    def test_admin_retorna_403(self):
        self.client.login(username="admin_status@example.com", password="senha123")
        response = self.client.get(reverse("core:assinatura_status"))
        self.assertEqual(response.status_code, 403)

    # ------------------------------------------------------------------
    # Estados comerciais
    # ------------------------------------------------------------------
    def test_set_completo_estados_comerciais(self):
        """Verifica que cada estado chega ao template com mensagem coerente."""
        scenarios = [
            ("SEM_TRIAL", None, False, None, SituacaoComercial.SEM_TRIAL),
            ("TRIAL_ATIVO", "ATIVO", False, None, SituacaoComercial.TRIAL_ATIVO),
            ("TRIAL_EXPIRADO", "ATIVO", True, None, SituacaoComercial.TRIAL_EXPIRADO),
            (
                "ASSINATURA_ATIVA",
                None,
                False,
                "ACTIVE",
                SituacaoComercial.ASSINATURA_ATIVA,
            ),
            (
                "ASSINATURA_VENCIDA",
                None,
                False,
                "OVERDUE",
                SituacaoComercial.ASSINATURA_VENCIDA,
            ),
            (
                "ASSINATURA_CANCELADA",
                None,
                False,
                "CANCELLED",
                SituacaoComercial.ASSINATURA_CANCELADA,
            ),
            (
                "PAGAMENTO_PENDENTE",
                None,
                False,
                "PENDING",
                SituacaoComercial.PAGAMENTO_PENDENTE,
            ),
        ]

        for nome, status_trial, expirado, status_assinatura, situacao_esperada in scenarios:
            with self.subTest(estado=nome):
                self._executar_e_validar(
                    nome,
                    status_trial,
                    expirado,
                    status_assinatura,
                    situacao_esperada,
                )

    def _executar_e_validar(
        self,
        nome,
        status_trial,
        expirado,
        status_assinatura,
        situacao_esperada,
    ):
        self.client.logout()
        usuario = self.user_model.objects.create_user(
            username=f"status_{nome}@example.com",
            email=f"status_{nome}@example.com",
            password="senha123",
            tipo_usuario="PERSONAL",
        )

        agora = timezone.now()
        if status_trial is not None:
            expira_em = agora + timedelta(days=3) if not expirado else agora - timedelta(days=1)
            PerfilDeTeste.objects.create(
                usuario=usuario,
                status=status_trial,
                iniciado_em=agora - timedelta(days=1),
                expira_em=expira_em,
            )

        if status_assinatura is not None:
            Assinatura.objects.create(
                usuario=usuario,
                asaas_subscription_id=f"sub_{nome}",
                plano="MENSAL",
                status=status_assinatura,
            )

        self.client.login(username=usuario.username, password="senha123")
        response = self.client.get(reverse("core:assinatura_status"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.context["status"].situacao,
            situacao_esperada,
        )
        mensagem = response.context["status"].mensagem
        self.assertIsInstance(mensagem, str)
        self.assertTrue(len(mensagem.strip()) > 0)
        self.assertNotIn("<form", response.content.decode("utf-8"))

    # ------------------------------------------------------------------
    # Idempotência
    # ------------------------------------------------------------------
    def test_get_nao_modifica_registros_comerciais(self):
        """Acesso GET à página não altera trial, assinatura e pagamentos."""
        self.client.login(username="personal_status@example.com", password="senha123")
        usuario = self.user_personal

        perfil = PerfilDeTeste.objects.create(
            usuario=usuario,
            status="ATIVO",
            iniciado_em=timezone.now() - timedelta(days=1),
            expira_em=timezone.now() + timedelta(days=3),
        )
        assinatura = Assinatura.objects.create(
            usuario=usuario,
            asaas_subscription_id="sub_idem",
            plano="MENSAL",
            status="PENDING",
        )
        PagamentoAsaas.objects.create(
            assinatura=assinatura,
            asaas_payment_id="pay_idem",
            valor=Decimal("60.00"),
            status="PENDING",
        )

        before = {
            "perfil_status": perfil.status,
            "assinatura_status": assinatura.status,
            "nome_pagamento": assinatura.pagamentos.first().asaas_payment_id,
            "quantidade_pagamentos": PagamentoAsaas.objects.count(),
        }

        response = self.client.get(reverse("core:assinatura_status"))
        self.assertEqual(response.status_code, 200)

        perfil.refresh_from_db()
        assinatura.refresh_from_db()
        after = {
            "perfil_status": perfil.status,
            "assinatura_status": assinatura.status,
            "nome_pagamento": assinatura.pagamentos.first().asaas_payment_id,
            "quantidade_pagamentos": PagamentoAsaas.objects.count(),
        }

        self.assertEqual(before, after)
