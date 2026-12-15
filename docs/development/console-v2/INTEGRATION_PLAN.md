# Plano de integração do Console 2.0

## Desenvolvimento separado

O Console 2.0 tem Vite e TypeScript próprios sob `apps/web-console/console-v2`. Reaproveita o lockfile e os módulos de API do Alpha. Preview e build usam diretórios e portas exclusivos. Testes de fixture devem interceptar chamadas somente no navegador de teste. A aplicação estática consulta a API existente na mesma origem.

## Entrega para revisão

Compare `origin/feature/luminor-sbc-v0.1` com o baseline registrado antes de homologar a interface. Revise diferenças no frontend, nas permissões e nos contratos usados. Execute o Alpha e o candidato em ambientes locais independentes. Entregue o bundle separado com o manifesto de arquivos e os cenários verificados para decisão do responsável pelo projeto.

## Rollback

Durante o desenvolvimento, encerre o preview isolado para voltar a usar o Alpha. Em uma futura ativação aprovada, preserve o diretório estático anterior e registre seu hash e o valor de `-web-root`. Para reverter, restaure o diretório estático anterior pelo procedimento aprovado e verifique HTML, recursos, login e logout. Qualquer atualização de infraestrutura dependerá da aprovação de integração.
