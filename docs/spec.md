# Spec: Copiloto de incidentes e CI/CD

Versão inicial, de 10/12/2026.

## Visão

Um copiloto que, diante de uma falha de CI ou um alerta, investiga logs, commits e documentação, explica a causa provável com evidências e propõe um PR de correção para aprovação humana.

- **Usuário:** quem desenvolve e opera a aplicação monitorada.
- **Ambiente:** uma aplicação de demonstração com falhas provocadas.
- **Objetivo de portfólio:** demonstrar engenharia de IA em produção, com resultados medidos.

## Stack

Decisão: Python, FastAPI e LangGraph, rodando localmente no início.

Alternativas consideradas: Pydantic AI com Temporal (mais infraestrutura), TypeScript com Mastra (menor presença em produção) e Claude Agent SDK (descartado pela restrição de custo).

| Camada | Escolha |
| --- | --- |
| Dados e vetores | PostgreSQL com pgvector |
| Ferramentas do agente | Servidor MCP próprio |
| Observabilidade e evals | Langfuse (self-hosted) e OpenTelemetry |
| Entrega | Docker Compose e GitHub Actions |
| Aprovação humana | Revisão no próprio PR; interface web só se fizer falta |
| Fine-tuning | Python, modelo pequeno aberto |

## Custo zero com LLMs

As chamadas usam modelos gratuitos via OpenRouter, aceitando perda de qualidade. Sem compra de créditos, o limite é de 20 requisições por minuto e 50 por dia, e tentativas com erro também contam.

| Impacto | Decisão de projeto |
| --- | --- |
| 50 chamadas por dia | Gravar e reaproveitar respostas no desenvolvimento; limite de chamadas por incidente |
| Avaliação não cabe em um dia | Rodar em lotes, retomando de onde parou |
| Modelos gratuitos mudam ou saem do ar | Modelo definido por configuração, com fallback |
| Resultados precisam ser comparáveis | Fixar o modelo nos evals, sem o roteador aleatório de modelos gratuitos |
| Alguns provedores podem treinar com os prompts | Usar apenas dados sintéticos ou públicos com licença permissiva; nunca privados |
| Embeddings gastariam cota | Modelo de embeddings rodando localmente |
| FinOps sem fatura | Medir tokens e estimar quanto custaria em um modelo pago |

O limite de custo zero vale para as chamadas de LLM do próprio copiloto.

## Como testar

As falhas vêm de três fontes, em ordem:

| Etapa | Fonte | O que valida |
| --- | --- | --- |
| 1 | Aplicação pequena própria, em repositório público, com falhas plantadas | O fluxo completo, com causa raiz conhecida |
| 2 | CI builds repair, da JetBrains: falhas reais de GitHub Actions em Python | Desempenho em código que não foi escrito para o teste |
| 3 | OpenTelemetry Demo, com falhas ativadas por feature flags | Alertas, métricas e traces em uma aplicação rodando localmente |

## Escopo do MVP

Rascunho a refinar. Entra: uma falha de CI gera um diagnóstico, e um script confere se acertou. Fica para depois: multiagentes, alertas de produção, semantic cache e fine-tuning.

## Arquitetura da etapa 1

Proposta aguardando aprovação.

```
Repositório cobaia (GitHub Actions falha)
  → Receptor de webhook (evento via smee.io, assinatura validada)
  → Fila no Postgres (um registro por falha)
  → Grafo LangGraph:
      Preparar contexto (recorta o log e o diff, sem LLM)
      → Diagnosticar (modelo gratuito via OpenRouter)
      → Conferir evidências (os trechos citados existem? se não, tenta mais uma vez)
  → Diagnóstico salvo (com chamadas, tokens e tempo)
  → Script de avaliação (acertou categoria e arquivo?) ← Gabarito (um YAML por falha)
```

- **Webhook via smee.io:** o evento de CI com falha chega à máquina local por um intermediário, só para desenvolvimento. Como o GitHub não reenvia entregas que falharam, ao iniciar, o serviço consulta as falhas recentes e enfileira as que faltam.
- **Saída estruturada:** categoria, arquivo, linha, explicação, evidências e confiança.
- **Orçamento:** no máximo 3 chamadas de LLM por falha.
- **Modo offline:** logs salvos em disco permitem avaliar sem depender do GitHub.
- **Fora da etapa 1:** correção e PR, MCP, RAG, multiagentes e Langfuse.

## Avaliação

Proposta inicial: 20 a 30 falhas com causa raiz conhecida. Métricas: acerto do diagnóstico, custo e tempo por incidente.

## Segurança e governança

Proposta inicial: ferramentas somente leitura por padrão, aprovação humana antes do PR, mascaramento de segredos, trilha de auditoria e testes de prompt injection via logs.

## Decisões em aberto

- [x] Stack: Python, FastAPI e LangGraph.
- [x] Começar só localmente.
- [ ] Quais modelos gratuitos usar na triagem e no diagnóstico?
- [ ] Qual o prazo para o primeiro marco?
