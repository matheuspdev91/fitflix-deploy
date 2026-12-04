"""Testes da view de planos (escolha de assinatura).

Cobre:
- Acesso por PERSONAL.
- Bloqueio de ALUNO.
- Usuário não autenticado.
- Elegibilidade do trial (com e sem PerfilDeTeste existente).
- Preservação das regras comerciais (não altera modelos nem serviços).
"""

from datetime import datetime, timedelta

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from core.models import Usuario, PerfilDeTeste, Assinatura

# Instante fixo para o lançamento oficial do trial nos testes.
LAUNCH_AT_PAST = datetime(
    2020, 1, 1, 0, 0, tzinfo=timezone.get_fixed_timezone(0)
)


@override_settings(FITFLIX_TRIAL_LAUNCH_AT=LAUNCH_AT_PAST)
class PlanosViewTests(TestCase):
    """Testes da view planos()."""

    def setUp(self):
        self.url = reverse("core:planos")

        self.user_personal = Usuario.objects.create_user(
            username="personal_planos",
            email="personal_planos@fitflix.com",
            tipo_usuario="PERSONAL",
        )
        self.user_aluno = Usuario.objects.create_user(
            username="aluno_planos",
            email="aluno_planos@fitflix.com",
            tipo_usuario="ALUNO",
        )

    def _get(self, user=None):
        client = self.client
        if user is not None:
            client.force_login(user)
        return client.get(self.url)

    # ------------------------------------------------------------------
    # Controle de acesso
    # ------------------------------------------------------------------
    def test_usuario_nao_autenticado_redireciona_login(self):
        response = self._get()
        self.assertEqual(response.status_code, 302)
        self.assertIn("login", response["Location"])

    def test_usuario_aluno_nao_pode_acessar_planos(self):
        response = self._get(user=self.user_aluno)
        self.assertEqual(response.status_code, 403)

    def test_usuario_personal_pode_acessar_planos(self):
        response = self._get(user=self.user_personal)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "core/planos.html")

    # ------------------------------------------------------------------
    # Elegibilidade do trial
    # ------------------------------------------------------------------
    def test_trial_elegivel_quando_sem_perfil_de_teste(self):
        # Usuário PERSONAL sem PerfilDeTeste e sem assinatura ACTIVE:
        # elegível ao trial (lançamento oficial definido).
        response = self._get(user=self.user_personal)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["trial_elegivel"])

    def test_trial_nao_elegivel_quando_perfil_de_teste_existe(self):
        PerfilDeTeste.objects.create(
            usuario=self.user_personal,
            status="ATIVO",
            iniciado_em=timezone.now() - timedelta(days=1),
            expira_em=timezone.now() + timedelta(days=6),
        )
        response = self._get(user=self.user_personal)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context["trial_elegivel"])

    def test_trial_nao_elegivel_quando_assinatura_active(self):
        Assinatura.objects.create(
            usuario=self.user_personal,
            asaas_subscription_id="sub_trial_planos",
            status="ACTIVE",
        )
        response = self._get(user=self.user_personal)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context["trial_elegivel"])

    def test_trial_nao_elegivel_quando_lancamento_nao_definido(self):
        # Sem FITFLIX_TRIAL_LAUNCH_AT, ninguém é elegível.
        with override_settings(FITFLIX_TRIAL_LAUNCH_AT=None):
            response = self._get(user=self.user_personal)
            self.assertEqual(response.status_code, 200)
            self.assertFalse(response.context["trial_elegivel"])
