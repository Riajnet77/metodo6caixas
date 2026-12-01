# Acompanhamento manual de investimentos

## O que foi implementado

O menu **Investimentos** acompanha aplicações em Liberdade Financeira e Longo Prazo. Cada aplicação tem instituição, nome, saldo de fechamento inicial e data. Permite várias aplicações por caixa, arquivamento sem perder histórico e correção do saldo inicial.

O módulo não executa operações bancárias, não consulta cotações e não escolhe investimentos. Os saldos são informados pelo cliente conforme extrato, seguindo um critério consistente (por exemplo, valor líquido para resgate).

## Primeiro uso

1. Abra **Investimentos > Nova aplicação**. Informe o saldo de fechamento do dia anterior ao primeiro movimento que pretende cadastrar. Uma aplicação nova pode começar com zero; uma aplicação antiga começa pelo saldo real de seu extrato. Este valor já existente não representa renda nem aporte do mês.
2. Em **Lançamentos**, selecione a caixa, registre a destinação e responda se houve aplicação. Se sim, selecione a conta e confirme o valor aplicado, que pode ser menor que a destinação. O restante fica disponível na caixa.
3. Para aplicar uma reserva previamente registrada, use **Aplicar saldo disponível**. Não registre a mesma destinação outra vez. É possível reaplicar resgates que voltaram à caixa.
4. Em **Registrar resgate**, indique se o valor voltou para a caixa ou pagou uma despesa. A segunda opção já inclui a despesa no dashboard; não a lance novamente.
5. Use **Atualizar saldo** para registrar o total da aplicação ao final do dia, depois dos movimentos. Salvar outra vez a mesma data corrige a avaliação, sem criar um depósito.
6. No relatório, selecione as duas datas de fechamento. Para novembro, por exemplo, use 31/10 e 30/11. A falta de saldo em qualquer ponta é indicada; não é substituída por um valor calculado a partir de depósitos.
7. Consulte o gráfico e o histórico por aplicação. Os aportes vinculados são corrigidos/excluídos pelo lançamento de origem. Os demais movimentos e saldos podem ser corrigidos/excluídos na área de investimentos.

Movimentos e novos saldos devem ser posteriores ao fechamento inicial. Alterações que tornem o histórico ou a reserva da caixa negativos são rejeitadas integralmente. Se uma aplicação valorizou e o resgate excede o saldo acompanhado, registre antes um fechamento anterior ao resgate que comprove a atualização de valor.

## Contabilidade e desempenho

- Resultado = saldo final - saldo inicial - aportes + resgates.
- Aportes vinculados são armazenados no lançamento de origem. Editar/excluir o lançamento atualiza a única fonte do depósito, sem operações de sincronização duplicadas.
- Valores de investimentos são inteiros em centavos. Valores de lançamento com frações de centavo são rejeitados.
- Rentabilidade estimada: Dietz Modificado, sem anualização. Convenção diária: movimentos ocorrem ao final do dia; peso = dias entre o movimento e o fechamento final / dias do período.
- A janela de movimentos é `(data inicial, data final]`, pois os saldos são de fechamento. Uma conta iniciada no meio do período com saldo inicial zero pode ter saldo inicial virtual zero; importações com saldo positivo precisam de avaliação própria no início do período para o consolidado ser completo.
- Denominador nulo/negativo ou período de zero dias não gera percentual.
- O consolidado usa resultado total dividido pelo capital ponderado total; nunca a média simples dos percentuais das aplicações. Só aparece completo quando todas as contas pertinentes têm as avaliações necessárias.
- O gráfico apresenta os pontos de saldo informados, incluindo o efeito de aportes/resgates no patrimônio. Não representa rentabilidade nem saldo de mercado atualizado automaticamente.
- Saldo disponível da caixa = destinações registradas - aportes vinculados - aportes de reserva + resgates que retornaram à caixa. É um controle acumulado do aplicativo, não uma consulta de saldo bancário nem um total filtrado pelas datas do relatório.
- O dashboard separa despesas de destinações às duas caixas. Despesas pagas com resgate entram nos gastos totais, mas são cobertas por esse resgate e não descontam novamente a renda do mês. O painel explica essa diferença.

## Compatibilidade e implantação

A alteração acrescenta `investment_accounts`, `investment_movements`, `investment_snapshots` e uma pequena coleção técnica `investment_locks` (um documento por proprietário). Não remove registros antigos, não converte automaticamente lançamentos em aplicações e não muda compras, senhas ou webhooks.

As caixas possuem chaves estáveis. As seis configurações históricas sem chave são identificadas pela posição original das seis caixas, e as chaves são preservadas nos próximos salvamentos. Novos lançamentos guardam a chave para manter a classificação mesmo após renomear a caixa. Lançamentos antigos cujo nome já foi alterado sem histórico podem exigir revisão manual; não inferimos uma conta de investimento a partir do nome.

As gravações relacionadas usam transações MongoDB e um documento de serialização por usuário/empresa. Reenvios de criação usam identificadores de solicitação para não duplicar registros. Relatórios usam uma leitura transacional consistente. São necessários replica set e suporte a transações, como no Atlas; Mongo standalone não atende a essa execução.

Índices por proprietário e por aplicação vinculada são criados na inicialização. Não é necessário trocar o plano do MongoDB apenas para criar o módulo. O consumo de armazenamento atual deve ser acompanhado no Atlas.

Os seletores de ano são dinâmicos e o dashboard/listagem não truncam mais os cálculos aos primeiros 1.000 registros. O saldo negativo mantém o sinal.

## Verificação

- Backend: `python -m unittest discover -s backend/tests -v`.
- Integração opcional com réplica MongoDB **local**: `CAIXAS_TEST_MONGO_URL='mongodb://127.0.0.1:27020/?replicaSet=caixas-test' python -m unittest backend.tests.test_investments_mongo -v`.
- O teste de integração aceita somente endereço loopback, cria bancos com prefixo `caixas_integration_` e os remove ao terminar. Nunca aponta para produção.
- Frontend: `CI=true npm test -- --watchAll=false --runInBand` e `npm run build`.
- Homologação sugerida: saldo inicial 1.000 em 31/10, aporte 500 em 10/11, resgate 200 em 20/11, fechamento 1.400 em 30/11. Resultado: 100; Dietz estimado: 7,894736842%.
- Cobertura inclui reenvios, concorrência de resgates, alterações retroativas, saldo ausente, base nula, cálculo consolidado ponderado, renomeação, arquivamento, isolamento e mais de 1.000 lançamentos.

A verificação visual utiliza registros fictícios e não modifica dados de compradores. O teste final no Atlas e no domínio deve utilizar uma conta autorizada, sem substituir dados financeiros reais do cliente.
