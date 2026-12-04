# FITFLIX_PLANO_LANCAMENTO_1_0.md

# Plano de Lançamento — Fitflix 1.0

**Data:** 2026-11-24
**Fase:** Diagnóstico concluído -> Execução

---

## 1. Estado atual (resumo executivo)

- **123 testes Django passam** (OK) — o núcleo de negócio é coberto por testes unitários/integração via Django Test Client.
- O fluxo de **cadastro, login, avaliação física, dashboard, gerenciamento de treino e assinatura** está funcional.
- Há **gap críticos (P0)**: treino público não implementado, admin não vinculado, relatórios não implementados.
- Interpretabilidade: a aplicação é uma SPA? **Não.** É um template + Django. Sem SPA, toda informação visual é renderizada no server.

### Síntese (prioridades de barramento para o lançamento)

| Prioridade | Problema | Justificativa |
|---|---|---|
| **P0** | `ver_treino` (treino público) não implementada | O fluxo de compartilhamento público do treino é um requisito central e não existe. |
| **P0** | Admin não vinculado | Sem painel de admin, o personal não consegue gerenciar dados sem código. |
| **P0** | Relatórios e gráficos não implementados | Produto promete "relatórios", mas não há view/entidade para isso. |
| **P1** | Segurança de endpoints REST (CSRF/autenticação) | `/api/assinatura/criar/`, `/api/variacoes/<id>/` não protegem CSRF/autenticação. |
| **P1** | Consolidar `Exercicio` vs `VideoExercicio` | Duplicidade de modelo; risco de dados não sincronizados. |
| **P1** | Visualização de exercícios (GIFs) depende de pipeline não testada | O front lê `VideoExercicio.gif`/`VariacaoExercicio.gif`; sem integração completa, GIFs não carregam. |
| **P2** | Dashboard analytics (gráficos) | Melhoria importante, não bloqueia 1.0. |
| **P2** | Mobile/responsividade | Melhoria de UX; não bloqueia 1.0. |
| **P3** | Manutenção de pipeline de mídia | Infraestrutura, não bloqueia a release. |

---

## 2. Tarefas priorizadas

### Fase 0 — Garantias de inicialização (antes de qualquer outro trabalho)

| Ordem | Tarefa | Arquivos | Dependência | Critério objetivo |
|---|---|---|---|---|
| F0.1 | Garantir que `SECRET_KEY` tem fallback seguro em `settings.py` (ou documentar que o perfil de deploy define) | `projeto/settings.py` | — | `manage.py runserver` inicia sem `RuntimeError`. |
| F0.2 | Confirmar `test_settings` define `SECRET_KEY` e `STORAGES` (já existe) | `projeto/test_settings.py` | F0.1 | `manage.py test` passa. |

### Fase 1 — Correções obrigatórias (P0)

| Ordem | Tarefa | Arquivos | Dependência | Critério objetivo |
|---|---|---|---|---|
| 1.1 | **Implementar `ver_treino`** (treino público) | `core/views.py`, `core/templates/core/treino_publico.html` | Model `Treino` | Rota `/treino/<uuid:token>/` renderiza treino; teste HTTP 200. |
| 1.2 | **Vincular Admin** | `core/admin.py` | models | `python manage.py shell` registra `Usuario`, `Aluno`, `AvaliacaoFisica`, etc; acesso via `/admin/`. |
| 1.3 | **Criar entidade de relatórios** | `core/views.py`, `core/templates/core/relatorio.html`, `relatorio_pdf.html` | dashboard | View retorna relatório (HTML + opcional PDF); teste HTTP 200. |
| 1.4 | **Unificar modelo de exercício** | `VideoExercicio`, `Exercicio`, `VariacaoExercicio`, `media_pipeline` | media pipeline | Verificar sincronia; testes de conversão. |
| 1.5 | **Proteger endpoints REST** | `core/views.py` | — | Autenticação + permissão em `/api/assinatura/criar/` e `/api/variacoes/<id>/`. |

### Fase 2 — Execução do lançamento 1.0

| Ordem | Tarefa | Arquivos | Dependência | Critério objetivo |
|---|---|---|---|---|
| 2.1 | Consolidar catálogo de exercícios/GIFs | `VideoExercicio`, `VariacaoExercicio`, `media_pipeline` | 1.4 | GIFs carregam e são listados; teste integrado. |
| 2.2 | Dashboard analytics (gráficos) | `core/templates/core/dashboard.html`, `core/static/js`, views | 1.1, 1.3 | Gráfico renderiza dados; teste visual. |
| 2.3 | Mobile/responsividade | `core/static/css/*`, `base.html` | — | Teste visual em telas pequenas. |
| 2.4 | Validar testes + integração | `core/tests.py`, `core/tests_asaas.py` | — | Re-run da suite; cobertura mínima. |

### Fase 3 — 1.1 (para próximas correções)

| Ordem | Tarefa | Arquivos | Dependência | Critério objetivo |
|---|---|---|---|---|
| 3.1 | Relatórios avançados (CSV/PDF export) | `core/views.py`, `relatorio.html`, `relatorio_pdf.html` | 1.3 | Exportação disponível. |
| 3.2 | E-mail de acesso do aluno | `core/email_service.py` | — | Sandbox teste com e-mail. |
| 3.3 | Migração multi-tenant | `core/models.py` | — | Relacionamento `personal` consolidado. |
| 3.4 | Versionamento de dados | `core/` | — | Desempenho. |

---

## 3. Critérios objetivos de conclusão (checklist)

- [ ] `python3 manage.py test core` continuamente **OK** (123+ tests).
- [ ] `ver_treino` implementada e testada via HTTP.
- [ ] Admin vinculado e acessível.
- [ ] Relatório e gráfico implementados e testados.
- [ ] Endpoints REST protegidos.
- [ ] Catálogo de exercícios/GIFs funcional.
- [ ] Mobile: teste visual em telas de <= 375px.
- [ ] **Nenhum bug reproduzível** no fluxo crítico (login, cadastro de aluno, avaliação, treino, assinatura, webhook).
- [ ] Sem alteração de dados de produção.

---

## 4. Riscos identificados

| Risco | Probabilidade | Impacto | Mitigação |
|---|---|---|---|
| `SECRET_KEY` não definido | Média | Alto | F0.1 (fallback seguro). |
| Cloudinary sem credenciais | Alta | Alto | Integracão via sandbox; fallback local. |
| Asaas sem sandbox | Alta | Alto | Sandbox + webhook demo. |
| Treino público não implementado | Alta | Alto | Fase 1.1. |
| Admin não vinculado | Média | Alto | Fase 1.2. |
| Webhook Asaas sem token | Baixa | Médio | Fase 2.4. |

---

## 5. Ordem de execução recomendada

1. F0.1 / F0.2 (garantias de inicialização)
2. 1.1 / 1.2 / 1.3 (correções P0)
3. 1.4 / 1.5 (estrutura e segurança)
4. 2.1 / 2.2 / 2.3 (execução 1.0)
5. 2.4 (validação)
6. 3.1 / 3.2 / 3.3 / 3.4 (1.1)

---

## 6. Dependências externas

- **Cloudinary**: chaves de API para upload de mídia (GIFs, imagens de exercício).
- **Asaas**: chave do merchant, webhook token, credenciais de sandbox.
- **Email SMTP**: para e-mail de acesso do aluno (envio de acesso).
- **Celery/Redis** (opcional): para processamento assíncrono de pipeline de mídia (payload pesado).

---

*Gerado no contexto da missão de diagnóstico funcional — sem alterações ao código, banco ou infraestrutura.*
