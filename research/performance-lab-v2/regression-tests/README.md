# regression-tests/

Testes de regressão funcional (Parte IV, seção 40 e `TEST_MATRIX.md`).

Cada funcionalidade afetada pelo dataplane deve ter teste: estabelecimento SIP, encerramento,
CANCEL, BYE, Re-INVITE, renegociação de SDP, early media, NAT traversal, alteração de
endereço RTP, DTMF, RTCP, fallback, retry, múltiplos trunks, múltiplas interfaces, Bridge,
Pass-through, Transcoding, chamadas simultâneas com modos diferentes, encerramento
abrupto, recuperação, limpeza de sessões, CDR, observabilidade e políticas de segurança.
