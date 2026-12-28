# RC.1 · preflight offline da candidata G.729

**Estado PROMISING.** O par c600/90 s a 10 CAPS demonstrou economia de CPU no Perfil F nativo. O 4×1 continua em avaliação para ativação opt-in. A promoção depende do ensaio em ordem inversa, da série sustentada e dos gates do pacote. [Par aprovado](CONSOLIDACAO-FINAL.md#comparativo-por-máquina) · [Gates](../COMPLETION_CRITERIA.md)

| Entrada congelada | Identidade |
| --- | --- |
| Revisão do executor de ambos os braços | `548b0a455e14bd6a83104fe0abc18251b7a5c0fe` |
| RTPengine SHA-256 | `702e6f7fd98f1827bcea8fa7256316cd95bd05b7c9be1dbebc9282506a0356f8` |
| OpenSIPS SHA-256 | `29f2d909bf0d4443dd74f71d53913f2881d7866cae97d4376575114327534087` |
| SIPp SHA-256 | `d903da291250c18eaad8ae3f06bc2783797c00af65c5a7f8024aa70264ff58a8` |
| Relatório do par SHA-256 | `3e96035dbe05e5f8ae93db3d0ef7a84f20e799967d76dab7c9774f1111e9a357` |

O [planejador de laboratório](../multi-instance/plan.py) reproduziu os quatro campos observados por daemon no `result.json` dos dois braços. Foram usadas as vCPUs `16,18,20,22`, reserva de portas de 25% e sockets de controle NG em loopback.

| Perfil | vCPU por daemon | Porta NG | Pool RTP/RTCP |
| --- | --- | ---: | --- |
| Controle 1×4 | 16, 18, 20, 22 | 22250 | 32000–34999 |
| Candidata 4×1 | 16 | 22250 | 32000–32751 |
| Candidata 4×1 | 18 | 22251 | 32752–33503 |
| Candidata 4×1 | 20 | 22252 | 33504–34255 |
| Candidata 4×1 | 22 | 22253 | 34256–35007 |

A faixa efêmera observada no namespace padrão do WSL foi `32768–60999`. Ela sobrepõe o pool do controle e três pools da candidata. Antes de usar um layout persistente, confira a faixa efêmera efetiva e as reservas no namespace de destino, os sockets já ocupados e a cobertura da política nftables. Valide endereços de bind e mantenha o controle NG local. Essa checagem pertence ao ambiente de destino.

## Ativação e rollback pendentes de ensaio

Preserve a revisão ativa, os hashes dos artefatos, o mapa de trunks e sets e a configuração de serviços do controle. No Debian descartável, gere e valide a revisão candidata com o compilador de trunks e `opensips -C`. Confirme as interfaces, as portas e a afinidade efetiva antes de admitir chamadas. O opt-in deve selecionar a topologia por revisão e manter o mesmo set para as pernas do diálogo.

Para testar o rollback, suspenda novas admissões na fixture e drene os diálogos da candidata. Verifique BYEs, saldos NG e CDR. Restaure o artefato selado do controle, confira seu hash e valide a publicação pela API, pelo banco e pelo Node Agent. Rode o canário SIP/RTP e confirme que os listeners exclusivos da candidata foram liberados. Os testes de rollback, a continuidade de sessões e as regressões de NAT, RTCP, RFC 4733 e transcoding permanecem como gates da promoção.
