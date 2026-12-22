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


class DivisaoObrigatoriaTest(TestCase):
    """Valida que a seleção de divisão é obrigatória e funciona dinamicamente com N divisões."""

    def setUp(self):
        self.client = Client()
        self.personal = User.objects.create_user(
            username="pb_div_obr", email="pb_div_obr@fitflix.local",
            password="x", tipo_usuario="PERSONAL",
        )
        PerfilDeTeste.objects.create(
            usuario=self.personal, status="ATIVO",
            iniciado_em=timezone.now() - timedelta(days=1),
            expira_em=timezone.now() + timedelta(days=6),
        )
        ua = User.objects.create_user(
            username="ua_div_obr", email="ua_div_obr@fitflix.local",
            password="x", tipo_usuario="ALUNO",
        )
        self.aluno = Aluno.objects.create(
            personal=self.personal, user=ua,
            nome="Aluno Div Obrigatória", data_nascimento="1990-01-01",
        )
        self.treino = Treino.objects.create(
            aluno=self.aluno, nome="Treino N Divisões", descricao=""
        )
        self.grupo = GrupoMuscular.objects.create(nome="Peitoral")
        self.ex_disp = VideoExercicio.objects.create(
            nome="Supino N Divisões", grupo_muscular=self.grupo
        )
        self.var_disp = VariacaoExercicio.objects.create(
            exercicio=self.ex_disp, nome="Inclinado N Divisões",
            gif="fitflix/gifs-academia/peitoral/supino-inclinado-com-barra",
        )
        self.var_sem_gif = VariacaoExercicio.objects.create(
            exercicio=self.ex_disp, nome="Sem GIF N Divisões",
            gif="",
        )
        self.client.login(username="pb_div_obr", password="x")

    def _criar_divisoes(self, nomes):
        divisao_objs = []
        for i, nome in enumerate(nomes, start=1):
            d = DivisaoTreino.objects.create(
                treino=self.treino, nome=nome, ordem=i
            )
            divisao_objs.append(d)
        return divisao_objs

    def _post_divisao(self, divisao_id, variacao=None, extra_qs=""):
        variacao = variacao or self.var_disp
        return self.client.post(
            reverse("core:adicionar_exercicio", args=[self.treino.id]) + extra_qs,
            {
                "exercicio": self.ex_disp.id,
                "variacao": variacao.id,
                "divisao": divisao_id,
                "series": 4, "repeticoes": 10, "descanso": 90, "carga": "20kg",
            },
            HTTP_HOST="localhost",
        )

    def _post_sem_divisao(self, variacao=None):
        variacao = variacao or self.var_disp
        return self.client.post(
            reverse("core:adicionar_exercicio", args=[self.treino.id]),
            {
                "exercicio": self.ex_disp.id,
                "variacao": variacao.id,
                "series": 4, "repeticoes": 10, "descanso": 90, "carga": "20kg",
            },
            HTTP_HOST="localhost",
        )

    # Teste 1 e 2: cinco divisões (A, B, C, D, E) e adição independente em cada uma.
    def test_cinco_divisoes_adicao_independente_cada_uma(self):
        divisoes = self._criar_divisoes(["A", "B", "C", "D", "E"])
        antes = ExercicioTreino.objects.count()
        for d in divisoes:
            resp = self._post_divisao(d.id)
            self.assertEqual(resp.status_code, 302, msg=f"Falha na divisão {d.nome}")
            self.assertIn(f"?divisao={d.id}", resp.url)
        self.assertEqual(
            ExercicioTreino.objects.count(), antes + len(divisoes)
        )

    # Teste 3: persistência correta do divisao_id em cada divisão.
    def test_persistencia_divisao_id_cada_divisao(self):
        divisoes = self._criar_divisoes(["A", "B", "C", "D", "E"])
        for d in divisoes:
            self._post_divisao(d.id)
            item = ExercicioTreino.objects.filter(
                treino=self.treino, exercicio=self.ex_disp, variacao=self.var_disp
            ).filter(divisao_id=d.id).order_by("-id").first()
            self.assertIsNotNone(item, msg=f"divisao_id não persistiu para {d.nome}")
            self.assertEqual(item.divisao_id, d.id)
            self.assertEqual(item.variacao_id, self.var_disp.id)

    # Teste 4: redirect preserva a divisão selecionada.
    def test_redirect_preserva_divisao_selecionada(self):
        divisoes = self._criar_divisoes(["A", "B", "C", "D", "E"])
        for d in divisoes:
            resp = self._post_divisao(d.id)
            self.assertIn(f"?divisao={d.id}", resp.url)

    # Teste 5: isolamento entre divisões.
    def test_isolamento_entre_divisoes(self):
        divisoes = self._criar_divisoes(["A", "B", "C", "D", "E"])
        self._post_divisao(divisoes[0].id)  # A
        self._post_divisao(divisoes[1].id)  # B
        exercicios_a = ExercicioTreino.objects.filter(
            treino=self.treino, divisao_id=divisoes[0].id
        ).count()
        exercicios_b = ExercicioTreino.objects.filter(
            treino=self.treino, divisao_id=divisoes[1].id
        ).count()
        self.assertEqual(exercicios_a, 1)
        self.assertEqual(exercicios_b, 1)
        # Exercício da A não aparece na B e vice-versa.
        self.assertEqual(
            ExercicioTreino.objects.filter(
                treino=self.treino, divisao_id=divisoes[0].id,
                variacao_id=self.var_disp.id
            ).count(), 1
        )

    # Teste 6: rejeição de divisão pertencente a outro treino.
    def test_rejeicao_divisao_outro_treino(self):
        divisoes = self._criar_divisoes(["A", "B", "C", "D", "E"])
        outro_treino = Treino.objects.create(
            aluno=self.aluno, nome="Outro Treino", descricao=""
        )
        divisao_outro = DivisaoTreino.objects.create(
            treino=outro_treino, nome="Divisão Intrusa", ordem=1
        )
        antes = ExercicioTreino.objects.count()
        resp = self._post_divisao(divisao_outro.id)
        self.assertEqual(resp.status_code, 200)  # re-renderiza o formulário com erro
        self.assertEqual(ExercicioTreino.objects.count(), antes)

    # Teste 7: renomear divisões para nomes arbitrários e confirmar funcionamento.
    def test_nomes_arbitrarios_funcionam(self):
        nomes_arbitrarios = ["Peito", "Costas", "Perna", "Ombro", "Bíceps"]
        divisoes = self._criar_divisoes(nomes_arbitrarios)
        antes = ExercicioTreino.objects.count()
        for i, d in enumerate(divisoes):
            resp = self._post_divisao(d.id)
            self.assertEqual(resp.status_code, 302, msg=f"Falha em {d.nome}")
            item = ExercicioTreino.objects.filter(
                treino=self.treino, divisao_id=d.id
            ).order_by("-id").first()
            self.assertIsNotNone(item)
            self.assertEqual(item.divisao_id, d.id)
        self.assertEqual(
            ExercicioTreino.objects.count(), antes + len(divisoes)
        )

    # Teste 8: criar sexta divisão depois e confirmar que funciona.
    def test_sexta_divisao_criada_depois_funciona(self):
        divisoes = self._criar_divisoes(["A", "B", "C", "D", "E"])
        # Cria sexta divisão após a configuração inicial.
        divisao_f = DivisaoTreino.objects.create(
            treino=self.treino, nome="F", ordem=6
        )
        antes = ExercicioTreino.objects.count()
        resp = self._post_divisao(divisao_f.id)
        self.assertEqual(resp.status_code, 302)
        self.assertIn(f"?divisao={divisao_f.id}", resp.url)
        item = ExercicioTreino.objects.filter(
            treino=self.treino, divisao_id=divisao_f.id
        ).order_by("-id").first()
        self.assertIsNotNone(item)
        self.assertEqual(item.divisao_id, divisao_f.id)
        self.assertEqual(ExercicioTreino.objects.count(), antes + 1)

    # Teste 9: submeter sem divisão e confirmar rejeição, sem criação de registro.
    def test_submeter_sem_divisao_e_rejeitado(self):
        self._criar_divisoes(["A", "B", "C", "D", "E"])
        antes = ExercicioTreino.objects.count()
        resp = self._post_sem_divisao()
        self.assertEqual(resp.status_code, 200)  # re-renderiza com erro
        self.assertEqual(ExercicioTreino.objects.count(), antes)

    # Teste 10: variação válida sem GIF continua podendo ser adicionada.
    def test_variacao_sem_gif_pode_ser_adicionada(self):
        divisoes = self._criar_divisoes(["A", "B", "C", "D", "E"])
        antes = ExercicioTreino.objects.count()
        resp = self._post_divisao(divisoes[0].id, variacao=self.var_sem_gif)
        self.assertEqual(resp.status_code, 302)
        self.assertIn(f"?divisao={divisoes[0].id}", resp.url)
        item = ExercicioTreino.objects.filter(
            treino=self.treino, variacao_id=self.var_sem_gif.id
        ).order_by("-id").first()
        self.assertIsNotNone(item)
        self.assertEqual(item.divisao_id, divisoes[0].id)
        self.assertEqual(ExercicioTreino.objects.count(), antes + 1)
