"""
Serviço central de classificação e autorização comercial do Fitflix.

Responsabilidade:
- Determinar a situação comercial atual de um usuário PROFISSIONAL.
- Expor um contrato determinístico (StatusComercial) para consumo por
  decorators, templates e views.

Preserva a regra única de acesso existente (_profissional_tem_acesso_comercial)
sem duplicar consultas ou regras. O serviço só classifica; a decisão de
autorização continua sendo feita pelos decorators.

Não modifica:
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

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from django.contrib.auth import get_user_model

# Local import para evitar dependência circular com o módulo de decorators.
from core.models import Assinatura, PerfilDeTeste, Usuario

User = get_user_model()


class SituacaoComercial(Enum):
    """
    Estados comerciais possíveis para um profissional (PERSONAL).

    - SEM_TRIAL: nenhum trial e nenhuma assinatura.
    - TRIAL_ATIVO: trial ATIVO e dentro do prazo.
    - TRIAL_EXPIRADO: trial expirado, sem assinatura ativa.
    - ASSINATURA_ATIVA: assinatura com status ACTIVE.
    - ASSINATURA_VENCIDA: assinatura com status OVERDUE.
    - ASSINATURA_CANCELADA: assinatura com status CANCELLED.
    - PAGAMENTO_PENDENTE: assinatura com status PENDING.
    """

    SEM_TRIAL = "SEM_TRIAL"
    TRIAL_ATIVO = "TRIAL_ATIVO"
    TRIAL_EXPIRADO = "TRIAL_EXPIRADO"
    ASSINATURA_ATIVA = "ASSINATURA_ATIVA"
    ASSINATURA_VENCIDA = "ASSINATURA_VENCIDA"
    ASSINATURA_CANCELADA = "ASSINATURA_CANCELADA"
    PAGAMENTO_PENDENTE = "PAGAMENTO_PENDENTE"


@dataclass(frozen=True)
class StatusComercial:
    """
    Retorno determinístico do ComercialStatusService.

    - situacao: estado comercial da máquina de estados.
    - tem_acesso_comercial: True se o acesso comercial deve ser liberado.
    - mensagem: texto legível para exibição na interface.
    - tipo_usuario: valor do campo tipo_usuario do usuário.
    """

    situacao: SituacaoComercial
    tem_acesso_comercial: bool
    mensagem: str
    tipo_usuario: str = ""


class ComercialStatusService:
    """
    Fonte central da regra comercial.

    Método público:
        get_status_comercial(usuario) -> StatusComercial

    O serviço não modifica nenhum estado; apenas classifica com base nos
    registros legados (PerfilDeTeste e Assinatura). A decisão de bloqueio
    de acesso é mantida nos decorators que consultam este serviço.
    """

    # States terminais de PerfilDeTeste que não concedem acesso sozinhos.
    _TRIAL_TERMINAL = frozenset({"ENCERRADO", "CANCELADO"})

    # States de Assinatura que não concedem acesso sozinhos.
    _SUBSCRIPTION_NON_ACTIVE = frozenset({"PENDING", "OVERDUE", "CANCELLED"})

    def get_status_comercial(self, usuario) -> StatusComercial:
        """
        Classifica a situação comercial de um usuário.

        Args:
            usuario: instância do modelo de usuário configurado no Django
                     (django.contrib.auth.get_user_model()).

        Returns:
            StatusComercial com os campos situacao, tem_acesso_comercial,
            mensagem e tipo_usuario.
        """
        usuario_tipo = getattr(usuario, "tipo_usuario", None)

        # 1. Perfis distintos de PERSONAL não possuem acesso comercial.
        if usuario_tipo != Usuario.TIPO_CHOICES[1][0]:  # PERSONAL
            return StatusComercial(
                situacao=SituacaoComercial.SEM_TRIAL,
                tem_acesso_comercial=False,
                mensagem=(
                    "Perfis distintos de PERSONAL não possuem acesso "
                    "comercial."
                ),
                tipo_usuario=usuario_tipo or "",
            )

        # 2. Para PERSONAL: consultar PerfilDeTeste e Assinatura.
        perfil_de_teste = self._get_perfil_de_teste(usuario)
        assinatura = self._get_assinatura(usuario)

        trial_status = self._trial_status(usuario, perfil_de_teste)
        subscription_status = self._subscription_status(assinatura)

        situacao, tem_acesso_comercial, mensagem = (
            self._classificar(
                trial_status=trial_status,
                subscription_status=subscription_status,
            )
        )

        return StatusComercial(
            situacao=situacao,
            tem_acesso_comercial=tem_acesso_comercial,
            mensagem=mensagem,
            tipo_usuario=usuario_tipo,
        )

    # ------------------------------------------------------------------
    # RECUPERAÇÃO DE REGISTROS
    # ------------------------------------------------------------------

    def _get_perfil_de_teste(self, usuario) -> PerfilDeTeste | None:
        """
        Retorna o registro PerfilDeTeste do usuário, se existir.
        """
        if not isinstance(usuario, User):
            return None

        try:
            return PerfilDeTeste.objects.get(usuario=usuario)
        except PerfilDeTeste.DoesNotExist:
            return None

    def _get_assinatura(self, usuario) -> Assinatura | None:
        """
        Retorna o registro Assinatura do usuário, se existir.
        """
        if not isinstance(usuario, User):
            return None

        try:
            return Assinatura.objects.get(usuario=usuario)
        except Assinatura.DoesNotExist:
            return None

    # ------------------------------------------------------------------
    # CLASSIFICAÇÃO DE ESTADOS
    # ------------------------------------------------------------------

    def _trial_status(self, usuario, perfil_de_teste) -> str:
        """
        Classifica o estado do trial.

        Retorna uma das strings:
            - ATIVO
            - EXPIRADO
            - CONVERTIDO
            - CANCELADO
            - NAO_POSSUI
        """
        if perfil_de_teste is None:
            return "NAO_POSSUI"

        status = perfil_de_teste.status

        # Trial CANCELADO não concede acesso sozinho.
        if status == "CANCELADO":
            return "CANCELADO"

        # Trial EXPIRADO (incluso status ATIVO, dependendo do prazo).
        if status == "ATIVO" and perfil_de_teste.expirado:
            return "EXPIRADO"

        # Trial CONVERSO ou ENCERRADO não concede acesso sozinho.
        if status in {"CONVERTIDO", "ENCERRADO"}:
            return "CONVERTIDO" if status == "CONVERTIDO" else "ENCERRADO"

        # Status ATIVO e dentro do prazo.
        if status == "ATIVO" and not perfil_de_teste.expirado:
            return "ATIVO"

        return "NAO_POSSUI"

    def _subscription_status(self, assinatura) -> str:
        """
        Classifica o estado da assinatura.

        Retorna uma das strings:
            - ACTIVE
            - PENDING
            - OVERDUE
            - CANCELLED
            - NAO_POSSUI
        """
        if assinatura is None:
            return "NAO_POSSUI"

        return assinatura.status

    # ------------------------------------------------------------------
    # DECISÃO DE AUTORIZAÇÃO
    # ------------------------------------------------------------------

    def _classificar(
        self,
        trial_status: str,
        subscription_status: str,
    ) -> tuple[SituacaoComercial, bool, str]:
        """
        Determina a situação comercial e a autorização de acesso.

        Regras principais (priorizando o acesso real):
        1. Assinatura ACTIVE sempre concede acesso.
        2. Trial ATIVO válido concede acesso.
        3. Demais combinações não concedem acesso sozinhas.
        4. Trial CANCELADO sem assinatura => SEM_TRIAL.
        5. Trial CANCELADO com assinatura ACTIVE => ASSINATURA_ATIVA.
        """
        tem_acesso = False

        # 1. Assinatura ACTIVE sempre concede acesso.
        if subscription_status == "ACTIVE":
            return (
                SituacaoComercial.ASSINATURA_ATIVA,
                True,
                "Assinatura ativa. Acesso comercial liberado.",
            )

        # 2. Trial ATIVO válido concede acesso.
        if trial_status == "ATIVO":
            return (
                SituacaoComercial.TRIAL_ATIVO,
                True,
                "Seu trial está ativo. Acesso comercial liberado.",
            )

        # 3. Casos restantes não concedem acesso sozinhos.
        if trial_status == "CANCELADO" and subscription_status == "NAO_POSSUI":
            return (
                SituacaoComercial.SEM_TRIAL,
                False,
                "Seu período de trial foi cancelado. Acompanhe a área de "
                "situacao comercial para iniciar uma assinatura.",
            )

        # 4. Trial CANCELADO + assinatura PENDING/OvERDUE/CANCELLED.
        if trial_status == "CANCELADO":
            if subscription_status == "PENDING":
                return (
                    SituacaoComercial.PAGAMENTO_PENDENTE,
                    False,
                    "Seu trial foi cancelado e sua assinatura está pendente. "
                    "Acompanhe a area de situacao comercial para continuar.",
                )
            if subscription_status == "OVERDUE":
                return (
                    SituacaoComercial.ASSINATURA_VENCIDA,
                    False,
                    "Sua assinatura esta inadimplente. Acompanhe a area de "
                    "situacao comercial para continuar.",
                )
            if subscription_status == "CANCELLED":
                return (
                    SituacaoComercial.ASSINATURA_CANCELADA,
                    False,
                    "Sua assinatura foi cancelada. Acompanhe a area de "
                    "situacao comercial para iniciar uma nova assinatura.",
                )

        # 4. Sem trial (NAO_POSSUI) com assinatura nao-ativa.
        if trial_status == "NAO_POSSUI":
            if subscription_status == "PENDING":
                return (
                    SituacaoComercial.PAGAMENTO_PENDENTE,
                    False,
                    "Voce possui uma assinatura pendente. Acesse a area de "
                    "situacao comercial para verificar o status.",
                )
            if subscription_status == "OVERDUE":
                return (
                    SituacaoComercial.ASSINATURA_VENCIDA,
                    False,
                    "Sua assinatura esta inadimplente. Acesse a area de "
                    "situacao comercial para continuar.",
                )
            if subscription_status == "CANCELLED":
                return (
                    SituacaoComercial.ASSINATURA_CANCELADA,
                    False,
                    "Sua assinatura foi cancelada. Acesse a area de "
                    "situacao comercial para iniciar uma nova assinatura.",
                )

        # 5. Estados restantes sem acesso.
        if trial_status == "EXPIRADO":
            return (
                SituacaoComercial.TRIAL_EXPIRADO,
                False,
                "Seu trial expirou. Acompanhe a area de situacao "
                "comercial para ativar uma assinatura.",
            )

        if trial_status == "CONVERTIDO":
            if subscription_status == "PENDING":
                return (
                    SituacaoComercial.PAGAMENTO_PENDENTE,
                    False,
                    "Seu trial foi convertido e sua assinatura esta pendente. "
                    "Acompanhe a area de situacao comercial para continuar.",
                )
            if subscription_status == "OVERDUE":
                return (
                    SituacaoComercial.ASSINATURA_VENCIDA,
                    False,
                    "Sua assinatura esta inadimplente. Acompanhe a area de "
                    "situacao comercial para continuar.",
                )
            if subscription_status == "CANCELLED":
                return (
                    SituacaoComercial.ASSINATURA_CANCELADA,
                    False,
                    "Seu trial foi convertido e sua assinatura foi cancelada. "
                    "Acompanhe a area de situacao comercial para iniciar uma "
                    "nova assinatura.",
                )

        return (
            SituacaoComercial.SEM_TRIAL,
            False,
            "Você ainda nao possui acesso comercial. Acesse a area de "
            "situacao comercial para contratar.",
        )

    # ------------------------------------------------------------------
    # MENSAGENS DE APOIO
    # ------------------------------------------------------------------

    def _mensagem_situacao(self, situacao: SituacaoComercial) -> str:
        """Retorna a mensagem padrão para cada estado comercial."""
        mensagens = {
            SituacaoComercial.SEM_TRIAL: (
                "Você ainda nao possui acesso comercial. Acesse a area de "
                "situacao comercial para contratar."
            ),
            SituacaoComercial.TRIAL_ATIVO: (
                "Seu trial está ativo. Acesso comercial liberado."
            ),
            SituacaoComercial.TRIAL_EXPIRADO: (
                "Seu trial expirou. Acesse a area de situacao comercial "
                "para ativar uma assinatura."
            ),
            SituacaoComercial.ASSINATURA_ATIVA: (
                "Sua assinatura esta ativa. Acesso comercial liberado."
            ),
            SituacaoComercial.ASSINATURA_VENCIDA: (
                "Sua assinatura esta inadimplente. Acesse a area de "
                "situacao comercial para continuar."
            ),
            SituacaoComercial.ASSINATURA_CANCELADA: (
                "Sua assinatura foi cancelada. Acesse a area de "
                "situacao comercial para iniciar uma nova assinatura."
            ),
            SituacaoComercial.PAGAMENTO_PENDENTE: (
                "Sua assinatura esta pendente. Acesse a area de "
                "situacao comercial para continuar."
            ),
        }
        return mensagens.get(situacao, mensagens[SituacaoComercial.SEM_TRIAL])
