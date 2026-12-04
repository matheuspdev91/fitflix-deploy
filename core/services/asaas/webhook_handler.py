import logging

from django.db import IntegrityError, transaction
from django.contrib.auth import get_user_model

from core.models import (
    Assinatura,
    Checkout,
    PagamentoAsaas,
    Usuario,
    WebhookEvent,
)
from core.services.perfil_de_teste_service import PerfilDeTesteService


logger = logging.getLogger(__name__)
User = get_user_model()


class WebhookHandler:

    @classmethod
    def process(cls, payload):
        event_id = payload.get("id")
        event_type = payload.get("event")

        if not event_id or not event_type:
            raise ValueError(
                "Payload inválido: faltando id ou event"
            )

        payment = payload.get("payment") or {}
        subscription = payload.get("subscription") or {}
        checkout = payload.get("checkout") or {}

        payment_id = payment.get("id", "")

        with transaction.atomic():

            # Idempotência:
            # Verifica se o evento já foi processado. Usamos
            # .filter().first() sem select_for_update() para evitar
            # bloqueios desnecessários em linhas inexistentes.
            existing_event = WebhookEvent.objects.filter(
                event_id=event_id
            ).first()

            if existing_event:
                logger.info(
                    f"Evento {event_id} idempotente."
                )
                return True

            # Criar o evento dentro de um savepoint. Se outro processo
            # criar o mesmo evento simultaneamente, a restrição única
            # levanta IntegrityError; em seguida revertemos o savepoint
            # e verificamos se o evento já existe.
            sid = transaction.savepoint()
            try:
                event = WebhookEvent.objects.create(
                    event_id=event_id,
                    event_type=event_type,
                    payment_id=payment_id,
                    payload=payload,
                    status="PROCESSED",
                )
            except IntegrityError:
                # Outro processamento criou o evento concorrentemente.
                transaction.savepoint_rollback(sid)
                existing_event = WebhookEvent.objects.filter(
                    event_id=event_id
                ).first()
                if existing_event:
                    logger.info(
                        f"Evento {event_id} idempotente "
                        "(criado por outra thread)."
                    )
                    return True
                raise

            try:
                handled = cls._handle_event(
                    event_type=event_type,
                    payment=payment,
                    subscription=subscription,
                    checkout=checkout,
                )

                if not handled:
                    event.status = "IGNORED"
                    event.save(update_fields=["status"])

            except Exception as exc:
                logger.error(
                    f"Erro ao processar webhook {event_id}: {exc}"
                )
                raise

            return True

    @classmethod
    def _handle_event(
        cls,
        event_type,
        payment,
        subscription,
        checkout,
    ):
        # Eventos financeiros
        if event_type.startswith("PAYMENT_"):
            return cls._handle_payment(
                event_type,
                payment,
            )

        # Eventos do ciclo de vida da assinatura
        if event_type.startswith("SUBSCRIPTION_"):
            return cls._handle_subscription(
                event_type,
                subscription,
            )

        # Eventos do ciclo de vida do checkout hospedado
        if event_type.startswith("CHECKOUT_"):
            return cls._handle_checkout(
                event_type,
                checkout,
            )

        return False

    # ==========================================================
    # PAGAMENTOS
    # ==========================================================

    @classmethod
    def _handle_payment(cls, event_type, payment):
        payment_id = payment.get("id")

        if not payment_id:
            return False

        assinatura = cls._get_assinatura_from_payment(payment)

        if not assinatura:
            logger.warning(
                "Pagamento recebido sem assinatura "
                f"identificável: {payment_id}"
            )
            return False

        status_map = {
            "PAYMENT_CREATED": "PENDING",
            "PAYMENT_CONFIRMED": "CONFIRMED",
            "PAYMENT_RECEIVED": "RECEIVED",
            "PAYMENT_OVERDUE": "OVERDUE",
            "PAYMENT_REFUNDED": "REFUNDED",
            "PAYMENT_DELETED": "DELETED",
        }

        status = status_map.get(event_type)

        if not status:
            return False

        defaults = {
            "assinatura": assinatura,
            "status": status,
        }

        if payment.get("value") is not None:
            defaults["valor"] = payment["value"]

        if payment.get("dueDate"):
            defaults["data_vencimento"] = payment["dueDate"]

        # Se o pagamento foi recebido, guarda também a data.
        if event_type == "PAYMENT_RECEIVED":
            defaults["recebido_em"] = payment.get(
                "paymentDate"
            ) or payment.get(
                "confirmedDate"
            )

        PagamentoAsaas.objects.update_or_create(
            asaas_payment_id=payment_id,
            defaults=defaults,
        )

        # Somente RECEIVED torna a assinatura ACTIVE.
        #
        # OVERDUE, REFUNDED e DELETED são estados da cobrança,
        # não cancelamento automático da assinatura.
        #
        # A conversão do trial em assinatura paga ocorre SOMENTE aqui,
        # dentro do mesmo transaction.atomic() de process().
        if event_type == "PAYMENT_RECEIVED":
            cls._activate_subscription(assinatura)
            cls._converter_trial(assinatura)

        return True

    @classmethod
    def _get_assinatura_from_payment(cls, payment):
        subscription_id = payment.get("subscription")
        customer_id = payment.get("customer")

        # Caminho preferencial:
        # payment.subscription → Assinatura.
        # Se subscription está presente e não encontra assinatura,
        # NÃO há fallback por customer.
        if subscription_id:
            # 1. Consultar a assinatura SEM bloqueio, apenas para descobrir
            #    o usuario_id. Não confiar neste dado depois de bloquear.
            assinatura_previa = (
                Assinatura.objects
                .filter(asaas_subscription_id=subscription_id)
                .first()
            )
            if assinatura_previa is None:
                # subscription presente, mas assinatura não encontrada:
                # não há fallback por customer.
                return None

            usuario_id = assinatura_previa.usuario_id

            # 2. Bloquear o Usuario primeiro, seguindo a ordem global:
            #    Usuario -> Assinatura -> Checkout/PagamentoAsaas.
            usuario_bloqueado = (
                Usuario.objects
                .select_for_update()
                .filter(pk=usuario_id)
                .first()
            )
            if usuario_bloqueado is None:
                return None

            # 3. Bloquear a Assinatura, revalidando que continua
            #    pertencendo ao usuário e corresponde ao asaas_subscription_id
            #    recebido. Não confiar na consulta preliminar sem bloqueio.
            assinatura = (
                Assinatura.objects
                .select_for_update()
                .filter(
                    asaas_subscription_id=subscription_id,
                    usuario=usuario_bloqueado,
                )
                .first()
            )
            if assinatura is None:
                # A associação mudou entre a consulta inicial e a
                # aquisição dos bloqueios: tratar com segurança.
                return None

            # Se customer também está presente, validar a
            # correspondência entre o cliente e o proprietário
            # da assinatura.
            if customer_id is not None:
                if usuario_bloqueado.asaas_customer_id != customer_id:
                    logger.warning(
                        "Inconsistência de cliente: assinatura %s → "
                        "usuário %s, pagamento.customer=%s",
                        subscription_id,
                        usuario_bloqueado.asaas_customer_id,
                        customer_id,
                    )
                    return None
            return assinatura

        # subscription ausente: fallback para customer.
        if not customer_id:
            return None

        usuario = (
            User.objects
            .select_for_update()
            .filter(asaas_customer_id=customer_id)
            .first()
        )

        if not usuario:
            logger.warning(
                "Usuário não encontrado para "
                f"asaas_customer_id={customer_id}"
            )
            return None

        # Bloqueia a assinatura do usuário após bloquear o Usuario,
        # seguindo a ordem global Usuario -> Assinatura.
        assinatura = (
            Assinatura.objects
            .select_for_update()
            .filter(usuario=usuario)
            .first()
        )
        if assinatura is None:
            logger.warning(
                "Nenhuma assinatura local associada ao usuário "
                f"asaas_customer_id={customer_id}; "
                f"pagamento {payment.get('id')} não será associado."
            )
            return None

        return assinatura

    @classmethod
    def _activate_subscription(cls, assinatura):
        # Uma assinatura cancelada não é ressuscitada
        # por um evento de pagamento.
        if assinatura.status == "CANCELLED":
            return

        assinatura.status = "ACTIVE"
        assinatura.save(
            update_fields=[
                "status",
                "atualizado_em",
            ]
        )

    @classmethod
    def _converter_trial(cls, assinatura):
        """
        Converte o trial do profissional em assinatura paga.

        Só ocorre quando a assinatura efetivamente ficou ACTIVE
        (isto é, o pagamento foi validado). O trial do profissional é
        atualizado pelo PerfilDeTesteService, que preserva os estados
        terminais e nunca cria um PerfilDeTeste nesta via.

        A operação é local (sem chamada externa ao Asaas) e ocorre
        dentro do transaction.atomic() de process().
        """
        assinatura.refresh_from_db(fields=["status"])

        if assinatura.status != "ACTIVE":
            return None

        service = PerfilDeTesteService()
        return service.converter_por_pagamento(assinatura.usuario)

    # ==========================================================
    # ASSINATURAS
    # ==========================================================

    @classmethod
    def _handle_subscription(
        cls,
        event_type,
        subscription,
    ):
        subscription_id = subscription.get("id")

        if not subscription_id:
            return False

        customer_id = subscription.get("customer")

        usuario = None

        if customer_id:
            usuario = (
                User.objects
                .select_for_update()
                .filter(
                    asaas_customer_id=customer_id
                )
                .first()
            )

        if not usuario:
            logger.warning(
                "Usuário não encontrado para assinatura "
                f"{subscription_id}"
            )
            return False

        assinatura, _ = (
            Assinatura.objects
            .select_for_update()
            .get_or_create(
                usuario=usuario,
                defaults={
                    "asaas_subscription_id": subscription_id,
                },
            )
        )

        # Garante que o ID da assinatura esteja sincronizado.
        if (
            assinatura.asaas_subscription_id
            != subscription_id
        ):
            assinatura.asaas_subscription_id = (
                subscription_id
            )

        # Cancelamento explícito da assinatura.
        if event_type in (
            "SUBSCRIPTION_INACTIVATED",
            "SUBSCRIPTION_DELETED",
        ):
            assinatura.status = "CANCELLED"

        # Criação/atualização da assinatura:
        #
        # SUBSCRIPTION_CREATED / SUBSCRIPTION_UPDATED NÃO concedem
        # acesso pago. Mesmo quando o payload do Asaas informa status
        # ACTIVE, a ativação comercial ocorre exclusivamente pelo fluxo
        # PAYMENT_RECEIVED válido.
        elif event_type in (
            "SUBSCRIPTION_CREATED",
            "SUBSCRIPTION_UPDATED",
        ):
            # O cancelamento/inativação informada pelo Asaas é
            # preservado; apenas a promoção para ACTIVE foi removida.
            asaas_status = subscription.get("status")

            if asaas_status in (
                "INACTIVE",
                "CANCELLED",
            ):
                assinatura.status = "CANCELLED"

        # Associar checkout PAID do usuário à assinatura (apenas em criação).
        # Não reabre trial, não ativa assinatura, não concede acesso.
        if event_type == "SUBSCRIPTION_CREATED":
            cls._associar_checkout_assinatura(
                usuario=usuario,
                assinatura=assinatura,
            )

        assinatura.save(
            update_fields=[
                "asaas_subscription_id",
                "status",
                "atualizado_em",
            ]
        )

        return True

    @classmethod
    def _associar_checkout_assinatura(
        cls,
        usuario,
        assinatura,
    ):
        """Associa um checkout PAID do usuário à assinatura.

        Regras:
        - Somente checkouts com status PAID são elegíveis (contratação
          concluída confirmada pelo Asaas).
        - Deve existir exatamente um candidato; zero ou múltiplos não
          produzem associação.
        - Não sobrescreve um vínculo já existente com outra assinatura.
        - Preservar a integridade entre Checkout.usuario e
          Assinatura.usuario.
        """
        # Bloqueia o Usuario primeiro, seguindo a ordem global:
        # Usuario -> Assinatura -> Checkout/PagamentoAsaas.
        usuario_bloqueado = (
            Usuario.objects
            .select_for_update()
            .filter(pk=usuario.pk)
            .first()
        )
        if usuario_bloqueado is None:
            return

        checkouts = (
            Checkout.objects
            .select_for_update()
            .filter(usuario=usuario_bloqueado, status="PAID")
        )

        if checkouts.count() != 1:
            return

        checkout = checkouts.first()

        # Não sobrescrever vínculo existente com outra assinatura.
        if (
            checkout.assinatura is not None
            and checkout.assinatura_id != assinatura.id
        ):
            return

        checkout.assinatura = assinatura
        checkout.save(update_fields=["assinatura", "atualizado_em"])

    # ==========================================================
    # CHECKOUTS
    # ==========================================================

    @classmethod
    def _handle_checkout(
        cls,
        event_type,
        checkout,
    ):
        """Atualiza o checkout local com base em eventos CHECKOUT_* do Asaas.

        Eventos suportados:
        - CHECKOUT_CREATED → status ACTIVE
        - CHECKOUT_PAID → status PAID
        - CHECKOUT_CANCELED → status CANCELED
        - CHECKOUT_EXPIRED → status EXPIRED

        O checkout local é localizado pelo asaas_checkout_id. Se não for
        encontrado, o evento é ignorado (não se cria checkout via webhook).
        Estados terminais (PAID, CANCELED, EXPIRED, CONVERTED, FAILED) não
        são regredidos por eventos anteriores.
        """
        checkout_id = checkout.get("id")

        if not checkout_id:
            return False

        # 1. Consultar o Checkout SEM bloqueio, apenas para identificar o
        #    usuario_id. Não confiar neste dado depois de bloquear.
        checkout_previo = (
            Checkout.objects
            .filter(asaas_checkout_id=checkout_id)
            .first()
        )
        if checkout_previo is None:
            logger.warning(
                "Checkout Asaas não encontrado localmente: %s", checkout_id
            )
            return False

        usuario_id = checkout_previo.usuario_id

        # 2. Bloquear o Usuario primeiro, seguindo a ordem global:
        #    Usuario -> Checkout/PagamentoAsaas.
        usuario_bloqueado = (
            Usuario.objects
            .select_for_update()
            .filter(pk=usuario_id)
            .first()
        )
        if usuario_bloqueado is None:
            return False

        # 3. Bloquear o Checkout, revalidando que continua pertencendo ao
        #    mesmo usuário. Não permitir que a consulta preliminar sem
        #    bloqueio seja usada como garantia de integridade.
        try:
            checkout_local = Checkout.objects.select_for_update().get(
                asaas_checkout_id=checkout_id,
                usuario=usuario_bloqueado,
            )
        except Checkout.DoesNotExist:
            # A associação mudou entre a consulta inicial e a aquisição
            # dos bloqueios: manter tratamento seguro.
            logger.warning(
                "Checkout %s não pertence mais ao usuário %s. "
                "Evento ignorado.", checkout_id, usuario_id
            )
            return False

        status_map = {
            "CHECKOUT_CREATED": "ACTIVE",
            "CHECKOUT_PAID": "PAID",
            "CHECKOUT_CANCELED": "CANCELED",
            "CHECKOUT_EXPIRED": "EXPIRED",
        }

        novo_status = status_map.get(event_type)

        if not novo_status:
            return False

        # Estados terminais não são regredidos.
        terminais = ("PAID", "CANCELED", "EXPIRED", "CONVERTED", "FAILED")
        if checkout_local.status in terminais and novo_status != checkout_local.status:
            logger.warning(
                "Checkout %s já está em estado terminal %s. "
                "Evento %s ignorado.",
                checkout_id,
                checkout_local.status,
                event_type,
            )
            return True

        checkout_local.status = novo_status
        checkout_local.save(update_fields=["status", "atualizado_em"])

        return True
