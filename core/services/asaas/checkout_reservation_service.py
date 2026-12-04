"""
Serviço de reserva persistente para criação de Checkout hospedado no Asaas.

Responsabilidades desta etapa (sem integração com chamada HTTP externa):
- Criar a reserva localmente antes de qualquer chamada ao Asaas.
- Garantir, no banco, que exista no máximo uma reserva em andamento por
  usuário nos estados CREATING, UNKNOWN, ACTIVE e PAID.
- Impedir nova reserva quando o usuário já possui Assinatura ACTIVE.
- Tratar IntegrityError fora do transaction.atomic() que sofreu a violação.
- Não realizar chamadas HTTP.
- Não modificar o CheckoutService existente.
"""

from datetime import timedelta
from uuid import uuid4

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from core.models import Assinatura, Checkout, Usuario


class CheckoutReservationService:
    """
    Orquestra a criação da reserva persistente de Checkout.

    reservar_checkout(user, plano, billing_type) retorna (checkout, criado),
    onde 'criado' é True quando a reserva foi criada nesta chamada e False
    quando uma reserva existente foi retornada.
    """

    ESTADOS_EM_ANDAMENTO = ("CREATING", "UNKNOWN", "ACTIVE", "PAID")

    def __init__(self):
        pass

    def reservar_checkout(self, user, plano, billing_type="CREDIT_CARD"):
        """
        Cria ou retorna a reserva de checkout para o usuário.

        Regras de segurança:
        - Apenas PERSONAL pode reservar.
        - Não permite reserva se houver Assinatura ACTIVE.
        - Não permite nova reserva se houver checkout em CREATING, UNKNOWN,
          ACTIVE ou PAID para o mesmo usuário.
        - Gera external_reference único por tentativa (UUID).
        - Persiste a reserva em transação curta, fechada antes de qualquer
          chamada externa (que não ocorre nesta etapa).
        """

        # --------------------------------------------------
        # 1. Controle de acesso: apenas PERSONAL.
        # --------------------------------------------------
        if getattr(user, "tipo_usuario", None) != "PERSONAL":
            raise PermissionDenied(
                "Acesso negado: apenas PERSONAL pode reservar checkout."
            )

        # --------------------------------------------------
        # 2. Plano válido.
        # --------------------------------------------------
        from core.services.asaas.subscription_service import PLANOS

        if plano not in PLANOS:
            raise ValueError("Plano inválido: {}".format(plano))

        if billing_type != "CREDIT_CARD":
            raise ValueError(
                f"Billing type não permitido: {billing_type}. "
                "Apenas CREDIT_CARD é aceito."
            )

        config = PLANOS[plano]

        # --------------------------------------------------
        # 3. E 4. Dentro de uma única transação curta, bloqueia a
        #    linha do usuário, verifica Assinatura ACTIVE e reservas
        #    existentes em andamento, serializando requisições concorrentes.
        # --------------------------------------------------
        agora = timezone.now()
        # prazos: reserva local (24h para liberação de segurança) e
        # prazo do link hospedado (10 minutos, conforme CHECKOUT_MINUTES_TO_EXPIRE)
        try:
            from core.services.asaas.checkout_service import (
                CHECKOUT_MINUTES_TO_EXPIRE,
            )
        except ImportError:  # pragma: no cover - fallback defensivo
            CHECKOUT_MINUTES_TO_EXPIRE = 10

        reserva_expira_em = agora + timedelta(hours=24)
        link_expira_em = agora + timedelta(minutes=CHECKOUT_MINUTES_TO_EXPIRE)

        try:
            with transaction.atomic():
                # Bloqueia a linha do usuário pelo PK primeiro (ordem: Usuario
                # -> Assinatura -> Checkout). Qualquer outro fluxo que altere
                # a assinatura do mesmo usuário (futuro webhook
                # PAYMENT_RECEIVED) deve bloquear essa mesma linha antes de
                # prosseguir.
                usuario_bloqueado = (
                    Usuario.objects.select_for_update()
                    .filter(pk=user.pk)
                    .first()
                )
                if usuario_bloqueado is None:
                    raise ValidationError("Usuário não encontrado.")

                # Bloqueia a assinatura do usuário antes de consultá-la,
                # seguindo a ordem global: Usuario -> Assinatura -> Checkout.
                assinatura_bloqueada = (
                    Assinatura.objects
                    .select_for_update()
                    .filter(usuario=usuario_bloqueado)
                    .first()
                )

                # Verifica se já existe Assinatura ACTIVE para este usuário.
                if (
                    assinatura_bloqueada is not None
                    and assinatura_bloqueada.status == "ACTIVE"
                ):
                    raise ValidationError(
                        "Usuário já possui assinatura ativa. "
                        "Não é possível criar novo checkout."
                    )

                # Verifica se já existe reserva em andamento para este usuário.
                reserva_existente = (
                    Checkout.objects.select_for_update()
                    .filter(
                        usuario=usuario_bloqueado,
                        status__in=self.ESTADOS_EM_ANDAMENTO,
                    )
                    .first()
                )

                if reserva_existente:
                    return reserva_existente, False

                # Cria a reserva. O external_reference é gerado aqui, dentro
                # da transação, e nunca recriado quando uma reserva existente
                # é retornada.
                checkout = Checkout(
                    usuario=usuario_bloqueado,
                    asaas_checkout_id=None,
                    link="",
                    external_reference="fitflix-checkout-{}-{}".format(
                        usuario_bloqueado.pk, uuid4()
                    ),
                    plano=plano,
                    ciclo=config["cycle"],
                    valor=config["value"],
                    billing_type=billing_type,
                    status="CREATING",
                    link_expira_em=link_expira_em,
                    reserva_expira_em=reserva_expira_em,
                    desconhecido_expira_em=None,
                    tentativa_envio_iniciada_em=None,
                    assinatura=None,
                    falha_motivo=None,
                )
                checkout.save()

        except IntegrityError:
            # ----------------------------------------------
            # IntegrityError capturado depois do rollback automático
            # do transaction.atomic() que sofreu a violação.
            # Outra transação criou a reserva primeiro.
            # Nota: select_for_update() foi removido desta consulta
            # porque estamos fora de transaction.atomic() após o rollback.
            # ----------------------------------------------
            reserva_existente = (
                Checkout.objects.filter(
                    usuario=user, status__in=self.ESTADOS_EM_ANDAMENTO
                ).first()
            )
            if reserva_existente:
                return reserva_existente, False
            raise

        return checkout, True
