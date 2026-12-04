from datetime import timedelta
from urllib.parse import quote, urljoin, urlparse

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.utils import timezone

from .client import AsaasClient
from .exceptions import AsaasAPIError, AsaasAuthenticationError
from .subscription_service import PLANOS, SubscriptionService

CHECKOUT_CALLBACK_SUCCESS_URL = "/assinatura/checkout/confirmado/"
CHECKOUT_CALLBACK_CANCEL_URL = "/assinatura/checkout/cancelado/"
CHECKOUT_CALLBACK_EXPIRED_URL = "/assinatura/checkout/expirado/"

CHECKOUT_MINUTES_TO_EXPIRE = 10
CHECKOUT_BILLING_TYPE_PERMITIDO = "CREDIT_CARD"
CHECKOUT_CHARGE_TYPE_RECURRENT = "RECURRENT"

# Link do checkout hospedado no Asaas, construído a partir do ID retornado.
# Documentação oficial: https://docs.asaas.com/docs/link-do-checkout-e-redirecionamento-do-cliente
CHECKOUT_SESSION_SHOW_URL = "https://asaas.com/checkoutSession/show"


class CheckoutErroDefinitivo(Exception):
    """Falha definitiva: o Asaas não criou o checkout.

    Aplica-se a erros de validação local (antes de qualquer chamada HTTP),
    erros de autenticação (401) e erros 4xx do Asaas. Nesses casos sabemos
    com certeza que o checkout remoto não foi criado.
    """


class CheckoutErroAmbiguo(Exception):
    """Resultado ambíguo: não sabemos se o Asaas criou o checkout.

    Aplica-se a timeouts, falhas de conexão, erros 5xx e respostas 2xx
    inválidas ou sem ID. O Asaas pode ter criado o checkout antes da
    falha, portanto não se deve repetir o POST automaticamente.
    """


def _classificar_erro_comunicacao(exc):
    """Classifica uma exceção de comunicação com o Asaas.

    Retorna CheckoutErroDefinitivo quando há evidência de que o Asaas
    não criou o checkout (erros 4xx definitivos como 400, 401, 422),
    ou CheckoutErroAmbiguo quando não é possível determinar (5xx,
    timeout, falha de conexão, 408, 429).

    408 (Request Timeout): o servidor não conseguiu processar a
    requisição no tempo esperado, mas pode tê-la processado antes do
    timeout. Tratamos como ambíguo por cautela.

    429 (Too Many Requests): limite de taxa excedido. Não há evidência
    de que a requisição foi rejeitada antes da criação do checkout.
    Tratamos como ambíguo por cautela.
    """
    # Erros de autenticação (401): o Asaas rejeitou a requisição.
    if isinstance(exc, AsaasAuthenticationError):
        return CheckoutErroDefinitivo(str(exc))

    # Erros da API com status code disponível.
    if isinstance(exc, AsaasAPIError):
        if exc.status_code is not None:
            # Erros 4xx definitivos: o servidor rejeitou explicitamente
            # a requisição e não criou o checkout.
            if exc.status_code in (400, 401, 402, 403, 404, 405, 406,
                                   407, 409, 410, 411, 412, 413, 414,
                                   415, 416, 417, 418, 420, 421, 422,
                                   423, 424, 425, 426, 427, 428):
                return CheckoutErroDefinitivo(str(exc))
            # 408 e 429 são ambíguos: não há garantia de que o checkout
            # não foi criado.
            if exc.status_code in (408, 429):
                return CheckoutErroAmbiguo(str(exc))
            # Erros 5xx: servidor pode ter processado antes de falhar.
            if 500 <= exc.status_code < 600:
                return CheckoutErroAmbiguo(str(exc))

        # Sem status code: timeout, falha de conexão, etc.
        return CheckoutErroAmbiguo(str(exc))

    # Outras exceções de requests (conexão, timeout, etc.)
    return CheckoutErroAmbiguo(str(exc))


def mensagem_segura_para_erro(exc):
    """Retorna uma mensagem de erro segura para armazenamento em banco.

    Nunca inclui dados sensíveis (tokens, credenciais, corpo completo
    da resposta HTTP, dados pessoais).
    """
    if isinstance(exc, AsaasAPIError):
        if exc.response_text_sanitizado:
            return exc.response_text_sanitizado
        if exc.status_code is not None:
            return "Erro HTTP {} no Asaas.".format(exc.status_code)
        return "Erro de comunicação com Asaas."

    if isinstance(exc, AsaasAuthenticationError):
        return "Erro de autenticação com Asaas."

    if isinstance(exc, ValueError):
        return str(exc)

    # Exceções genéricas: mensagem genérica sem detalhes internos.
    return "Erro inesperado ao comunicar com Asaas."


def _validar_callback_base_url(valor):
    """Valida que a URL-base de callback é uma URL HTTPS absoluta válida.

    Regras:
    - Deve ser uma string não vazia.
    - Esquema deve ser HTTPS.
    - Hostname deve ser válido.
    - Rejeita credenciais (user:password@host).
    - Rejeita query string (?...).
    - Rejeita fragmento (#...).
    - Rejeita URLs sem domínio.
    - Normaliza barras finais sem perder eventual prefixo de caminho.
    - Nunca confia no cabeçalho HTTP Host.

    Retorna a URL normalizada (sem barra final) ou levanta ValueError com
    mensagem clara, sem expor dados sensíveis.
    """
    if not isinstance(valor, str):
        raise ValueError("ASAAS_CALLBACK_BASE_URL inválida.")

    valor = valor.strip()
    if not valor:
        raise ValueError(
            "ASAAS_CALLBACK_BASE_URL não configurada. "
            "Defina a URL pública absoluta HTTPS antes de criar checkout."
        )

    partes = urlparse(valor)

    if partes.scheme != "https":
        raise ValueError(
            "ASAAS_CALLBACK_BASE_URL deve usar HTTPS absoluto."
        )

    if not partes.netloc:
        raise ValueError(
            "ASAAS_CALLBACK_BASE_URL deve conter um domínio válido."
        )

    # Rejeitar credenciais embutidas (ex.: https://user:pass@host.com)
    if partes.username or partes.password:
        raise ValueError(
            "ASAAS_CALLBACK_BASE_URL não deve conter credenciais."
        )

    # Rejeitar query string
    if partes.query:
        raise ValueError(
            "ASAAS_CALLBACK_BASE_URL não deve conter query string."
        )

    # Rejeitar fragmento
    if partes.fragment:
        raise ValueError(
            "ASAAS_CALLBACK_BASE_URL não deve conter fragmento."
        )

    # Normalizar barra final, preservando eventual prefixo de caminho.
    base = valor.rstrip("/")
    return base


def _resolve_callback_url(relative_path):
    """Constrói URL absoluta do callback.

    Lê settings.ASAAS_CALLBACK_BASE_URL no momento da execução (não na
    importação do módulo) e valida o valor recebido. Nunca retorna caminho
    relativo nem confia no cabeçalho HTTP Host.
    """
    raw = getattr(settings, "ASAAS_CALLBACK_BASE_URL", None)

    if not raw:
        raise ValueError(
            "ASAAS_CALLBACK_BASE_URL não configurada. "
            "Defina a URL pública absoluta HTTPS antes de criar checkout."
        )

    base = _validar_callback_base_url(raw)

    # urljoin concatena domínio e caminho sem duplicar barras.
    return urljoin(base + "/", relative_path.lstrip("/"))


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
            raise CheckoutErroDefinitivo(
                "Acesso negado: apenas PERSONAL pode criar checkout."
            )

        if billing_type is None:
            billing_type = CHECKOUT_BILLING_TYPE_PERMITIDO

        if billing_type != CHECKOUT_BILLING_TYPE_PERMITIDO:
            raise CheckoutErroDefinitivo(
                "Billing type não permitido: {}. ".format(billing_type)
                + "Apenas {} é aceito nesta versão.".format(
                    CHECKOUT_BILLING_TYPE_PERMITIDO
                )
            )

        if plano not in PLANOS:
            raise CheckoutErroDefinitivo("Plano inválido: {}".format(plano))

        if external_reference is None:
            raise CheckoutErroDefinitivo("external_reference é obrigatório.")

        # A base de callback deve estar configurada e válida antes de qualquer
        # chamada ao Asaas. A validação ocorre no momento da execução.
        try:
            success_url = _resolve_callback_url(CHECKOUT_CALLBACK_SUCCESS_URL)
            cancel_url = _resolve_callback_url(CHECKOUT_CALLBACK_CANCEL_URL)
            expired_url = _resolve_callback_url(CHECKOUT_CALLBACK_EXPIRED_URL)
        except ValueError as exc:
            raise CheckoutErroDefinitivo(str(exc))

        config = PLANOS[plano]

        # Primeira cobrança (informação não sensível).
        # Usa timezone.now() para estar alinhado com o uso de TIME_ZONE do Django.
        next_due_date = (
            timezone.now() + timedelta(days=1)
        ).strftime("%Y-%m-%d %H:%M:%S")

        # Nota: sem endDate, conforme regra comercial aprovada.
        data = {
            "billingTypes": [CHECKOUT_BILLING_TYPE_PERMITIDO],
            "chargeTypes": [CHECKOUT_CHARGE_TYPE_RECURRENT],
            "subscription": {
                "cycle": config["cycle"],
                "nextDueDate": next_due_date,
            },
            "callback": {
                "successUrl": success_url,
                "cancelUrl": cancel_url,
                "expiredUrl": expired_url,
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

        try:
            response = self.client.create_checkout(data)
        except Exception as exc:
            raise _classificar_erro_comunicacao(exc) from exc

        if not isinstance(response, dict):
            raise CheckoutErroAmbiguo("Resposta do Asaas inválida.")

        checkout_raw = response.get("checkout")

        # A API do Asaas pode retornar o objeto direto ou sob a chave
        # "checkout". Quando existe a chave "checkout", seu conteúdo deve
        # ser um dicionário.
        if checkout_raw is not None:
            if not isinstance(checkout_raw, dict):
                raise CheckoutErroAmbiguo("Estrutura de checkout inválida na resposta.")
            checkout = checkout_raw
        else:
            checkout = response

        if not isinstance(checkout, dict):
            raise CheckoutErroAmbiguo("Estrutura de checkout inválida na resposta.")

        checkout_id = checkout.get("id")
        if checkout_id is None:
            raise CheckoutErroAmbiguo("Resposta do Asaas sem checkout.id")

        # Normaliza o ID: remove espaços laterais e exige string não vazia.
        if not isinstance(checkout_id, str):
            raise CheckoutErroAmbiguo("checkout.id deve ser uma string.")
        checkout_id = checkout_id.strip()
        if not checkout_id:
            raise CheckoutErroAmbiguo("checkout.id não pode estar vazio.")

        # O link do checkout é construído a partir do ID retornado, conforme
        # documentação oficial do Asaas. O ID é codificado para a URL.
        # Não se exige que a resposta inclua o campo "link".
        checkout_link = "{}?id={}".format(
            CHECKOUT_SESSION_SHOW_URL, quote(checkout_id, safe="")
        )

        return {
            "id": checkout_id,
            "link": checkout_link,
            "status": checkout.get("status", "ACTIVE"),
        }
