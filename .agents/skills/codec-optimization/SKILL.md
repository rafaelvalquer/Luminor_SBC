---
name: codec-optimization
description: "Analise ou otimize processamento ou transcoding de G.711, G.729, G.722 e Opus."
---

# codec-optimization

## Procedimento

Confirme a negociação nas duas pernas. Meça ciclos por frame, jitter, perdas e qualidade de áudio no baseline comparável. Use os geradores e verificadores de `lab/sipp/`. Avalie SIMD, vetorização e cópias quando os dados apontarem benefício.

## Aceitação

Preserve codec, duração e tom esperado nos destinos e documente a variação de desempenho.

## Restrições

Teste cada codec suportado na build e declare separadamente os casos sem fixture, licença ou ferramenta.
