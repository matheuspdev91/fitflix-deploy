from django.contrib.auth import get_user_model
from django.test import TestCase, Client
from django.urls import reverse
from django.utils import timezone
from datetime import timedelta

from core.models import (
    Aluno, Treino, DivisaoTreino, GrupoMuscular,
    VideoExercicio, VariacaoExercicio, ExercicioTreino, PerfilDeTeste,
)
User = get_user_model()


class DivisaoBTest(TestCase):
    """Valida que a divisão B aceita exercícios e persiste divisao_id."""

    def setUp(self):
        self.client = Client()
        self.personal = User.objects.create_user(
            username="pb_div_b", email="pb_div_b@fitflix.local",
            password="x", tipo_usuario="PERSONAL",
        )
        PerfilDeTeste.objects.create(
            usuario=self.personal, status="ATIVO",
            iniciado_em=timezone.now() - timedelta(days=1),
            expira_em=timezone.now() + timedelta(days=6),
        )
        ua = User.objects.create_user(
            username="ua_div_b", email="ua_div_b@fitflix.local",
            password="x", tipo_usuario="ALUNO",
        )
        self.aluno = Aluno.objects.create(
            personal=self.personal, user=ua,
            nome="Aluno Div B", data_nascimento="1990-01-01",
        )
        self.treino = Treino.objects.create(
            aluno=self.aluno, nome="Treino Div B", descricao=""
        )
        self.div_a = DivisaoTreino.objects.create(
            treino=self.treino, nome="A", ordem=1
        )
        self.div_b = DivisaoTreino.objects.create(
            treino=self.treino, nome="B", ordem=2
        )
        self.grupo = GrupoMuscular.objects.create(nome="Peitoral")
        self.ex_disp = VideoExercicio.objects.create(
            nome="Supino Div B", grupo_muscular=self.grupo
        )
        self.var_disp = VariacaoExercicio.objects.create(
            exercicio=self.ex_disp, nome="Inclinado Div B",
            gif="fitflix/gifs-academia/peitoral/supino-inclinado-com-barra",
        )
        self.client.login(username="pb_div_b", password="x")
        self.client_aluno = Client()
        self.client_aluno.login(username="ua_div_b", password="x")

    def _post_divisao(self, divisao_id):
        return self.client.post(
            reverse("core:adicionar_exercicio", args=[self.treino.id])
            + f"?divisao={divisao_id}",
            {
                "exercicio": self.ex_disp.id,
                "variacao": self.var_disp.id,
                "divisao": divisao_id,
                "series": 4, "repeticoes": 10, "descanso": 90, "carga": "20kg",
            },
            HTTP_HOST="localhost",
        )

    def test_adicionar_exercicio_divisao_b_persiste(self):
        antes = ExercicioTreino.objects.count()
        resp = self._post_divisao(self.div_b.id)
        self.assertEqual(resp.status_code, 302)
        # Redirect deve manter a divisão selecionada (?divisao=<id da B>)
        self.assertIn(f"?divisao={self.div_b.id}", resp.url)
        item = ExercicioTreino.objects.filter(
            treino=self.treino, exercicio=self.ex_disp
        ).order_by("-id").first()
        self.assertIsNotNone(item)
        self.assertEqual(item.divisao_id, self.div_b.id)
        self.assertEqual(item.variacao_id, self.var_disp.id)
        self.assertEqual(ExercicioTreino.objects.count(), antes + 1)

    def test_adicionar_exercicio_divisao_a_persiste(self):
        antes = ExercicioTreino.objects.count()
        resp = self._post_divisao(self.div_a.id)
        self.assertEqual(resp.status_code, 302)
        self.assertIn(f"?divisao={self.div_a.id}", resp.url)
        item = ExercicioTreino.objects.filter(
            treino=self.treino, exercicio=self.ex_disp
        ).order_by("-id").first()
        self.assertIsNotNone(item)
        self.assertEqual(item.divisao_id, self.div_a.id)
        self.assertEqual(ExercicioTreino.objects.count(), antes + 1)

    def test_visualizacao_publica_nao_privilegia_divisao_a(self):
        # Sem parâmetro ?divisao=, a visualização pública deve selecionar a
        # primeira divisão pela ordenação (ordem, id), não artificialmente a "A".
        self.client.post(
            reverse("core:adicionar_exercicio", args=[self.treino.id])
            + f"?divisao={self.div_b.id}",
            {
                "exercicio": self.ex_disp.id,
                "variacao": self.var_disp.id,
                "divisao": self.div_b.id,
                "series": 4, "repeticoes": 10, "descanso": 90,
            },
            HTTP_HOST="localhost",
        )
        resp = self.client_aluno.get(
            reverse("core:ver_treino", args=[self.treino.token]),
            HTTP_HOST="localhost",
        )
        self.assertEqual(resp.status_code, 200)
        html = resp.content.decode("utf-8")
        # A divisão selecionada no contexto deve ser a primeira por ordem (A)
        # apenas porque é a primeira cadastrada, não por hardcoded "A".
        self.assertIn("divisao_selecionada", resp.context)
        self.assertEqual(
            resp.context["divisao_selecionada"].id, self.div_a.id
        )
        # E o exercício adicionado à B deve aparecer quando selecionamos a B.
        resp_b = self.client_aluno.get(
            reverse("core:ver_treino", args=[self.treino.token])
            + f"?divisao={self.div_b.id}",
            HTTP_HOST="localhost",
        )
        html_b = resp_b.content.decode("utf-8")
        self.assertIn(self.ex_disp.nome, html_b)
