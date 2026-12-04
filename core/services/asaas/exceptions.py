class AsaasError(Exception):
    """Erro base da integração com o Asaas."""


class AsaasAuthenticationError(AsaasError):
    """Erro de autenticação com a API do Asaas."""


class AsaasAPIError(AsaasError):
    """Erro retornado pela API do Asaas.

    Carrega o status_code HTTP quando disponível, para que camadas
    superiores possam distinguir erros definitivos (4xx) de ambíguos
    (5xx, timeout, falha de conexão).

    O campo response_text_sanitizado armazena apenas informações seguras
    (código HTTP, tipo e mensagem genérica), nunca o corpo completo da
    resposta que pode conter dados sensíveis.
    """

    def __init__(self, mensagem, status_code=None, response=None):
        super().__init__(mensagem)
        self.status_code = status_code
        self.response = response
        self.response_text_sanitizado = self._sanitizar_resposta(response)

    def _sanitizar_resposta(self, response):
        """Retorna uma representação segura da resposta HTTP para logs.

        Nunca inclui o corpo completo da resposta, que pode conter dados
        sensíveis (dados pessoais, tokens, etc.).
        """
        if response is None:
            return None

        partes = []

        # Código HTTP é sempre seguro.
        if hasattr(response, "status_code"):
            try:
                codigo = int(response.status_code)
            except (TypeError, ValueError):
                codigo = None

            if codigo is not None:
                partes.append("HTTP {}".format(codigo))

                # Tipo de erro baseado no código, sem expor detalhes do corpo.
                if 400 <= codigo < 500:
                    partes.append("erro_cliente")
                elif 500 <= codigo < 600:
                    partes.append("erro_servidor")
                else:
                    partes.append("codigo_{}".format(codigo))

        return " | ".join(partes) if partes else None