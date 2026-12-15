# Decisão de arquitetura para a emissão CDR v2

O journal CDR legado usa linhas delimitadas. Uma escrita parcial pode se juntar ao próximo registro. O leitor v2 valida marcador, SHA-256 e terminador e recupera frames íntegros após uma lacuna dentro da janela suportada. O evento CDR por datagrama e o Routing Trace têm contratos próprios.

**Decisão.** A emissão v2 é uma escolha explícita da revisão com `observability.cdr_journal_format`. O artefato inclui um requisito reconhecido pelo runtime. O executor exige capacidade do spool em execução, replay saudável e identificação do mesmo device e inode provisionados. A capacidade é consultada em endpoint privado do socket de métricas. O grupo local de leitura desse socket é suplementar à sinalização no instalador durável.

**Alternativas.** Inferir a versão pelo pacote ou pelo binário em disco deixaria uma janela entre instalação e reinício do processo. Alterar o formato por padrão mudaria os hashes de revisões existentes. O opt-in e a prova do processo ativo permitem atualização em duas etapas.

**Consequências.** O boot aguarda o leitor por um intervalo curto. Se a prova falhar, a sinalização mantém o EVI e suprime a saída CDR em disco. O rollback do gravador mantém o leitor v2 até o replay dos segmentos que o usam. Uma cauda incompatível mantém o journal suspenso até recuperar uma fronteira válida. O custo de SHA-256 por evento permanece na campanha QG7. [Testes](../DEVELOPMENT_PLAN.md#emissão-cdr-v2-com-ativação-guardada)
