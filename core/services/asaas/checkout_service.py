from datetime import datetime, timedelta

from django.core.exceptions import PermissionDenied

from .client import AsaasClient
from .subscription_service import PLANOS, SubscriptionService

CHECKOUT_CALLBACK_SUCCESS_URL = "/assinatura/checkout/confirmado/"
CHECKOUT_CALLBACK_CANCEL_URL = "/assinatura/checkout/cancelado/"
CHECKOUT_CALLBACK_EXPIRED_URL = "/assinatura/checkout/expirado/"

CHECKOUT_MINUTES_TO_EXPIRE = 10
CHECKOUT_BILLING_TYPE_PERMITIDO = "CREDIT_CARD"
CHECKOUT_CHARGE_TYPE_RECURRENT = "RECURRENT"


class CheckoutService:
    """
    Prepara a criação de um Checkout recorrente no Asaas hospedado.

    Responsabilidades:
    - validar o usuário (apenas PERSONAL);
    - consultar preços exclusivamente em SubscriptionService.PLANOS;
    - aceitar somente CREDIT_CARD nesta primeira versão;
    - usar cycle e value do plano;
    - usar externalReference não sensível;
    - configurar callback (success/cancel/expired), minutesToExpire e items;
    - retornar id, link e status do checkout;
    - não ativar assinatura;
    - não converter trial;
    - não alterar status comercial.
    """

    def __init__(self, client=None):
        self.client = client or AsaasClient()

    def create_checkout(self, user, plano, external_reference=None, billing_type=None):
        if getattr(user, "tipo_usuario", None) != "PERSONAL":
            raise PermissionDenied(
                "Acesso negado: apenas PERSONAL pode criar checkout."
            )

        if billing_type is None:
            billing_type = CHECKOUT_BILLING_TYPE_PERMITIDO

        if billing_type != CHECKOUT_BILLING_TYPE_PERMITIDO:
            raise ValueError(
                "Billing type não permitido: {}. ".format(billing_type)
                + "Apenas {} é aceito nesta versão.".format(
                    CHECKOUT_BILLING_TYPE_PERMITIDO
                )
            )

        if plano not in PLANOS:
            raise ValueError("Plano inválido: {}".format(plano))

        if external_reference is None:
            raise ValueError("external_reference é obrigatório.")

        config = PLANOS[plano]

        # Primeira cobrança e data de término (informações não sensíveis)
        next_due_date = (
            datetime.now() + timedelta(days=1)
        ).strftime("%Y-%m-%d %H:%M:%S")
        end_date = (datetime.now() + timedelta(days=365)).strftime("%Y-%m-%d")

        data = {
            "billingTypes": [CHECKOUT_BILLING_TYPE_PERMITIDO],
            "chargeTypes": [CHECKOUT_CHARGE_TYPE_RECURRENT],
            "subscription": {
                "cycle": config["cycle"],
                "nextDueDate": next_due_date,
                "endDate": end_date,
            },
            "callback": {
                "successUrl": CHECKOUT_CALLBACK_SUCCESS_URL,
                "cancelUrl": CHECKOUT_CALLBACK_CANCEL_URL,
                "expiredUrl": CHECKOUT_CALLBACK_EXPIRED_URL,
            },
            "minutesToExpire": CHECKOUT_MINUTES_TO_EXPIRE,
            "items": [
                {
                    "name": "FitFlix - Plano {}".format(plano),
                    "description": config["description"],
                    "quantity": 1,
                    "value": float(config["value"]),
                }
            ],
            "externalReference": external_reference,
        }

        response = self.client.create_checkout(data)

        # Validar presença obrigatória de checkout.id e checkout.link
        checkout = response.get("checkout") if isinstance(response, dict) else None
        if checkout is None:
            checkout = response

        if not checkout.get("id"):
            raise ValueError("Resposta do Asaas sem checkout.id")
        if not checkout.get("link"):
            raise ValueError("Resposta do Asaas sem checkout.link")

        return {
            "id": checkout["id"],
            "link": checkout["link"],
            "status": checkout.get("status", "ACTIVE"),
        }
