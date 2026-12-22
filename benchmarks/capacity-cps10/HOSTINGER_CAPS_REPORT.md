# Capacidade máxima de CAPS — Hostinger

## 1. Estado

**NÃO HOMOLOGADO.** A campanha até aqui manteve CAPS agregado fixo em 10 (requisito das fases de concorrência). Não foram executadas rodadas com CAPS variável (25–500) nem a separação entre sinalização isolada e sinalização com mídia.

## 2. Método previsto (executável com o harness atual)

- Manter a duração curta ajustando `D = chamadas / CAPS` (ex.: 100 chamadas com CAPS 100 → D = 1 s; 500 chamadas com CAPS 500 → D = 1 s e 500 concorrentes).
- Janela exploratória de 60 s por patamar, escada 10, 25, 50, 75, 100, 125, 150, 200, 250, 300, 400 e 500 CAPS, com refinamento próximo da saturação.
- Separar: (a) sinalização com mídia mínima; (b) RTP bidirecional real; (c) CAPS alto com concorrência simultânea elevada.
- Registrar tentativas/s e estabelecimentos bem-sucedidos/s separadamente.

## 3. Limitação atual

Cada rodada gera uma chamada a cada `1/CAPS` s e mantém a chamada por `D = chamadas/CAPS`; CAPS alto com curta duração é suportado, mas ainda não foi executado. O máximo de CAPS comercial exige 3 rodadas de 30 min, igualmente pendentes. Nenhum número é declarado sem medição.
