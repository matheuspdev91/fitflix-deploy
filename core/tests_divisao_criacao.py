from django.contrib.auth import get_user_model
from django.test import TestCase, Client
from django.urls import reverse
from django.utils import timezone
from datetime import timedelta

from core.models import (
    Aluno, Treino, DivisaoTreino, PerfilDeTeste,
)
User = get_user_model()


class DivisaoCriacaoTest(TestCase):
    """Valida a criação de novas divisões de treino via view criar_divisao."""

    def setUp(self):
        self.client = Client()
        self.personal = User.objects.create_user(
            username="pb_div_criar", email="pb_div_criar@fitflix.local",
            password="x", tipo_usuario="PERSONAL",
        )
        PerfilDeTeste.objects.create(
            usuario=self.personal, status="ATIVO",
            iniciado_em=timezone.now() - timedelta(days=1),
            expira_em=timezone.now() + timedelta(days=6),
        )
        ua = User.objects.create_user(
            username="ua_div_criar", email="ua_div_criar@fitflix.local",
            password="x", tipo_usuario="ALUNO",
        )
        self.aluno = Aluno.objects.create(
            personal=self.personal, user=ua,
            nome="Aluno Div Criar", data_nascimento="1990-01-01",
        )
        self.treino = Treino.objects.create(
            aluno=self.aluno, nome="Treino Div Criar", descricao=""
        )
        # Divisões pré-existentes (A e Treino B) — NÃO devem ser alteradas.
        self.div_a = DivisaoTreino.objects.create(
            treino=self.treino, nome="A", ordem=1
        )
        self.div_b = DivisaoTreino.objects.create(
            treino=self.treino, nome="Treino B", ordem=2
        )
        self.client.login(username="pb_div_criar", password="x")

    def _url(self):
        return reverse("core:nova_divisao", args=[self.treino.id])

    def _contagem_divisoes(self):
        return DivisaoTreino.objects.filter(treino=self.treino).count()

    def test_get_retorna_200_e_exibe_formulario(self):
        """GET deve render o formulário de criação (não redirecionar)."""
        resp = self.client.get(self._url())
        self.assertEqual(resp.status_code, 200)
        self.assertTemplateUsed(resp, "core/editar_divisao.html")
        self.assertContains(resp, "Criar divisão")
        self.assertContains(resp, 'name="nome"')
        self.assertContains(resp, 'name="ordem"')
        self.assertContains(resp, 'name="descricao"')
        # Formulário vazio (sem divisão para editar).
        self.assertIsNone(resp.context.get("divisao"))

    def test_post_valido_cria_divisao(self):
        """POST válido persiste uma nova divisão vinculada ao treino."""
        antes = self._contagem_divisoes()
        resp = self.client.post(
            self._url(),
            {"nome": "C", "ordem": 3, "descricao": "Pernas e glúteos"},
            HTTP_HOST="localhost",
        )
        self.assertEqual(resp.status_code, 302)
        self.assertRedirects(
            resp, reverse("core:editar_treino", args=[self.treino.id])
        )
        self.assertEqual(self._contagem_divisoes(), antes + 1)
        nova = DivisaoTreino.objects.get(treino=self.treino, nome="C")
        self.assertEqual(nova.ordem, 3)
        self.assertEqual(nova.descricao, "Pernas e glúteos")
        # Divisões originais intactas.
        self.assertTrue(
            DivisaoTreino.objects.filter(
                treino=self.treino, nome="A"
            ).exists()
        )
        self.assertTrue(
            DivisaoTreino.objects.filter(
                treino=self.treino, nome="Treino B"
            ).exists()
        )

    def test_nova_divisao_aparece_na_lista_apos_redirect(self):
        """Após criar, editar_treino lista a nova divisão."""
        self.client.post(
            self._url(),
            {"nome": "D", "ordem": 4},
            HTTP_HOST="localhost",
        )
        resp = self.client.get(reverse("core:editar_treino", args=[self.treino.id]))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "D")

    def test_suporta_nome_qualquer_sem_dependencia_de_letra(self):
        """Cadastro funciona para nomes arbitrários (sem depender de A/B/C/D)."""
        self.client.post(
            self._url(),
            {"nome": "Funcional", "ordem": 5},
            HTTP_HOST="localhost",
        )
        self.assertTrue(
            DivisaoTreino.objects.filter(
                treino=self.treino, nome="Funcional"
            ).exists()
        )

    def _erros_form(self, resp, campo):
        """Retorna os erros de um campo do formulário no contexto da resposta."""
        form = resp.context["form"]
        return form.errors.get(campo, [])

    def test_nome_duplicado_e_rejeitado(self):
        """Nome igual a uma divisão existente do mesmo treino é rejeitado."""
        antes = self._contagem_divisoes()
        resp = self.client.post(
            self._url(),
            {"nome": "A", "ordem": 1},
            HTTP_HOST="localhost",
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(
            "Já existe uma divisão chamada 'A' neste treino.",
            self._erros_form(resp, "nome"),
        )
        self.assertEqual(self._contagem_divisoes(), antes)

    def test_nome_vazio_e_rejeitado(self):
        """Nome em branco é rejeitado (qualquer mensagem de campo obrigatório)."""
        antes = self._contagem_divisoes()
        resp = self.client.post(
            self._url(),
            {"nome": "", "ordem": 1},
            HTTP_HOST="localhost",
        )
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(self._erros_form(resp, "nome"))
        self.assertEqual(self._contagem_divisoes(), antes)

    def test_ordem_invalida_e_rejeitada(self):
        """Ordem menor que 1 é rejeitada."""
        antes = self._contagem_divisoes()
        resp = self.client.post(
            self._url(),
            {"nome": "X", "ordem": 0},
            HTTP_HOST="localhost",
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(
            "A ordem deve ser um número inteiro positivo maior ou igual a 1.",
            self._erros_form(resp, "ordem"),
        )
        self.assertEqual(self._contagem_divisoes(), antes)

    def test_nao_autenticado_nao_consegue_criar(self):
        """Usuário não autenticado é redirecionado para o login."""
        self.client.logout()
        resp = self.client.get(self._url())
        self.assertRedirects(resp, reverse("core:login") + "?next=" + self._url())
        resp_post = self.client.post(
            self._url(), {"nome": "Z", "ordem": 1}, HTTP_HOST="localhost"
        )
        self.assertRedirects(resp_post, reverse("core:login") + "?next=" + self._url())

    def test_usuario_nao_autorizado_nao_consegue_criar(self):
        """Usuário autenticado que não é PERSONAL com acesso comercial é rejeitado."""
        usuario_comum = User.objects.create_user(
            username="comum_div_criar", email="comum_div_criar@fitflix.local",
            password="x", tipo_usuario="ALUNO",
        )
        self.client.login(username="comum_div_criar", password="x")
        resp = self.client.get(self._url())
        self.assertEqual(resp.status_code, 403)
        resp_post = self.client.post(
            self._url(), {"nome": "Z", "ordem": 1}, HTTP_HOST="localhost"
        )
        self.assertEqual(resp_post.status_code, 403)

    def test_divisao_criada_pertence_ao_treino_correto(self):
        """A nova divisão está vinculada ao treino informado na URL."""
        outro_treino = Treino.objects.create(
            aluno=self.aluno, nome="Outro treino", descricao=""
        )
        self.client.post(
            reverse("core:nova_divisao", args=[self.treino.id]),
            {"nome": "Especifica", "ordem": 1},
            HTTP_HOST="localhost",
        )
        especifica = DivisaoTreino.objects.get(nome="Especifica")
        self.assertEqual(especifica.treino_id, self.treino.id)
        self.assertNotEqual(especifica.treino_id, outro_treino.id)
