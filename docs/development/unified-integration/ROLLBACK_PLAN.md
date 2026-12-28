# Procedimento de rollback

## Console 2.0 para Alpha na mesma release

1. Registre o SHA da release, a resposta da API, a revisão ativa e o estado das engines. Confira `web/index.html` no manifesto interno.
2. Adicione um drop-in separado para `luminor-sbc-api.service`, aplicado depois de `alpha.conf`. Use o conteúdo abaixo.
3. Rode `systemctl daemon-reload` e reinicie apenas `luminor-sbc-api.service`. Confira que a API continua limitada ao loopback. Abra um contexto novo do navegador e valide HTML, CSP, login, ACL, leitura e logout. Compare revisão ativa, PIDs e estados das engines com os valores iniciais.
4. Para retornar ao Console 2.0, retire o drop-in próprio, recarregue o systemd e reinicie a API. O arquivo `frontend.env` da release seleciona novamente o diretório V2.

Nos ensaios de `e270175`, `b8dec36` e `538e692` em Debian 13 limpo, a API serviu os bytes do Console 2.0 antes da troca e os bytes do Alpha depois do restart. Os PIDs das engines e os registros do Ladder permaneceram conferidos. A prova de login e RBAC com API real ocorreu separadamente.

```ini
[Service]
ExecStart=
ExecStart=/opt/luminor/sbc/alpha/current/bin/luminor-management-api --web-root /opt/luminor/sbc/alpha/current/web
```

## CLI, configuração e pacote

- CLI. Verifique o hash do binário guardado. Em manutenção, troque de forma atômica apenas o link operacional para o binário anterior validado. Confira `version`, `health` e a interface JSON. Preserve o binário candidato para diagnóstico.
- Configuração. Use a revisão anterior persistida, a implantação ativa esperada e a autorização de reinício. Acompanhe a fila até `applied`. Em `recovery_required`, preserve os arquivos e execute a recuperação documentada pelo Core. Compare hashes e valide uma chamada completa.
- Pacotes e migrações. Guarde o manifesto aprovado, o backup privado verificado, os hashes do perfil, unidades e artefatos. Use o fluxo de restauração em host limpo. Compare a compatibilidade do schema antes de executar binários anteriores. Caso o schema seja incompatível, restaure primeiro o backup em cluster descartável e valide com a revisão anterior. A troca de frontend dentro de uma release usa o mesmo schema.
- Formato do journal CDR. Reverta o formato do produtor por uma revisão v1 validada. Mantenha o spool capaz de ler v2 até drenar e arquivar os segmentos existentes. Confira os checkpoints e o resultado da próxima chamada. [Procedimento do journal](../../installation/sip-ladder.md)
- Banner. Desabilite o hook pós-login na configuração aprovada. Use a reversão individual dos drop-ins de SSH/getty no ambiente de ensaio e valide as transferências.

O ensaio Linux amd64 verificou a troca atômica do link da CLI entre os binários compilados de `538e692` e da baseline `dd1216c`. Os comandos `version` e o hash conferiram nas duas direções. O restore PostgreSQL foi exercitado em banco descartável. A restauração integral em outro host permanece na matriz.

[Fluxo de recuperação](../../installation/restored-clean-debian13.md) · [Config Deploy](../../installation/management-api.md#executor-local-de-publicação)
