"""
Serviço de orquestração do fluxo de checkout hospedado no Asaas.

Responsabilidades desta etapa:
- Combinar a reserva local (CheckoutReservationService) com a criação
  remota no Asaas (CheckoutService).
- Persistir o asaas_checkout_id e o link de retorno no registro local.
- Expor o resultado de uma chamada para a camada de apresentação (view)
  através de uma assinatura simples e consistente.

Esta camada não realiza chamadas HTTP diretamente nem modifica
CheckoutService, views ou webhooks.
"""

from core.services.asaas.checkout_reservation_service import (
    CheckoutReservationService,
)
from core.services.asaas.checkout_service import (
    CheckoutService,
    CheckoutErroAmbiguo,
    CheckoutErroDefinitivo,
    mensagem_segura_para_erro,
)

from django.utils import timezone
from datetime import timedelta

# Estados da reserva local que indicam incerteza quanto à existência
# remota do checkout (timeout, falha de persistência, resposta perdida).
# Nesses estados NÃO se repete POST /v3/checkouts: a resolução segue
# exclusivamente por webhook CHECKOUT_* ou pela camada superior.
AMBIGUOUS_STATES = ('CREATING', 'UNKNOWN')

# Estados terminais do checkout local. Não são regredidos por eventos
# anteriores nem por respostas atrasadas do Asaas.
TERMINAL_STATES = ('PAID', 'CANCELED', 'EXPIRED', 'CONVERTED', 'FAILED')


class CheckoutOrchestrationService:
    """
    Orquestra a criação de um checkout hospedado no Asaas a partir da
    reserva local.

    O fluxo é:
    1. Reserva local (CheckoutReservationService).
    2. Verifica se a reserva já possui asaas_checkout_id e link.
    3. Se está completa, reutiliza a reserva sem novo POST.
    4. Se está incompleta, verifica seu estado:
       - Situação ambígua (CREATING/UNKNOWN): não realiza novo POST.
    5. Se for reserva nova e válida, solicita criação remota.
    6. Valida ID, link e status retornados.
    7. Persiste a associação local.
    8. Retorna resultado consistente.

    Métodos
    -------
    reservar_e_criar_checkout(self, user, plano, billing_type="CREDIT_CARD")
        Retorna (checkout, criado, link) conforme o fluxo acima.
    """

    def __init__(self):
        self.reserva = CheckoutReservationService()
        self.checkout = CheckoutService()

    def reservar_e_criar_checkout(self, user, plano, billing_type="CREDIT_CARD"):
        """
        Reserva e cria um checkout hospedado no Asaas para o usuário.

        Args:
            user: instância de Usuario (pessoal).
            plano: chave do plano (ex.: "MENSAL", "ANUAL").
            billing_type: tipo de cobrança (padrão "CREDIT_CARD").

        Returns:
            (checkout, criado, link) onde:
              checkout: instância do modelo Checkout persistida.
              criado: True se a reserva foi criada nesta chamada.
              link: URL do checkout hospedado no Asaas.
                    None quando a operação não está pronta para
                    redirecionamento (reserva incompleta/ambígua).
        """
        # 1. Reserva local.
        checkout, criado = self.reserva.reservar_checkout(
            user, plano, billing_type=billing_type
        )

        # 3. Reserva já completa: reutiliza sem novo POST.
        if checkout.asaas_checkout_id and checkout.link:
            return checkout, criado, checkout.link

        # 4. Reserva incompleta e não nova (already exists, ambiguous state
        #    like CREATING/UNKNOWN): não realiza novo POST.
        if not criado and checkout.status in AMBIGUOUS_STATES:
            # Representação explícita de recuperação pendente.
            return checkout, criado, None

        # 5. Reserva nova e válida: solicitar criação remota.
        # Marca o momento em que o envio para o Asaas é iniciado, para
        # distinguir reservas em andamento de reservas abandonadas.
        checkout.tentativa_envio_iniciada_em = timezone.now()
        checkout.save(update_fields=["tentativa_envio_iniciada_em"])

        try:
            resposta = self.checkout.create_checkout(
                user,
                plano,
                external_reference=checkout.external_reference,
                billing_type=billing_type,
            )
        except CheckoutErroDefinitivo as exc:
            # Falha definitiva: o Asaas não criou o checkout. Marca como
            # FAILED para liberar o usuário de uma reserva travada, sem
            # nunca repetir o POST automaticamente.
            if checkout.status not in TERMINAL_STATES:
                checkout.status = "FAILED"
                checkout.falha_motivo = mensagem_segura_para_erro(exc)
                checkout.save(
                    update_fields=["status", "falha_motivo", "atualizado_em"]
                )
            raise
        except CheckoutErroAmbiguo as exc:
            # Resultado ambíguo: não sabemos se o Asaas criou o checkout.
            # Marca como UNKNOWN e preserva o bloqueio de novas tentativas.
            # Não se repete o POST; a resolução segue por webhook ou
            # procedimento manual de reconciliação.
            if checkout.status not in TERMINAL_STATES:
                checkout.status = "UNKNOWN"
                checkout.falha_motivo = mensagem_segura_para_erro(exc)
                checkout.desconhecido_expira_em = timezone.now() + timedelta(
                    hours=24
                )
                try:
                    checkout.save(
                        update_fields=[
                            "status",
                            "falha_motivo",
                            "desconhecido_expira_em",
                            "atualizado_em",
                        ]
                    )
                except Exception:
                    # Se o banco estiver indisponível, não conseguimos
                    # nem salvar UNKNOWN. O registro permanece em CREATING
                    # e deve ser resolvido manualmente.
                    pass
            raise
        except Exception as exc:
            # Qualquer exceção não classificada é tratada como ambígua
            # por cautela: nunca se assume que o Asaas não criou o checkout.
            if checkout.status not in TERMINAL_STATES:
                checkout.status = "UNKNOWN"
                checkout.falha_motivo = mensagem_segura_para_erro(exc)
                checkout.desconhecido_expira_em = timezone.now() + timedelta(
                    hours=24
                )
                try:
                    checkout.save(
                        update_fields=[
                            "status",
                            "falha_motivo",
                            "desconhecido_expira_em",
                            "atualizado_em",
                        ]
                    )
                except Exception:
                    pass
            raise

        # 6. Validar ID, link e status retornados.
        if not resposta.get("id"):
            raise ValueError("Resposta do Asaas sem checkout.id")
        if not resposta.get("link"):
            raise ValueError("Resposta do Asaas sem checkout.link")

        # 6. Persistir a associação local.
        checkout.asaas_checkout_id = resposta["id"]
        checkout.link = resposta["link"]
        checkout.status = resposta.get("status", "ACTIVE")
        checkout.save(
            update_fields=["asaas_checkout_id", "link", "status"]
        )

        # 7. Retornar resultado consistente.
        return checkout, True, resposta["link"]
