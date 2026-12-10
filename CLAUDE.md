# Incident Copilot

Copiloto de incidentes e CI/CD. A especificação está em `docs/spec.md`; leia antes de propor ou implementar qualquer funcionalidade.

## Idioma

Código em inglês (nomes de variáveis, funções, módulos). Comentários, docs, mensagens de commit e artefatos de feature em PT-BR.

## Restrições do projeto

- Custo zero com LLMs: o copiloto usa apenas modelos gratuitos via OpenRouter (20 req/min, 50 req/dia, erros contam). Nunca adicionar dependência de API paga.
- Modelo sempre definido por configuração, com fallback.
- Usar apenas código e logs sintéticos nos prompts.
- Embeddings rodam localmente.

## Processo de desenvolvimento (Superpowers)

Este projeto substitui os caminhos padrão do Superpowers. Cada funcionalidade guarda seus artefatos em uma pasta própria:

```
docs/features/AAAA-MM-DD-HHMM-<slug>/
  design.md                  # Problema, decisões e alternativas (antes do plano)
  plan.md                    # Tarefas e critérios de aceite (antes do código)
  implementation-concerns.md # Riscos, desvios e dúvidas (durante a implementação)
  review.md                  # Achados da revisão e o que foi corrigido (depois da implementação)
  completion.md              # O que foi entregue, métricas e pendências (no fechamento)
  state.yaml                 # Fase atual e status (sobrescrito a cada mudança)
  history.yaml               # Eventos com data e hora (só recebe novas entradas)
```

- Designs e planos vão nessa pasta, não em `docs/superpowers/` nem em outro caminho padrão.
- `history.yaml` é append-only: nunca editar ou remover entradas existentes.

## Git

- Branches: `feature/*`, `fix/*`, `chore/*`
- Commits no padrão Conventional Commits: `feat`, `fix`, `docs`, `refactor`, `test`, `chore`
