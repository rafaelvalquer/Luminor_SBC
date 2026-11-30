---
name: debian-packaging
description: "Empacote ou valide binários, módulos e unidades systemd no Debian 13 amd64."
---

# debian-packaging

## Procedimento

Use `installer/packages/`, `docs/installation/config-deb.md` e `lab/verify-p3-systemd.sh`. Verifique dependências fixadas, hash, licença, manifesto interno, configuração existente e namespace dos processos.

## Aceitação

Comprove instalação, seleção do executável, ativação e chamada com áudio no ambiente indicado. Registre separadamente preflight de produção e serviços em laboratório.

## Restrições

Compile fora da Lightsail e preserve o mínimo publicado de produção, a rede e o firewall.
