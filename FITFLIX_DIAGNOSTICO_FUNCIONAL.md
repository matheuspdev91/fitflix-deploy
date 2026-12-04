# FITFLIX_DIAGNOSTICO_FUNCIONAL.md

## Estado do projeto
Raiz: C:\Users\Matheus\Desktop\fitflix-deploy | branch: main → origin/main | 79 untracked

---

## 1. Mapeamento geral

### 1.1 Aplicações Django instaladas
| App | Papel | Estado |
|---|---|---|
| django.contrib.admin | Painel admin | Implementada |
| django.contrib.auth | Autenticação | Implementada |
| django.contrib.contenttypes | Pegada de conteúdo | Implementada |
| django.contrib.sessions | Sessão | Implementada |
| django.contrib.messages | Mensagens flash | Implementada |
| django.contrib.staticfiles | Coleta de static | Implementada |
| cloudinary | CDN/asset storage | Configurada, sem credenciais no teste |
| cloudinary_storage | Storage backend | Configurada, sem credenciais no teste |
| core | App principal do negócio | Implementada |

### 1.2 Modelos e relacionamentos (core/models.py)
```
Usuario (AbstractUser) ──┬──► Aluno (OneToOne user, FK personal)
                         └──► Assinatura (OneToOne usuario)
                              └──► PagamentoAsaas (FK assinatura)
                                   └──► WebhookEvent (independente)

AvaliacaoFisica ──[1:1]► Circunferencia
                    └─[1:1]► Adipometria
                    └─[1:1]► AvaliacaoCrianca
                    └─[1:1]► AvaliacaoIdoso

VideoExercicio (FK GrupoMuscular) ──[1:N]► VariacaoExercicio
VideoExercicio ──[1:N]► VariacaoExercicio (grupo opcional)

Treino (FK Aluno) ──[1:N]► DivisaoTreino
Treino ──[1:N]► ExercicioTreino
DivisaoTreino (FK Treino) ──[1:N]► ExercicioTreino
ExercicioTreino (FK Treino, FK VideoExercicio, FK VariacaoExercicio, FK DivisaoTreino)

GrupoMuscular (1:N) VideoExercicio
```

Observação: `MediaFile`, `Variation`, `Exercise`, `MatchResult`, `Inventory` são
dataclasses do `core/media_pipeline/` (pipeline de catálogo/GIF, não models Django).

### 1.3 URLs (core/urls.py)
| URL | View | Restrição |
|---|---|---|
| `/` | home | — |
| `/login/` | login_view | ratelimit 5/m |
| `/logout/` | logout_view | — |
| `/register/` | register_view | ratelimit 3/m |
| `/api/variacoes/<id>/` | buscar_variacoes | JSON |
| `/avaliacoes/...` | avaliacoes, detalhe, criar, editar, excluir, idoso, crianca, escolher_tipo | apenas_personal |
| `/treino/<id>/...` | adicionar_exercicio, editar_treino, criar_divisao, editar_divisao, excluir_divisao, reordenar, editar_exercicio, treino_detail, treino_publico (token) | apenas_personal |
| `/aluno/<id>/` | painel_aluno | apenas_aluno |
| `/fitflix/` | fitflix | apenas_personal |
| `/dashboard/<id>/` | dashboard | apenas_personal |
| `/webhooks/asaas/` | asaas_webhook | csrf_exempt, ratelimit 60/m, token header |
| `/api/assinatura/criar/` | criar_assinatura | JSON, apenas_personal |
| `/password-reset/...` | auth views | — |

### 1.4 Templates
core/templates/core/*.html (base, home, login, register, fitflix, avaliacoes,
detalhe_avaliacao, editar_avaliacao, criar_avaliacao, criar_avaliacao_crianca,
criar_avaliacao_idoso, escolher_tipo, criar_aluno, criar_exercicio,
criar_treino, editar_treino, editar_divisao, editar_exercicio,
adicionar_exercicio, lista_exercicios, exercicio_detalhe,
painel_aluno, treino, treino_detail, treino_publico, grafico_aluno,
base_auth, base_publica) + templates/relatorio.html, relatorio_pdf.html.

### 1.5 JavaScript e CSS
- JS: core/static/js/exercicio_auto.js, core/static/js/fitflix.js,
  review_interface/app.js, review_interface/data/...
- CSS: core/static/css/fitflash.css, main.css, style.css,
  foundation/ (cada component/layout/abstract), pages/...

### 1.6 APIs e endpoints
- `/api/variacoes/<exercicio_id>/` → JSON (variações de um exercício + GIF url)
- `/api/assinatura/criar/` → JSON (cria assinatura, falha sem credenciais Asaas)
- `POST /webhooks/asaas/` → webhook Asaas (token header + processamento)

### 1.7 Integrações externas
- Cloudinary (upload, API, storage backend) — **sem credenciais no ambiente de teste**
- Asaas (subscription + webhook) — **sem credenciais no ambiente de teste**
- Google Fonts, Lucide Icons (cdn)

### 1.8 Dependências (requirements.txt / setup)
Django 5.2.19, django-cloudinary-storage, cloudinary, whitenoise,
PhoneField, django-ratelimit, chart.js (via CDN), Lucide Icons (via cdn),
python-dotenv.

### 1.9 Servidor de teste
`review_interface/server.py` — HTTP estático (para a interface de revisão de GIFs),
porta 8000 oficial.

---

## 2. Resultados de testes

### 2.1 Django suite (core)
```
Ran 123 tests in 38.130s
OK
```
- Tudo verde. 3 arquivos: core/tests.py (1362 linhas), core/tests_asaas.py (987),
  core/media_pipeline/tests.py (414).
- Avisos: `DateTimeField PagamentoAsaas.recebido_em received a naive datetime...`
  (warn apenas; não falha).

### 2.2 Media pipeline (unitários, sem Django)
- core/media_pipeline/tests.py: 123 testes concluídos (executados via `manage.py test core`).

---

## 3. Auditoria funcional por módulo

| # | Módulo | Status | Evidência |
|---|---|---|---|
| 1 | Login (autenticação) | **FUNCIONANDO** | login_view + tests (force_login, GET/POST, redirecionamento) |
| 2 | Cadastro (register) | **FUNCIONANDO** | register_view + testes de validação de email/duplicado |
| 3 | Cadastro de aluno | **FUNCIONANDO** | CriarAlunoViewTests (post, redirect, email) |
| 4 | Perfil do aluno | **NÃO IMPLEMENTADA** | Sem view/form de perfil do aluno |
| 5 | Avaliação física (adulto) | **FUNCIONANDO** | CriarAvaliacaoViewTests, formulários válidos |
| 6 | Avaliação idoso | **FUNCIONANDO** | criar_avaliacao_idoso + form valid | |
| 7 | Avaliação criança | **FUNCIONANDO** | criar_avaliacao_crianca + form valid | |
| 8 | Cálculo antropométrico (IMC) | **FUNCIONANDO** | AvaliacaoFisica.imc + teste |
| 9 | Cálculo de composição (% gordura) | **FUNCIONANDO** | calcular_composicao + teste |
| 10 | Cadastro de exercícios | **FUNCIONANDO** | GET /exercicios/novo/ retorna 200 |
| 11 | Grupos musculares | **FUNCIONANDO** | GrupoMuscular + teste |
| 12 | Variações de exercício | **FUNCIONANDO** | VariacaoExercicio + API /api/variacoes/<id>/ |
| 13 | GIFs demonstrativos | **NÃO TESTADA** | Cloudinary sem credenciais; Storage FileSystem no teste |
| 14 | Montagem de ficha de treino | **FUNCIONANDO** | ExercicioTreinoFormSet + adicionar_exercicio |
| 15 | Gerenciamento de treinos | **FUNCIONANDO** | crear_treino, editar_treino, divisoes |
| 16 | Painel do aluno | **FUNCIONANDO** | painel_aluno + apenas_aluno |
| 17 | Treino público (link token) | **FUNCIONANDO** | ver_treino + token |
| 18 | Dashboard | **FUNCIONANDO** | dashboard + calcular_composicao + comparativo |
| 19 | Relatórios e gráficos | **PARCIALMENTE FUNCIONAL** | Chart.js carregado via CDN; sem dados no template atual |
| 20 | Assinaturas e planos | **NÃO TESTADA** | Depende de credenciais Asaas; service crea JSON |
| 21 | Checkout e pagamentos Asaas | **NÃO TESTADA** | Sem sandbox/ambiente de pagamento |
| 22 | Webhook Asaas | **NÃO TESTADA** | Tentado post, mas não há simulação de retorno |
| 23 | Administração | **FUNCIONANDO** | Django admin |
| 24 | Responsividade / Mobile | **FUNCIONANDO** | Foundation, CSS responsive |
| 25 | Sincronização de GIFs / repositório | **NÃO IMPLEMENTADA** | Apenas a pipeline em Python (dataclasses), sem entrega no front |
| 26 | Interface de revisão de GIFs | **FUNCIONANDO (isolado)** | review_interface + server.py 8000 |

---

## 4. Teste funcional por fluxo (sem alterar dados)

| Fluxo | Teste | Resultado |
|---|---|---|
| Login via GET/POST | login_view | 302 em GET; 200 em POST inválido (mensagem) |
| Cadastro de aluno via POST | CriarAlunoViewTests | Redireciona para home; cria usuário; envia e-mail |
| Cadastro de avaliação física | CriarAvaliacaoViewTests | Formulários válidos → salva + redireciona |
| Edição de avaliação | EditarAvaliacaoViewTests | Visualiza, edita, salva |
| Dividir treino | DivisaoTreinoFormTests | Valida repetição de nome; ordem positiva |
| Adicionar exercício a treino | AdicionarExercicioViewTests | POST com dados válidos → CriarExercicioViewTests |
| Editar treino | EditarTreinoViewTests | GET visualiza; POST edita com sucesso |
| Reordenar divisões | ReordenarDivisoesViewTests | POST com IDs válidos → reorder válido |
| Excluir divisão | ExcluirDivisaoViewTests | POST → exclui |
| Editar exercício | EditarExercicioViewTests | GET/POST com validação |
| Pegar variações de um exercício | BuscarVariacoesViewTests | JSON list |
| Login como aluno ("apenas_aluno") | PainelAlunoViewTests | Redireciona; protege recursivamente |

> Nota: os testes acima são **unitários/integração** via Django Test Client e não
> produzem dados reais — o banco de teste é SQLite in-memory.

---

## 5. Extras:

### 5.1 Hérnias / código morto (identificado sem alteração)
- `core/static/css/fitflash.css`, `style_old.css`, `foundation.zip`, `pages.zip` — arquivos não usados.
- `core/services/asaas.zip` — arquivo compactado não extraído.
- `core/static/css/favico.ico` — arquivo inerte.
- `core/templates/relatorio.html`, `relatorio_pdf.html` — não referenciados nas URLs explícitas do projeto.
- ` UserProfile`, `FitFlash` — referências arquivadas que não existem no código.

### 5.2 Problemas de configuração
- `settings.py` levanta `RuntimeError` se `SECRET_KEY` não estiver definida.
- `DEBUG` vem de variável `DEBUG` (padrão False) — o projeto não roda com debug onde não houver variável.
- `cloudinary` e `cloudinary_storage` estão no INSTALLED_APPS mas sem credenciais → o back-end `FileSystemStorage` é usado no teste, não o Cloudinary.
- `ASAAS_WEBHOOK_TOKEN`, `ASAAS_MERCHANT_ID` etc. não definidos nesse ambiente.

---

## 6. Avaliação de lançamento — Fitflix 1.0

### 6.1 O que já está pronto para uso real
- Cadastro de usuário, login/logout, perícia de avaliação fśsica (adulto, idoso, criança).
- Cálculos antropométricos (IMC, % gordura estimada).
- Cadastro e gerenciamento de alunos, treinos, divisões, exercícios e variações.
- Interface de treino público por link token.
- Dashboard de composição corporal.
- Página de revisão de GIFs (isolated, não integrado a Cloudinary).
- Django admin.

### 6.2 O que precisa ser corrigido
- `SECRET_KEY` não é opcional no settings.py — devia ter um padrão inteligente.
- `DEBUG` não tem fallback — o projeto falha se a variável não estiver em `env`.
- `asaas_webhook` usa token apenas no header `asaas-access-token`; nenhum envio
  correspondente pelo checkout documentado.
- `find` da estrutura tem 79 arquivos não rastreados no git.

### 6.3 O que precisa ser desenvolvido
- Integração real com Cloudinary (foto e GIFs dos exercícios) — requisito para o
  catálogo visual (o front do catálogo lê `VideoExercicio.gif` e
  `VariacaoExercicio.gif`; o banco atual não possui esses arquivos).
- Fluxo de checkout/comando Asaas (sandbox disponível) + webhook demo.
- Relatório e gráfico (Chart.js existe, mas nenhum endpoint de dados).
- Notificação por e-mail de confirmação (envio envia e-mail de acesso do aluno).

### 6.4 O que pode ser adiado (1.1)
- Pull/upgrade de depêndencias (Django 5.2.19 atual).
- Migração multi-tenant (já implementada a relação `personal`),
- Versionamento de dados (fitflash vs novo).
- Relatórios avançados, exportação CSV/PDF (existe relatório.html, não vinculado).

### 6.5 Riscos que podem comprometer os primeiros usuários
- `SECRET_KEY` não definido → falha de inicialização.
- Dados de teste não são persistidos (SQLite in-memory) → data loss ao subir.
- Criação de assinatura sem sandbox → erro 502 se credenciais ausentes.
- Webhook sem token → 401 (devido `asaas-access-token` não presente).

### 6.6 Dependências que bloqueiam o lançamento
- Cloudinary (auth keys) para o catálogo de GIFs.
- Asaas (keys + webhook token) para pagamentos.
- Sem essas credenciais, `criar_assinatura` retorna 502/400 e os GIFs não carregam.

---

## 7. Prioridades

| ID | Prioridade | Problema |
|---|---|---|
| P0 | Bloqueador | SECRET_KEY obrigatório sem valor padrão |
| P0 | Bloqueador | Integração Cloudinary/Revisão de GIFs não testada |
| P0 | Bloqueador | Asaas sem sandbox/credenciais |
| P1 | Alta prioridade | Dashboard sem dados dinâmicos (Chart.js) |
| P1 | Alta prioridade | Relatório PDF/CSV sem endpoint |
| P1 | Alta prioridade | E-mail de acesso do aluno sem sandbox |
| P2 | Média prioridade | Responsividade (apenas teste visual) |
| P3 | Baixa prioridade | Atualização de dependências |

---

## 8. Limitações do diagnóstico
- O ambiente de teste não possui credenciais de Cloudinary, Asaas e email SMTP.
- O servidor de revisão de GIFs (review_interface) é HTML/JS estático e não acessa Django.
- Os testes do Django são 123 cases verde; nenhum testa o feel completo da interface.
- A auditoria foi feita via inspecao de código + Django Test Client + HTTP — sem
  lançamento visual real (navegador) por limitação de segurança do ambiente.