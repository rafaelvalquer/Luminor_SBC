# Identidade NG exclusiva do contexto B2B

Estado: proposta em revisão. A candidata ainda exige implementação e homologação.

## Contexto e evidências

O par OpenSIPS 3.6.10 e RTPengine 12.5.1.31 do bundle W2 usa uma chave B2B no Call-ID do controle NG. O cenário P7 em VM confirmou divergência entre a porta SDP da tentativa alternativa após 503 e a porta que originou RTP para ela. A comparação com o mesmo par e perfil reproduziu o erro com o prazo de remoção padrão, e passou com `delete-delay=0`. A captura contém `delete` sem prazo explícito da primeira tentativa, seguido de `offer` e `answer` de `br2`. [Evidências](../installation/config-deb.md#comparação-do-delete-delay-no-failover).

Na regressão de duas chamadas sintéticas sucessivas, A concluiu mídia e BYE e seu grafo permaneceu no RTPengine. B estabeleceu outro diálogo SIP, mas seus comandos NG reutilizaram `791.0`. O teste detectou somente uma sessão NG e foi encerrado antes de amostrar a mídia de B. [Evidências](../installation/config-deb.md#identidade-ng-entre-chamadas-distintas).

O contexto B2B utiliza uma chave composta por índice de hash e índice local. O índice local pode ser reutilizado após liberar a tupla. A retenção terminal da engine pode sobreviver à tupla. A limpeza de todas as branches por Call-ID NG inteiro exige, portanto, garantir uma identidade exclusiva por ciclo de vida de contexto antes de tratar o failover. Alterar o prazo global também muda o BYE/teardown e os recibos W2 de fechamento imediato.

## Invariantes do contrato proposto

- Cada contexto B2B novo recebe uma identidade NG exclusiva, criada uma vez antes da primeira oferta e preservada ao longo de todas as tentativas, respostas, renegociações e encerramento. A mesma identidade acompanha as observações de mídia.
- A chave de localização da tupla permanece separada da identidade de mídia. Seu índice não é prova de ownership de um grafo RTPengine.
- A decisão de liberação imediata se aplica apenas à oferta inicial fracassada elegível à substituição, no único comando NG `delete` síncrono existente, após verificar a identidade e o ownership do contexto. A remoção terminal de chamadas estabelecidas preserva o prazo configurado. O tratamento de timeout, CANCEL e oferta tardia deve ser explicitamente verificado.
- A geração ou publicação da identidade pode falhar. A criação não deve enviar oferta NG ou INVITE externo com identidade ausente, truncada ou compartilhada. A memória do identificador deve ter ownership definido e o ciclo de vida não pode depender de uma referência temporária de script ou de um callback cujo retorno seja ignorado.
- Comandos e eventos DTMF devem usar a mesma identidade negociada. Na entrega de um evento ao B2B, localizar pelo índice canônico exige comparar a identidade completa e o label DTMF sob o lock da tupla, além de ponte e estados de ambas as entidades. MI, diagnósticos, CDR/observações de mídia e serialização devem preservar a correspondência efetiva.
- Contextos antigos ou recuperados requerem uma regra explícita de compatibilidade. A migração não altera a chave de uma chamada já ativa. Perfis B2B atuais usam `db_mode=0`; a restauração de um contexto ativo não recebe cobertura sem ensaio correspondente.

## Alternativas

1. Usar exclusivamente o template P0 com `delete-delay=0`. Útil no laboratório para exercitar fila e reboot. A retenção padrão permanece suportada pelo daemon e a regressão evidencia uma divergência quando habilitada. O zero global altera o comportamento terminal e não estabelece uma identidade estável entre gerações.
2. Usar um UUID v4 puro definido por `$rtp_relay_ctx(callid)`. O relay já suporta identidade distinta da chave de diálogo. O módulo UUID é um pacote separado no Debian e requer inclusão na release. Para recuperar a tupla a partir de notificações NG, seria necessário um mapeamento explícito e lifecycle adicional.
3. Usar identidade composta `<chave-tupla>~<nonce>` com nonce de 128 bits, criado uma vez por contexto. O prefixo localiza a tupla, e a comparação integral sob o lock da tupla valida a associação interna entre contexto e evento. O gerador de entropia nativo já é usado na criação do label DTMF, que deve continuar independente. O valor completo deve ser armazenado na tupla e copiado para o relay. A proposta aproveita APIs existentes do relay, evita índice reverso global e não depende de novo módulo de distribuição. O ponto de criação, as rotas de DTMF, o uso direto de `dlg_callid`, o tratamento de falhas e a serialização exigem revisão detalhada antes da adoção.

A terceira alternativa é a direção proposta pela revisão independente. `b2bl_insert_new()` encadeia a tupla, gera sua chave e chama `B2B_NEW_TUPLE_CB` sem usar o retorno agregado. Os valores de contexto da requisição são transferidos posteriormente pela lógica de setup. A geração de entropia deve ocorrer antes da inserção e fora do lock do bucket. O handoff ao relay deve ocorrer antes de `media_attempt_bind()` e da primeira oferta, sem segurar o lock do contexto durante a consulta à API B2B. A cópia em memória compartilhada só é instalada uma vez sob lock, e retries confirmam igualdade do ID. Falhas de geração, alocação, associação ou registro de callback devem bloquear o request local antes do dispatch, inclusive quando a API do callback de nova tupla ignora seu retorno. O valor reservado precisa ser protegido contra sobrescrita no merge e restauração de contexto B2B; caso o estado legado não possa ser validado, o contrato de compatibilidade permanece pendente. O caminho `rtp_relay_update_reinvites()` usa diretamente `dlg_callid` no envio à engine e precisa observar a identidade efetiva. A chave administrativa do MI permanece a chave do diálogo.

Ordem de implementação proposta: primeiro gerar, armazenar e associar a identidade com ownership, validações e falhas definidos. Em seguida, integrar os consumidores DTMF e MI, com rejeição de eventos de geração antiga, prefixos ambíguos e labels divergentes. Esses dois componentes devem integrar o mesmo candidato para não introduzir regressão DTMF. Só após a prova de isolamento e de compatibilidade será acrescentado o override NG no único delete do setup fracassado. Não se adota `delete-delay=0` em um callback que não tenha prova de exclusividade da identidade NG.

## Critérios de verificação

| Gate | Evidência exigida |
| --- | --- |
| QG1/QG9 | Revisão do contrato, diffs mínimos sobre a fonte fixada 3.6.10, compatibilidade de pacote e estratégia de retirada de patch |
| QG2/QG3 | Primeiro incremento: `check-p7-ng-call-identity.py` com duas chamadas sequenciais, mídia após expirar a primeira, retenção terminal de 25–40 segundos com padrão de 30 e DTMF na entidade correta. Segundo incremento: `503→200` com a mesma chave durante o retry, delete imediato somente da oferta fracassada, RTP estrito e retenção do BYE preservada |
| QG4/QG5 | Ownership da cópia temporária, da tupla e do relay durante instalação, igualdade, erro e destruição. Falhas de entropia/alocação e registro de callback em build isolada, sem INVITE externo, oferta NG ou tupla órfã. Duas chamadas concorrentes, retransmissões e callbacks tardios. Verificação de offer recusada, timeout 408, CANCEL/487, early media 183 seguida de rejeição e re-INVITE rejeitado em diálogo ativo |
| QG6 | Rejeitar identificador ausente, prefixo ambíguo, identidade antiga e label divergente; nenhum evento de uma sessão retida altera o diálogo seguinte |
| QG7 | Custo de geração por contexto e comparação com baseline, sem inserir geração por pacote RTP |
| QG8/QG10 | Baseline reproduzível, candidato com media strict, SIP/NG/RTP, controles, W2/recibos (hash completo no wire e vínculo de tentativa/monólogo, sem recibo terminal imediato fabricado no atraso padrão), revisão independente e pacote aprovado. Reexecutar os gates de P7 com o bundle corrigido |

Os dois `FAIL` reproduzidos permanecem na matriz até a prova funcional. A proposta não presume que a saída de uma chamada tenha contaminado a mídia da outra; a regressão foi encerrada antes da amostragem de B.

Revisão de arquitetura independente QG1 aprovou a direção de identidade composta, com divisão dos gates acima. QG4/QG5/QG6 seguem bloqueados até a existência do diff e as provas de falhas/ownership, DTMF, concorrência, entrega, retenção e compatibilidade. O novo oráculo `lab/check-p7-ng-identity-wire.py` usa os requests/replies NG capturados para conferir as identidades distintas, a estabilidade por tentativa e a ausência de override no BYE. O controle histórico sem identidade composta foi recusado pelo novo oráculo; a execução positiva depende do candidato.
