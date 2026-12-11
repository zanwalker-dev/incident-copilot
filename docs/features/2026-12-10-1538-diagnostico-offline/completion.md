# Conclusão — diagnóstico offline

- **Branch:** `feature/diagnostico-offline`, integrada à `main` por merge local em 2026-12-11.
- **Repositório cobaia:** `incident-copilot-sandbox`, com a `main` verde e 20 branches `fail/*`.

## O que foi entregue

- **Pipeline offline de diagnóstico de falhas de CI:**
  - configuração que só aceita modelos `:free`;
  - cliente OpenRouter com os modos replay, record e live, com gravações e limite diário;
  - montagem do contexto: máscara de segredos, redução do log, anotação do diff e orçamento de tokens;
  - grafo LangGraph com no máximo 3 chamadas por falha, reparo de JSON e verificação literal das evidências.
- **Avaliação:**
  - execução retomável, com hash da configuração;
  - pontuação contra o gabarito;
  - relatório em PT-BR com veredito go/no-go.
- **CLI:** `collect`, `plant-secrets`, `diagnose` e `eval`.
- **Dataset:** 20 falhas reais coletadas do repositório cobaia, cobrindo 7 categorias, com gabaritos aprovados, 3 segredos falsos plantados e 1 caso de injeção de prompt.
- **Gravações reais:** as respostas de `meta/muse-ember-1.1:free` estão no git. Os testes de ponta a ponta refazem a avaliação inteira sem rede.

## Métricas

| Métrica | Valor |
| --- | --- |
| Veredito | **go** (limiares: categoria ≥ 70%, arquivo no topo ≥ 60%) |
| Acerto de categoria | 95% (19/20; o f007 saiu como `type_error`) |
| Arquivo certo no topo | 95% (19/20; no f015 o modelo pôs primeiro o chamador) |
| Algum arquivo certo / linha próxima / evidência válida | 100% / 100% / 100% |
| Chamadas por falha | 1 em todos os 20 casos |
| Latência p50 / p95 | 5952 ms / 10235 ms (medida em 19 de 20 casos) |
| Custo estimado se fosse um modelo pago (Claude Sonnet 4.5) | ~US$ 0,64 pelos 20 casos |
| Cota gasta | 34 chamadas em 2026-12-11: 15 na seleção do modelo e 19 na rodada completa |
| Testes | 225, todos passando, com a rede bloqueada |
| Código | ~2.160 linhas em `src/` e ~2.390 em `tests/` |

Relatório: `reports/c4ff8232f58b-meta_muse-ember-1.1_free/report.md`.

## Ressalvas de método

- **Os números mostram viabilidade em falhas sintéticas, não acurácia geral.** O dataset é pequeno e foi plantado pelo autor. Cada falha tem uma mudança só, e o diff vai junto no contexto, o que facilita achar o arquivo.
- **Seleção no próprio conjunto de teste.** O modelo e o `max_tokens` foram escolhidos usando 3 dos 20 casos (f001, f011 e f015). A resposta final do f001 é a mesma gravada na seleção.
- **Incerteza.** Com n=20, a margem é de cerca de 10 pontos percentuais para mais ou para menos.
- **Latência.** Vem de uma única rodada em modo record.
- **Dataset com mais de um teste quebrando.** No f004 a edição do teste é artificial e outros 5 testes também falham; no f005, 2 testes falham.

## Desvios em relação ao plano

- **A rodada completa coube num dia.** O plano previa 2 dias ou mais, mas cada caso resolveu com 1 chamada.
- **Schema e teto de tokens.** O schema virou compatível com o modo strict, e o prompt subiu para v3. O `max_tokens` passou de 1500 para 4000, porque o modelo raciocina antes de responder (C26).
- **Limite diário.** A conta passou a ter créditos, e o limite diário foi de 50 para 1000 (C27). Os créditos não são usados.
- **Correções extras.** Houve uma rodada de correções antes de gravar respostas reais (A8 a A11, A16 e C23), além da rodada da revisão final.

## Pendências

Precisam ser feitas antes da feature com logs reais:
- **M-2:** a máscara de segredos não cobre `Authorization: Basic`, token em URL (`https://tok@host`), `--password` e aspas escapadas.
- **M-3:** uma linha do log pode imitar o delimitador de seção. A correção muda o prompt, então exige nova gravação.
- **M-1:** um gabarito corrigido ou um log recoletado não atualiza o score já gravado. A correção é pontuar de novo ao gerar o relatório.

Ergonomia e qualidade:
- **M-4:** `diagnose` e `eval` mostram traceback para erros comuns de configuração, como pasta de casos ausente, `results.json` corrompido, limite diário atingido e 429.
- **M-7:** o prompt pede citação "de uma linha", mas o verificador aceita várias. Alinhar na próxima mudança de prompt.
- **Linha longa no log:** é cortada pelo início. Rever se logs reais trouxerem erro no fim de uma linha longa.
- **Saída antecipada de grupo:** uma palavra como "Error:" faz o grupo de setup terminar antes da hora.
- **Achados menores das revisões por tarefa**, classificados em `review.md`:
  - limite diário perde a janela de um minuto na virada do dia UTC;
  - não há trava entre processos;
  - `normalize_path` não trata alguns casos de borda;
  - `_cell` não escapa markdown;
  - a versão está duplicada entre `pyproject` e `__init__`.

## Próximos passos sugeridos

Experimentos medidos contra esta linha de base, nos mesmos 20 casos, uma variação por vez:
1. Busca de falhas parecidas com embeddings locais, como mais um nó do grafo.
2. Roteador por categoria com prompts especializados.

Além disso, o dataset precisa crescer, com falhas mais difíceis: várias mudanças por falha e causa longe do diff.
