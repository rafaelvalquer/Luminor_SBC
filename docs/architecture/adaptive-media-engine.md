# EVOLUÇÃO DO PLANO MESTRE — LUMINOR ADAPTIVE MEDIA ENGINE

Amplie o Smart Media Controller, atualmente previsto na seção 17.4 do MASTER_DEVELOPMENT_PLAN.md.txt, para uma arquitetura denominada Luminor Adaptive Media Engine.

Esta tecnologia deverá ser um dos principais diferenciais técnicos e comerciais do Luminor SBC.

## 1. Objetivo

Selecionar automaticamente o caminho de processamento de mídia mais eficiente para cada chamada, considerando:

- Políticas de segurança.
- Negociação SIP/SDP.
- Compatibilidade de codecs.
- Requisitos de isolamento de mídia.
- NAT.
- Criptografia.
- Disponibilidade do Kernel Fast Path.
- Capacidade operacional.
- Serviços adicionais de processamento de áudio.

## 2. Modos de operação

Prever os seguintes modos e políticas:

- AUTO.
- SIP ONLY / MEDIA BYPASS.
- BRIDGE.
- KERNEL BRIDGE.
- USERSPACE BRIDGE.
- TRANSCODING.
- FORCED TRANSCODING.
- SECURE MEDIA.
- INTELLIGENT MEDIA.

Separar internamente os caminhos de encaminhamento dos recursos adicionais, permitindo combinar transcoding, criptografia, DTMF e análise de áudio na mesma sessão quando necessário.

## 3. Seleção automática

No modo AUTO:

- Avaliar políticas de segurança e roteamento.
- Verificar se a ancoragem da mídia é obrigatória.
- Identificar codecs compatíveis após negociação SDP.
- Priorizar codecs comuns.
- Evitar transcoding desnecessário.
- Utilizar Kernel Fast Path quando efetivamente disponível e compatível.
- Utilizar userspace como fallback permitido.
- Ativar transcoding somente quando necessário ou explicitamente configurado.
- Aplicar requisitos de RTP/SRTP.
- Avaliar disponibilidade dos recursos necessários antes de admitir a sessão.

O Media Bypass deverá permanecer desabilitado por padrão e somente poderá ser utilizado quando explicitamente permitido pela política.

Nunca reduzir requisitos de segurança para obter maior desempenho.

## 4. Resource-Aware Admission Control

Evoluir o mecanismo CAC para controlar:

- Sessões SIP simultâneas.
- Sessões com mídia ancorada.
- Sessões aceleradas pelo kernel.
- Sessões em userspace.
- Sessões com transcoding por combinação de codecs.
- Sessões com processamento SRTP.
- CPU.
- Memória.
- Taxa de pacotes.
- Portas RTP disponíveis.
- Capacidade de processamento adicional.
- Disponibilidade das engines.

Utilizar reservas atômicas de recursos e pesos calibrados por benchmarks reais.

Preservar chamadas existentes em situações de saturação.

Permitir novas chamadas de menor custo computacional quando houver capacidade disponível, mesmo que uma categoria específica esteja saturada.

## 5. Observabilidade

Registrar por sessão:

- Modo solicitado.
- Modo efetivamente utilizado.
- Motivo da seleção.
- Codec de entrada e saída.
- Transcoding ativo.
- Kernel Fast Path efetivamente ativo.
- Criptografia.
- Recursos reservados.
- Motivo de fallback.
- Alterações decorrentes de renegociação SDP.
- Motivos de rejeição por capacidade.

Disponibilizar essas informações no Call Inspector, CDR, métricas Prometheus, CLI e API.

## 6. Interface administrativa

Adicionar configurações do Adaptive Media Engine aos Media Profiles, Trunks e Route Groups.

Permitir configurar:

- Modo preferencial.
- Ancoragem obrigatória.
- Media Bypass permitido.
- Preferência por codecs comuns.
- Kernel Fast Path.
- Fallback userspace.
- Transcoding permitido ou obrigatório.
- Requisitos de criptografia.
- Limites de capacidade.

Adicionar indicadores de chamadas simultâneas por caminho de mídia ao dashboard.

## 7. Integração futura com Call Intelligence

Preparar contratos de integração para:

- Media Forking seletivo.
- Análise de early media.
- Detecção de caixa postal.
- Detecção de atendimento humano.
- Identificação de mensagens de operadoras.
- Classificação de áudio em tempo real.
- Eventos de classificação.
- Controle de timeout.
- Políticas de fail-open.
- Liberação de recursos após classificação.

Não implementar integralmente o Call Intelligence nesta etapa.

Não introduzir gravação de chamadas na v0.1 em desacordo com o plano mestre.

## 8. Homologação e benchmarks

Criar cenários de teste para:

- SIP Only.
- Kernel Bridge.
- Userspace Bridge.
- PCMA/PCMU.
- G.711/G.722.
- G.711/G.729.
- G.711/Opus.
- RTP/SRTP.
- Tráfego misto.
- Saturação seletiva de recursos.
- Renegociação de mídia.
- Fallback.
- Recuperação após falha.
- Liberação de recursos após BYE, CANCEL e timeout.

Medir CPU, memória, PPS, CPS, CAPS, jitter, perda de pacotes, latência, qualidade de áudio e estabilidade.

Considerar as limitações de CPU burstable da instância AWS Lightsail.

Não declarar capacidade comercial com base em benchmarks curtos ou realizados exclusivamente com geradores de carga na mesma VM.

## 9. Atualização documental

Atualizar:

- MASTER_DEVELOPMENT_PLAN.md.txt.
- DEVELOPMENT_PLAN.md.
- PROJECT_STATUS.md.
- TEST_MATRIX.md.
- Documentação de arquitetura.
- Contratos da API.
- ADRs correspondentes.

Distribuir as atividades pelas fases existentes:

- P0: laboratório, provas de conceito e baseline.
- P1: integração com sinalização SIP/SDP.
- P2: Adaptive Media Engine e CAC.
- P4: API e configuração.
- P6: console administrativo.
- P7: observabilidade.
- P9: homologação de desempenho.

Preservar os requisitos anteriores e não interromper as atividades da P0 para implementar prematuramente todas as funcionalidades desta evolução.

Realizar as alterações documentais e continuar o desenvolvimento na branch atual.

## ADR — Separação entre política e execução

OpenSIPS e RTPengine executam a decisão de mídia e mantêm o estado do tráfego. O plano administrativo valida e publica políticas versionadas e consulta observações. A admissão usa capacidade local e preserva recursos já reservados. A homologação de desempenho usa geradores externos.

## ADR — Duas instâncias para G.729 na RC.2

**Decisão**. O campo `transcoding_engine` admite `standard` e `luminor_optimized`. O modo de mídia continua independente e a compatibilidade de perfis legados equivale a Standard sem reescrever revisões publicadas. A seleção automática de recursos descrita neste documento é uma decisão interna de mídia. O fallback para Standard exige `allow_standard_fallback`, cujo padrão é falso. A RC.2 se aplica apenas a conversões com G.729.

**Execução**. A release interna autenticada fornece os prefixos versionados e imutáveis `reference` e `optimized`. Cada daemon usa somente seu prefixo, com caminho absoluto e ambiente definido no exec do daemon. A baseline legada continua operacional até a validação e drenagem. Cada processo recebe endpoint NG privado, portas RTP e tabela kernel exclusivos. A inicialização e a coleta consultam o endpoint da própria instância. Verificam o ELF realmente mapeado e sua identidade pelo caminho, inode e SHA-256 antes de declarar saúde. O plano administrativo permanece fora do processamento SIP e RTP.

**Afinidade**. O OpenSIPS reserva capacidade antes do primeiro offer e persiste a instância efetiva na tupla B2BUA. Cada conjunto contém um nó. O engage do `rtp_relay` recebe o ID efetivo e o guarda no contexto compartilhado. As operações diretas, incluindo DTMF, reaplicam esse ID. No OpenSIPS 3.6.10, um ID inexistente pode cair no conjunto padrão. A validação da implantação e um controle negativo precisam comprovar falha fechada antes da criação. A recuperação e o rollback drenam os contextos existentes no processo original.

O compilador de bancada implementa esse vínculo com os conjuntos estáticos 43 e 44 e mantém ausente o conjunto 0. O contexto B2BUA preserva o conjunto durante retries de sinalização. Overrides de mídia dos membros de um route group continuam sujeitos à mesma política de engine da rota. A prova de bancada usa `--rc2-affinity`. O contrato de publicação administrativo ainda precisa incorporar a escolha e a admissão por recurso.

**Alternativas**. Um carregador global no host teria um SONAME único para toda a instalação. Duas bibliotecas no mesmo processo exigiriam namespaces de carregamento e revalidação do estado dos codecs. Os processos separados permitem confirmar isolamento e identidade com o carregador nativo. O conjunto nativo do OpenSIPS é a primeira opção para afinidade. Uma alteração upstream local será considerada se os controles negativos ou callbacks exigirem.

**Gates**. QG1 e QG6 exigem autenticação do pacote, hashes e SBOM, dependências ELF, avisos preservados e rejeição de colisões. QG2, QG3, QG5 e QG8 exigem prova de afinidade da primeira oferta à limpeza em chamadas concorrentes, modos legados, retorno tardio, renegociação, rollback e esgotamento de capacidade, com a liberação observada uma vez. QG4, QG7 e QG10 exigem provas de qualidade, instrumentação e comparação isolada no mesmo hardware antes de habilitar a RC.2. Batching requer homologação própria após o caminho unitário.

**CAC por fluxo e direção**. O seletor de codecs do RTPengine fornece os codecs primários de origem e destino de cada fluxo e destino de relay. A reserva por instância distingue PCMA e PCMU em cada direção de conversão com G.729. SID, DTMF e outros fluxos auxiliares não são contados como novas conversões de voz. O candidato de negociação solicita atomicamente o acréscimo de capacidade antes de aplicar os handlers. A confirmação libera a capacidade que deixou de ser usada. A falha libera apenas a capacidade nova e mantém a negociação confirmada. Retransmissões e limpeza repetida compartilham a mesma identidade de reserva.

A [caracterização NG](../development/media-codec-transitions.md) observou duas conversões implícitas sob teto explícito de uma e retenção de vaga ao voltar a bridge. O controle de aceitação deve ocupar a única vaga com uma conversão implícita, recusar a renegociação de uma segunda chamada que tentaria converter, confirmar a continuidade de RTP nessa chamada em bridge e readmitir após liberar a primeira vaga. O caso SIP precisa comprovar as duas pernas e a limpeza por BYE, CANCEL, timeout e resposta tardia.

## Contrato proposto para a API da P4

Media Profiles, Trunks e Route Groups deverão expressar modo preferencial, ancoragem, bypass, codec comum, elegibilidade para kernel, fallback userspace, política de transcoding, criptografia e limites. Condições mais restritivas de segurança se aplicam em conjunto. Revisões inválidas deverão ser recusadas antes da publicação.

A consulta autorizada por sessão deverá expor revisão, modo solicitado e efetivo, codecs por perna, criptografia, transcoding e aceleração efetivos, capacidade reservada, motivo de seleção ou fallback e mudanças após SDP. Rejeições deverão aparecer em eventos de admissão. Este contrato será detalhado na fase correspondente.

Os rascunhos RC.2 aceitam `transcoding_engine`. A leitura de revisão histórica conserva a representação persistida. A ativação exige ainda implementar `allow_standard_fallback` e a decisão operacional com o valor solicitado e o efetivo, instância, saúde, versão, hash, caminho mapeado e ISA observada. A chamada e o CDR deverão preservar a decisão tomada na admissão. [Contrato verificado de rascunho](../installation/transcoding-rc2.md#contrato-administrativo-de-rascunho)

## Instalação e verificação

Use o [guia Debian 13 do laboratório P0](../development/laboratorio-p0.md) para instalar e validar as engines. A distribuição de configuração usa o [pacote Debian e o instalador](../installation/config-deb.md). As pendências de homologação estão no [estado do projeto](../../PROJECT_STATUS.md) e na [matriz de testes](../../TEST_MATRIX.md).
