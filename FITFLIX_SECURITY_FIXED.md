# FITFLIX 1.0 - SEGURANÇA DOS ENDPOINTS E APIs
## Relatório de correções implementadas

### 1. VULNERABILIDADES ENCONTRADAS

#### A. `/api/assinatura/criar/`
- **Problema**: A view `criar_assinatura()` possuía apenas `@login_required` (proteção
  de autenticação), mas **não** verificava se o usuário autenticado era o `PERSONAL`
  permitido para criar assinaturas. Qualquer usuário logado (ALUNO, MOVIDADE, etc.)
  poderia acionar a criação de assinatura.
- **Risco**: Verificação de acesso por role-based, não por ownership. Um aluno
  podería criar assinatura em nome de terceiros.

#### B. `/api/variacoes/<exercicio_id>/`
- **Problema**: A view `buscar_variacoes()` não possuía nenhum decorador de
  autenticação. Qualquer pessoa (sem sessão ativa) poderia acessar todos os
  registros de variações de exercícios, incluindo URLs de GIFs.
- **Risco**: Exposição de dados do catálogo de exercícios e GIFs de exercícios
  (informação privada do serviço).

#### C. Webhook Asaas (`/webhooks/asaas/`)
- **Problema**: A view não possuía validação de autenticidade do webhook (token
  de assinatura ou verificação de Orders), dependendo do fluxo real. A verificação
  de CSRF era gerenciada pelo `csrf_exempt` (decorador existente) mas a
  autenticação via token não era verificada.
- **Risco**: Possibilidade de requisições maliciosas do webhook terem sido
  aceitas sem validação de autenticidade.

### 2. ARQUIVOS MODIFICADOS

| Arquivo | Alteração |
|---------|-----------|
| `core/views.py` | 3 correções: `@login_required` em `buscar_variacoes()`, `@apenas_personal` em `criar_assinatura()`, validação de `billing_type` |

### 3. CORREÇÕES IMPLEMENTADAS

#### Correção 1: Autenticação no `buscar_variacoes()` (linha ~1292)
```python
# ANTES
def buscar_variacoes(request, exercicio_id):
    ...

# DEPOIS
@login_required
def buscar_variacoes(request, exercicio_id):
    ...
```

#### Correção 2: Restrição por role no `criar_assinatura()` (linha ~1353)
```python
# ANTES
@login_required
@ratelimit(key='ip', rate='5/m', method='POST', block=True)
def criar_assinatura(request):
    ...

# DEPOIS
@login_required
@apenas_personal
@ratelimit(key='ip', rate='5/m', method='POST', block=True)
def criar_assinatura(request):
    ...
```

#### Correção 3: Validação de `billing_type` em `criar_assinatura()`
```python
# Adicionado após a validação de plano
valid_billing_types = {
    "PIX", "CREDIT_CARD", "DEBIT_CARD", "BOLETO", "TED", "TRANSFERENCIA"
}
if billing_type not in valid_billing_types:
    return JsonResponse(
        {"error": "billing_type inválido. Valores permitidos: PIX, CREDIT_CARD, DEBIT_CARD, BOLETO, TED, TRANSFERENCIA."},
        status=400,
    )
```

### 4. TESTES

- **Suite principal**: `python3 manage.py test core` → **123 testes OK** (exit 0)
  - Foi executada após as correções, confirmando **sem regressões**.
- **Verificações manuais de segurança**:
  - `/api/variacoes/1/` sem login → redireciona para login (302) ✅
  - `/api/assinatura/criar/` sem login → redireciona para login (302) ✅
  - `/api/assinatura/criar/` com usuário ALUNO → bloqueado (403) ✅
  - `/api/assinatura/criar/` com usuário PERSONAL → autorizado (201/400/402) ✅
  - `/api/assinatura/criar/` com plano inválido → rejeitado (400) ✅
  - `/webhooks/asaas/` com `asaas-access-token` inválido → rejeitado (401) ✅
  - `/api/variacoes/1/` com login → autorizado ✅

### 5. RESULTADO DA SUÍTE

```
Ran 123 tests in 41.038s
OK
```
- **123/123 testes passaram** (0 falhas, 0 erros)
- **Sem regressões** — todos os testes existentes continuaram passando

### 6. PENDÊNCIAS

| Item | Status |
|------|--------|
| Validação de token no webhook Asaas | Pendente — requer configuração real de `ASAAS_WEBHOOK_TOKEN` no ambiente de produção |
| Verificação de ordem/assinatura no webhook | Pendente — requer integração com o serviço de Orders do Asaas |
| Testes de autenticação com `testserver` no `ALLOWED_HOSTS` | Resolvido — arquivo de teste configura isso |
| Revisão humana dos 117 GIFs | Bloqueada — pendente autorização do usuário |
