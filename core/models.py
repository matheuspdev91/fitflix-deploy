from django.contrib.auth import models
from datetime import date
from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.core.exceptions import ValidationError
from django.db import models
import uuid
from django.utils import timezone

from .storages import documento_storage


# ========================
# USUÁRIO
# ========================
class Usuario(AbstractUser):

    TIPO_CHOICES = (
        ("ADMIN", "Administrador"),
        ("PERSONAL", "Personal"),
        ("ALUNO", "Aluno"),
    )

    email = models.EmailField(unique=True)
    cref = models.CharField(max_length=20, blank=True)
    telefone = models.CharField(max_length=20, blank=True)

    asaas_customer_id = models.CharField(
        max_length=100,
        blank=True,
        null=True,
        unique=True,
    )

    tipo_usuario = models.CharField(
        max_length=20,
        choices=TIPO_CHOICES,
        default="PERSONAL",
)




# ========================
# AVALIAÇÃO BASE
# ========================
class AvaliacaoFisica(models.Model):
    SEXO_CHOICES = (
        ("M", "Masculino"),
        ("F", "Feminino"),
    )

    data = models.DateTimeField(auto_now_add=True)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    aluno = models.ForeignKey(
        "Aluno",
        on_delete=models.SET_NULL,
        related_name="avaliacoes_fisicas",
        null=True,
        blank=True,
    )

    nome = models.CharField(max_length=100)
    sexo = models.CharField(max_length=1, choices=SEXO_CHOICES)
    data_nascimento = models.DateField()

    altura = models.DecimalField(max_digits=4, decimal_places=2)
    peso = models.DecimalField(max_digits=5, decimal_places=2)

    objetivo = models.TextField(blank=True)
    percentual_gordura = models.DecimalField(
        max_digits=5, decimal_places=2, null=True, blank=True
    )

    criado_em = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.nome} - {self.criado_em.strftime('%d/%m/%Y')}"

    @property
    def idade(self):
        hoje = date.today()
        return (
            hoje.year
            - self.data_nascimento.year
            - (
                (hoje.month, hoje.day)
                < (self.data_nascimento.month, self.data_nascimento.day)
            )
        )

    @property
    def imc(self):
        try:
            return round(float(self.peso) / (float(self.altura) ** 2), 2)
        except:
            return None


# ========================
# CIRCUNFERÊNCIAS
# ========================
class Circunferencia(models.Model):
    avaliacao = models.OneToOneField(
        AvaliacaoFisica, on_delete=models.CASCADE, related_name="circunferencias"
    )

    ombros = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    torax = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    cintura = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    abdome = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    quadril = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)

    braco_direito = models.DecimalField(
        max_digits=5, decimal_places=2, null=True, blank=True
    )
    braco_esquerdo = models.DecimalField(
        max_digits=5, decimal_places=2, null=True, blank=True
    )

    coxa_direita = models.DecimalField(
        max_digits=5, decimal_places=2, null=True, blank=True
    )
    coxa_esquerda = models.DecimalField(
        max_digits=5, decimal_places=2, null=True, blank=True
    )

    panturrilha_direita = models.DecimalField(
        max_digits=5, decimal_places=2, null=True, blank=True
    )
    panturrilha_esquerda = models.DecimalField(
        max_digits=5, decimal_places=2, null=True, blank=True
    )


# ========================
# ADIPOMETRIA
# ========================
class Adipometria(models.Model):
    avaliacao = models.OneToOneField(
        AvaliacaoFisica, on_delete=models.CASCADE, related_name="adipometria"
    )

    tricipital = models.DecimalField(
        max_digits=5, decimal_places=2, null=True, blank=True
    )
    subescapular = models.DecimalField(
        max_digits=5, decimal_places=2, null=True, blank=True
    )
    supra_iliaca = models.DecimalField(
        max_digits=5, decimal_places=2, null=True, blank=True
    )
    abdominal = models.DecimalField(
        max_digits=5, decimal_places=2, null=True, blank=True
    )
    coxa = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    peito = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    axilar_media = models.DecimalField(
        max_digits=5, decimal_places=2, null=True, blank=True
    )

    def __str__(self):
        return f"Adipometria - Avaliação {self.avaliacao.id}"


# ========================
# CRIANÇA
# ========================
class AvaliacaoCrianca(models.Model):
    avaliacao = models.OneToOneField(
        AvaliacaoFisica, on_delete=models.CASCADE, related_name="crianca"
    )

    coordenacao = models.CharField(max_length=20)
    equilibrio_segundos = models.FloatField()
    flexoes = models.IntegerField()
    agilidade_tempo = models.FloatField()
    salto_horizontal = models.FloatField(null=True, blank=True)

    criado_em = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Criança - {self.avaliacao.nome}"


# ========================
# IDOSO
# ========================
class AvaliacaoIdoso(models.Model):
    avaliacao = models.OneToOneField(
        AvaliacaoFisica, on_delete=models.CASCADE, related_name="idoso"
    )

    sentar_levantar = models.IntegerField()
    tug_tempo = models.FloatField()
    equilibrio_segundos = models.FloatField()
    caminhada_6min = models.IntegerField()

    criado_em = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Idoso - {self.avaliacao.nome}"


# ========================
# ALUNO
# ========================
class Aluno(models.Model):
    personal = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="alunos",
        null=True,
        blank=True,
    )

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
    )

    nome = models.CharField(max_length=100)
    telefone = models.CharField(max_length=20, blank=True)
    data_nascimento = models.DateField()
    objetivo = models.CharField(max_length=255, blank=True)
    observacoes = models.TextField(blank=True)

    def __str__(self):
        return self.nome

    @property
    def idade(self):
        hoje = date.today()
        return (
            hoje.year
            - self.data_nascimento.year
            - (
                (hoje.month, hoje.day)
                < (self.data_nascimento.month, self.data_nascimento.day)
            )
        )


# ========================
# FITFLIX (VERSÃO ORIGINAL)
# ========================


class GrupoMuscular(models.Model):
    nome = models.CharField(max_length=50)

    def __str__(self):
        return self.nome


class VideoExercicio(models.Model):
    nome = models.CharField(max_length=100)
    grupo_muscular = models.ForeignKey(
    GrupoMuscular, on_delete=models.CASCADE, related_name="exercicios"
    )
    gif = models.FileField(upload_to='gifs/', max_length=300)
    descricao = models.TextField(blank=True)
    criado_em = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.nome


class VariacaoExercicio(models.Model):
    exercicio = models.ForeignKey(
    VideoExercicio,
    on_delete=models.CASCADE, related_name="variacoes"
    )
    nome = models.CharField(max_length=300)
    gif = models.FileField(
        upload_to='gifs/',
        max_length=300,
        null=True,
        blank=True)

    grupo_muscular = models.ForeignKey(
    GrupoMuscular, on_delete=models.SET_NULL, null=True, blank=True
    )

    def __str__(self):
        return f"{self.exercicio.nome} - {self.nome}"


# ========================
# TREINO
# ========================

class Treino(models.Model):
    aluno = models.ForeignKey(Aluno, on_delete=models.CASCADE)
    nome = models.CharField(max_length=100)
    descricao = models.TextField()
    token = models.UUIDField(default=uuid.uuid4, editable=False, unique=True)
    criado_em = models.DateTimeField(auto_now_add=True)

    def get_link(self):
        return f"/treino/{self.token}"

    def __str__(self):
        return f"{self.nome} - {self.aluno.nome}"


class DivisaoTreino(models.Model):
    treino = models.ForeignKey(
        Treino,
        on_delete=models.CASCADE,
        related_name="divisoes",
    )

    nome = models.CharField(max_length=50)
    descricao = models.CharField(max_length=200, blank=True)

    ordem = models.PositiveIntegerField(default=1)

    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["ordem", "id"]
        verbose_name = "Divisão de treino"
        verbose_name_plural = "Divisões de treino"
        unique_together = ("treino", "nome")

    def __str__(self):
        return f"{self.treino.nome} - {self.nome}"

class ExercicioTreino(models.Model):
    treino = models.ForeignKey(
        Treino, on_delete=models.CASCADE, related_name="exercicios"
    )

    divisao = models.ForeignKey(
        DivisaoTreino,
        on_delete=models.SET_NULL,
        related_name="exercicios",
        null=True,
        blank=True,
    )

    exercicio = models.ForeignKey(VideoExercicio, on_delete=models.CASCADE)
    variacao = models.ForeignKey(VariacaoExercicio, on_delete=models.CASCADE)

    series = models.IntegerField()
    repeticoes = models.IntegerField()
    descanso = models.IntegerField(help_text="em segundos")
    carga = models.CharField(max_length=50, blank=True)
    ordem = models.IntegerField()

    def clean(self):
        super().clean()
        if (
            self.exercicio_id
            and self.variacao_id
            and not VariacaoExercicio.objects.filter(
                pk=self.variacao_id,
                exercicio_id=self.exercicio_id,
            ).exists()
        ):
            raise ValidationError(
                {"variacao": "A variação deve pertencer ao exercício selecionado."}
            )

        if self.divisao_id and self.treino_id:
            if self.divisao.treino_id != self.treino_id:
                raise ValidationError(
                    {"divisao": "A divisão deve pertencer ao mesmo treino do exercício."}
                )

    def save(self, *args, **kwargs):
        self.clean()
        return super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.treino.nome} - {self.exercicio.nome}"

# ============
# Exercício
# ===========


class Exercicio(models.Model):
    nome = models.CharField(max_length=100)

    def __str__(self):
        return self.nome


# =======================
# USUÁRIO
# =======================


# =======================
# ASSINATURA E PAGAMENTOS
# =======================

class Assinatura(models.Model):
    STATUS_CHOICES = (
        ("ACTIVE", "Ativa"),
        ("OVERDUE", "Inadimplente"),
        ("CANCELLED", "Cancelada"),
        ("PENDING", "Pendente"),
    )

    PLANO_CHOICES = (
        ("MENSAL", "Plano Mensal"),
        ("ANUAL", "Plano Anual"),
    )

    usuario = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="assinatura",
    )

    asaas_subscription_id = models.CharField(
        max_length=100,
        blank=True,
        null=True,
        unique=True,
    )

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default="PENDING",
    )

    plano = models.CharField(
        max_length=20,
        choices = PLANO_CHOICES,
        default = "MENSAL"
    )

    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    def esta_ativa(self):
        return self.status == "ACTIVE"

    def __str__(self):
        return f"{self.usuario.email} - {self.status}"


class WebhookEvent(models.Model):
    STATUS_CHOICES = (
        ("PROCESSED", "Processado"),
        ("IGNORED", "Ignorado"),
        ("FAILED", "Falhou"),
    )

    event_id = models.CharField(
        max_length=200,
        unique=True,
        db_index=True,
    )

    event_type = models.CharField(max_length=100)

    payment_id = models.CharField(
        max_length=100,
        blank=True,
    )

    payload = models.JSONField()

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
    )

    criado_em = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.event_type} - {self.status}"


# ==================
# PAGAMENTO ASAAS
# ==================

class PagamentoAsaas(models.Model):
    STATUS_CHOICES = (
        ("PENDING", "Pendente"),
        ("CONFIRMED", "Confirmado"),
        ("RECEIVED", "Recebido"),
        ("OVERDUE", "Inadimplente"),
        ("REFUNDED", "Estornado"),
        ("DELETED", "Removido"),
    )

    assinatura = models.ForeignKey(
        Assinatura,
        on_delete=models.CASCADE,
        related_name="pagamentos",
    )

    asaas_payment_id = models.CharField(
        max_length=100,
        unique=True,
    )

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default="PENDING",
    )

    valor = models.DecimalField(
        max_digits=10,
        decimal_places=2,
    )

    data_vencimento = models.DateField(
        null=True,
        blank=True,
    )

    recebido_em = models.DateTimeField(
        null=True,
        blank=True,
    )

    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.asaas_payment_id} - {self.status}"


# =======================
# TESTE GRATUITO
# =======================



class Checkout(models.Model):
    """Checkout hospedado no Asaas para pagamentos."""
    asaas_checkout_id = models.CharField(
        max_length=100, blank=True, null=True, unique=True
    )
    link = models.URLField(blank=True, max_length=500)
    external_reference = models.CharField(max_length=200, unique=True)
    plano = models.CharField(
        max_length=20,
        choices=[('MENSAL', 'Plano Mensal'), ('ANUAL', 'Plano Anual')],
    )
    ciclo = models.CharField(max_length=20)
    valor = models.DecimalField(decimal_places=2, max_digits=10)
    billing_type = models.CharField(max_length=30)
    status = models.CharField(
        max_length=20,
        choices=[
            ('CREATING', 'Criando'),
            ('UNKNOWN', 'Resultado desconhecido'),
            ('ACTIVE', 'Ativo'),
            ('PAID', 'Pago'),
            ('CONVERTED', 'Convertido'),
            ('CANCELED', 'Cancelado'),
            ('EXPIRED', 'Expirado'),
            ('FAILED', 'Falhou'),
        ],
        default='CREATING',
    )
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)
    link_expira_em = models.DateTimeField()
    reserva_expira_em = models.DateTimeField()
    desconhecido_expira_em = models.DateTimeField(blank=True, null=True)
    tentativa_envio_iniciada_em = models.DateTimeField(blank=True, null=True)
    falha_motivo = models.TextField(blank=True, null=True)
    assinatura = models.ForeignKey(
        'Assinatura', on_delete=models.SET_NULL, blank=True, null=True,
        related_name='checkouts_origem',
    )
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name='checkouts',
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                name='unique_checkout_in_progress_per_usuario',
                condition=models.Q(status__in=['CREATING', 'UNKNOWN', 'ACTIVE', 'PAID']),
                fields=['usuario'],
            ),
        ]

    def __str__(self):
        return f'Checkout {self.external_reference} - {self.status}'

class PerfilDeTeste(models.Model):
    STATUS_CHOICES = (
        ("ATIVO", "Ativo"),
        ("CONVERTIDO", "Convertido"),
        ("ENCERRADO", "Encerrado"),
        ("CANCELADO", "Cancelado"),
    )

    # Chave primária composta: cada Usuario possui, no máximo, um PerfilDeTeste
    # durante toda a existência da conta. O historico e preservado.
    usuario = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        primary_key=True,
        related_name="perfil_de_teste",
    )

    # Unico estado de verdade do teste. Nenhum campo duplicado (nenhum 'ativo').
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default="ATIVO",
    )

    # Prazo inicial do teste.
    iniciado_em = models.DateTimeField()

    # Prazo programado: iniciado_em + 7 dias. Usado para consultas e UI.
    expira_em = models.DateTimeField()

    # Encerramento efetivo (cancelamento, expiracao ou conversao). Nulo ate
    # o teste ser encerrado.
    finalizado_em = models.DateTimeField(null=True, blank=True)

    # Conversao para assinatura paga, se ocorrer dentro do prazo.
    convertido_em = models.DateTimeField(null=True, blank=True)

    # Auditoria.
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Perfil de Teste"
        verbose_name_plural = "Perfis de Teste"

    def __str__(self):
        return f"{self.usuario} - {self.get_status_display()}"

    @property
    def expirado(self):
        return timezone.now() >= self.expira_em

# ========================
# DOCUMENTO DE TREINO (PDF)
# ========================


def caminho_documento_treino(instance, filename):
    """Nome único e não adivinhável para cada PDF emitido.

    O caminho usa o treino de origem e o número da versão apenas para
    organização; o nome final inclui UUID4 para nunca sobrescrever um
    documento já emitido.
    """
    return (
        f"treino_{instance.versao.treino_id}/"
        f"v{instance.versao.numero}/"
        f"{uuid.uuid4().hex}.pdf"
    )


class TreinoVersao(models.Model):
    """Snapshot imutável do treino no momento da emissão do PDF.

    ``conteudo`` guarda todos os dados necessários para reproduzir o
    documento (identificação, divisões, exercícios e imagens já
    processadas). ``hash`` é o SHA-256 do JSON canônico desse conteúdo.

    Uma versão emitida nunca pode ser alterada: qualquer tentativa de
    ``save()`` em uma instância já persistida é rejeitada.
    """

    treino = models.ForeignKey(
        Treino,
        on_delete=models.CASCADE,
        related_name="versoes",
    )
    numero = models.PositiveIntegerField()
    conteudo = models.JSONField()
    hash = models.CharField(max_length=64)
    # Assinatura do conteúdo "lógico" (sem data de emissão nem bytes de
    # imagem). Usada para decidir se o treino mudou desde a última versão.
    assinatura_conteudo = models.CharField(max_length=64)
    criado_em = models.DateTimeField(auto_now_add=True)
    criado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="versoes_treino_emitidas",
    )

    class Meta:
        ordering = ["treino", "numero"]
        unique_together = ("treino", "numero")
        verbose_name = "Versão de treino"
        verbose_name_plural = "Versões de treino"

    def save(self, *args, **kwargs):
        if self.pk is not None:
            raise ValidationError(
                "Snapshots de treino são imutáveis e não podem ser alterados."
            )
        return super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.treino.nome} - v{self.numero}"


class DocumentoTreino(models.Model):
    """PDF materializado de uma versão de treino.

    O arquivo é gravado em storage privado (fora de MEDIA_ROOT) e só é
    servido por uma view autenticada. O hash/tamanho permitem verificar a
    integridade do arquivo emitido.
    """

    STATUS_GERANDO = "GERANDO"
    STATUS_PRONTO = "PRONTO"
    STATUS_FALHOU = "FALHOU"
    STATUS_CHOICES = (
        (STATUS_GERANDO, "Gerando"),
        (STATUS_PRONTO, "Pronto"),
        (STATUS_FALHOU, "Falhou"),
    )

    versao = models.OneToOneField(
        TreinoVersao,
        on_delete=models.CASCADE,
        related_name="documento",
    )
    arquivo = models.FileField(
        upload_to=caminho_documento_treino,
        storage=documento_storage,
        max_length=300,
    )
    hash_arquivo = models.CharField(max_length=64)
    tamanho = models.PositiveBigIntegerField(default=0)
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default=STATUS_PRONTO,
    )
    criado_em = models.DateTimeField(auto_now_add=True)
    criado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="documentos_treino_emitidos",
    )

    class Meta:
        ordering = ["-versao__numero"]
        verbose_name = "Documento de treino"
        verbose_name_plural = "Documentos de treino"

    def __str__(self):
        return f"{self.versao.treino.nome} - v{self.versao.numero}"
