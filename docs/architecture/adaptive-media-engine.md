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

## Contrato proposto para a API da P4

Media Profiles, Trunks e Route Groups deverão expressar modo preferencial, ancoragem, bypass, codec comum, elegibilidade para kernel, fallback userspace, política de transcoding, criptografia e limites. Condições mais restritivas de segurança se aplicam em conjunto. Revisões inválidas deverão ser recusadas antes da publicação.

A consulta autorizada por sessão deverá expor revisão, modo solicitado e efetivo, codecs por perna, criptografia, transcoding e aceleração efetivos, capacidade reservada, motivo de seleção ou fallback e mudanças após SDP. Rejeições deverão aparecer em eventos de admissão. Este contrato será detalhado na fase correspondente.

## Instalação e verificação

Use o [guia Debian 13 do laboratório P0](../development/laboratorio-p0.md) para instalar e validar as engines. A distribuição de configuração usa o [pacote Debian e o instalador](../installation/config-deb.md). As pendências de homologação estão no [estado do projeto](../../PROJECT_STATUS.md) e na [matriz de testes](../../TEST_MATRIX.md).
