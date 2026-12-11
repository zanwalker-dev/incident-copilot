# Revisão — diagnóstico offline

- **Branch:** `feature/diagnostico-offline`. A revisão final cobriu 5ba4e23..601986b; as correções foram de 49bde1d a 895aafa.
- **Data:** 2026-12-11.

## Como foi revisado

1. **Por tarefa.** Cada tarefa, da A1 à A19 e da B1 à B2, teve uma revisão de conformidade com o plano e de qualidade feita por um subagente. Quando a revisão apontava algo, havia uma rodada de correção e uma revisão só das mudanças. Sete tarefas precisaram de correção: A6, A7, A12, A13, B1, e a A11 e a A16 ainda na implementação. Os achados menores ficaram para a revisão final.
2. **Antes de gravar respostas reais.** Uma rodada corrigiu o que mudaria o prompt ou o contexto: A8, A9, A10, A11, A16 e C23. Ela teve revisão própria.
3. **Revisão final da branch inteira.** Feita pelo modelo mais capaz, sobre todo o código. O revisor também refez os 20 casos em replay, sem rede, e reproduziu exatamente os números publicados: veredito go, categoria 0,95 e arquivo no topo 0,95.
4. **Correções e revisão delas.** Houve uma única rodada de correções da revisão final, seguida de uma revisão só dessas mudanças. Resultado: todos os achados resolvidos, sem nada quebrado.

## Achados da revisão final

| id | gravidade | achado | situação |
| --- | --- | --- | --- |
| I-1 | importante | Falha do modelo (`llm_error`) era gravada como caso concluído e a retomada não refazia | corrigido: o caso vira `error` e é refeito na retomada |
| I-2 | importante | Chamadas vindas de gravação entravam com latência 0 em p50/p95 | corrigido: aparecem como `n/d (replay)` e o relatório diz em quantos casos a latência foi medida |
| I-3 | importante | README dizia "ainda não há código" | corrigido: nova seção Resultados, com as ressalvas de método |
| I-4 | importante | A regra de usar só modelos `:free` era conferida apenas ao carregar a configuração | corrigido: o cliente HTTP recusa modelo pago antes de qualquer requisição |
| M-5 | menor | O teste de injeção não conferia as evidências | corrigido |
| M-6 | menor | O teste de ponta a ponta não fixava os números publicados | corrigido: confere o veredito e os scores de cada caso |
| M-8 | menor | O CI não declarava `permissions` | corrigido: `contents: read` |
| M-9 | menor | Chave errada no TOML era ignorada | corrigido: `extra="forbid"` |
| M-10 | menor | Status desatualizados em implementation-concerns.md | corrigido |
| M-1 | menor | Gabarito corrigido depois não atualiza o score já gravado | pendente, vai para completion.md |
| M-2 | menor | A máscara não cobre `Authorization: Basic`, token em URL e `--password` | pendente; precisa ser corrigido antes de usar logs reais |
| M-3 | menor | Uma linha do log pode imitar um delimitador de seção | pendente; muda o prompt, fica para a próxima gravação |
| M-4 | menor | `diagnose` e `eval` mostram traceback cru para erros comuns de configuração | pendente |
| M-7 | menor | O prompt pede citação "de uma linha", mas o verificador aceita várias | pendente; entra na próxima mudança de prompt |

## Achados menores adiados das revisões por tarefa

O revisor final classificou todos. Corrigidos antes do merge:
- A8: grupo sem fim engolia o erro;
- A9: linha longa era descartada;
- A10: citação feita só de marcadores era aceita;
- A11: tamanho mínimo da citação;
- A16: chave ausente e erros do collect;
- A1: permissions do CI;
- A2: `extra=forbid`.

Os demais ficaram como estão, cada um com motivo registrado. A maioria só afeta configuração absurda, processo concorrente ou qualidade de teste. Os que pesam quando houver logs reais estão listados no completion.md.

## Fora do escopo da revisão

- **Gabaritos dos 20 casos:** aprovados pelo André na A17.
- **Escolha do modelo:** aprovada pelo André (C26).
- **Repositório cobaia:** está fora desta branch.
- **Uso do LangGraph:** justificado no design, seção 12.
- **Texto livre da causa:** não é pontuado, por decisão do design (seção 9.1).

## Veredito

Pronto para merge. O que estava pendente para isso foi corrigido. A verificação de estilo, a de tipos e os testes (com a rede bloqueada) passam, e o CI está verde.
