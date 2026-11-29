# Roteamento por prefixo na P5

No perfil publicado pelo Node Agent, cada entrada de `routes` aceita um seletor `number` para número exato ou `prefix` para uma faixa. Ambos aceitam entre 1 e 20 dígitos ASCII. A seleção é feita no OpenSIPS por trunk de entrada. Uma rota exata tem precedência. Entre prefixos aplicáveis, vence o mais longo. O número completo recebido segue na URI de saída e o endereço, porta e transporte vêm do trunk configurado.

```json
[
  {"inbound":"pbx","outbound":"operadora-a","prefix":"55"},
  {"inbound":"pbx","outbound":"operadora-b","prefix":"5511"},
  {"inbound":"pbx","outbound":"operadora-a","number":"551130000001"}
]
```

Na VM Debian 13, adapte os IDs aos trunks da bancada e publique a revisão validada. Disque `551130000001`, `551130000002` e `552130000003` e confirme nos servidores SIPp as saídas A, B e A e o número completo em cada INVITE. Disque `441130000001` para verificar a ausência de rota e repita com uma origem fora da lista de entrada. Registre a resposta SIP e a ausência de INVITE de saída nos casos recusados.

## Simulação local

Execute `python3 engines/opensips/compile-trunks.py perfil.json --simulate pbx 551130000002` usando o perfil da revisão. O JSON inclui o SHA-256 do perfil, o número de entrada, a rota selecionada e as rotas descartadas com seus motivos. `selected: null` indica ausência de rota. A simulação atual cobre a decisão após a identificação do trunk de entrada. O compilador e o simulador usam as mesmas regras e a mesma ordem de precedência.

Na VM Debian 13, repita a simulação para os quatro números do cenário e compare `selected.uri` com o Request-URI do INVITE capturado na saída. Compare `selected: null` com o 404 do número sem rota. Os resultados não incluem estado dos trunks, custo ou alternativas de failover, que dependem das próximas políticas da P5.
