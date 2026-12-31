# Ferramenta local de contrachave

Na pasta `apps/support-local`, execute `npm start` no Windows 64 bits com Node.js 22.12 ou posterior e .NET Framework 4.8. O comando abre `http://127.0.0.1:8788` no navegador padrão. O servidor aceita somente conexões de loopback. Ele não usa internet, Netlify nem AWS. Use `Ctrl+C` no terminal para encerrá-lo.

A equipe de emissão registra no repositório pessoal de certificados do técnico uma folha individual emitida pela CA Luminor, com chave não exportável no TPM ou em smart card. O Windows solicita a confirmação do equipamento e a seleção da credencial a cada assinatura. A CA pública vem do repositório, e a chave privada do técnico fica no provedor do Windows.

1. Abra `ssh root@IP_DE_GESTÃO` e verifique a chave pública do equipamento.
2. Cole a linha inteira `LSC1.` na ferramenta local e confira o identificador e a referência.
3. Clique em **Gerar contrachave**, confirme o equipamento e escolha a credencial no Windows.
4. Copie `LSR1.` e cole na mesma sessão SSH antes de expirar o prazo de 90 segundos.

O acesso usa a sessão do Windows e a seleção da credencial individual. O operador precisa renovar o certificado pessoal antes da expiração. Consulte o [procedimento completo](../../docs/installation/luminor-support-access.md).
