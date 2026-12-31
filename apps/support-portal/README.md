# Portal de suporte Luminor

O portal gera contrachaves para uma sessão SSH de suporte aberta e disponibiliza o instalador Windows da ferramenta offline. O acesso usa Netlify Identity com contas individuais por convite. As operações exigem e-mail confirmado e o papel `luminor-support` no registro atual da conta.

## Publicação e cadastro

1. Vincule o repositório ao projeto Netlify da equipe. Selecione a branch integrada e defina `apps/support-portal` como diretório base. O arquivo `netlify.toml` configura os testes, o empacotamento dos arquivos locais e a função.
2. No projeto, habilite **Identity**. Em **Identity → Registration → Registration preferences**, selecione **Invite only**. Mantenha a confirmação de e-mail e a origem HTTPS canônica. Use os modelos de e-mail que apontam os links de convite e recuperação para a página inicial do portal.
3. Em **Identity → Users**, envie convites aos endereços autorizados. Atribua o papel `luminor-support` em `app_metadata.roles`. Para a conta proprietária, atribua também `luminor-owner`. A conta proprietária usa o mesmo controle de acesso às ferramentas. Cada técnico define a própria senha ao abrir o convite.
4. Valide a entrada do técnico, a recusa de uma conta sem o papel de suporte e a recuperação de senha em um deploy Netlify. A confirmação de sessão funciona antes de configurar o assinador. Enquanto a infraestrutura de assinatura e distribuição estiver incompleta, as operações de contrachave e download retornam indisponibilidade.

A interface usa o SDK oficial `@netlify/identity` nos arquivos locais. O navegador trata os links de convite ou recuperação e remove o fragmento da URL ao exibir a troca de senha. A sessão fica nos cookies de identidade geridos pelo SDK. A função valida a sessão com `getUser()` e verifica e-mail confirmado, identidade e papéis com uma consulta atual pelo UUID usando `admin.getUser()`. A autorização de suporte depende da consulta atual, inclusive após remoção de um papel.

[Habilitar o Netlify Identity](https://docs.netlify.com/manage/security/secure-access-to-sites/identity/get-started/) · [Configurar convites](https://docs.netlify.com/manage/security/secure-access-to-sites/identity/registration-login/) · [Verificar papéis em funções](https://docs.netlify.com/manage/security/secure-access-to-sites/identity/use-identity-in-functions/)

## Habilitar a contrachave e o download

Configure o [gateway de assinatura](../support-signer) para verificar asserções com a chave pública Ed25519 da integração. Associe o UUID Identity de cada técnico autorizado ao certificado e à chave de suporte individuais no gateway. A chave da integração autoriza pedidos ao gateway. As chaves individuais que assinam contrachaves continuam sob controle do gateway.

Configure as variáveis no ambiente de produção com escopo **Functions**. Armazene o token e a chave privada no Netlify Secrets Controller, quando disponível. A sessão Identity usa `URL` do projeto quando `SUPPORT_ORIGIN` estiver ausente.

| Variável | Valor |
| --- | --- |
| `SUPPORT_ORIGIN` | Origem canônica HTTPS do portal, sem caminho. Opcional quando o valor Netlify `URL` corresponde ao domínio canônico. |
| `SUPPORT_CA_PEM` | Certificado público PEM da mesma CA de suporte instalada no SBC. |
| `SUPPORT_GATEWAY_ORIGIN` | Origem HTTPS exata do gateway, sem caminho. |
| `SUPPORT_GATEWAY_TOKEN` | Credencial exclusiva da integração portal–gateway. Use ao menos 32 caracteres aleatórios. |
| `SUPPORT_BRIDGE_PRIVATE_KEY` | Chave Ed25519 privada PKCS#8, em PEM, exclusiva para assinar asserções. O gateway recebe a chave pública correspondente. |
| `SUPPORT_INSTALLER_ORIGIN` | Origem HTTPS do armazenamento privado que serve o instalador. |

O gateway deve registrar a identidade individual e o resultado da operação. Exclua chaves, cookies, tokens de convite, recuperação, asserções, contrachaves e links temporários dos logs. Antes de disponibilizar o instalador, verifique Authenticode, SHA-256 e a recusa de acesso direto ao objeto privado.

[Variáveis das funções](https://docs.netlify.com/build/functions/environment-variables/) · [Segredos no Netlify](https://docs.netlify.com/build/environment-variables/secrets-controller/)

## Contrato com o gateway

O portal envia `POST` JSON com a credencial de serviço no cabeçalho `Authorization: Bearer …` e uma `assertion` JWS no corpo. O gateway verifica algoritmo `EdDSA`, emissor igual à origem canônica do portal, audiência `luminor-support-signer`, validade de até 30 segundos delimitada por `iat` e `exp`, o `jti` UUID, o `sub` UUID do Identity e o papel `luminor-support`. O `op` corresponde à rota solicitada. Na assinatura SSH, `challenge_hash` é o SHA-256 em base64url dos bytes UTF-8 do desafio. O portal preserva o cookie Identity dentro do domínio do portal.

- `/v1/response` recebe também `challenge` no formato `LSC1.<fingerprint SHA-256 do host em hex>.<epoch de emissão>.<nonce em base64url>`. O gateway retorna `response` no formato `LSR1.<certificado DER em base64url>.<assinatura P1363 em base64url>`. A assinatura usa ECDSA P-256 com SHA-256 sobre o desafio completo. A folha DER individual é emitida diretamente pela CA de suporte, inclui autenticação de cliente, tem validade de até sete dias e cabe em 690 bytes. A contrachave tem no máximo 1.023 bytes. Ela corresponde àquela sessão e vence 90 segundos após a emissão do desafio.
- `/v1/installer-ticket` recebe somente a asserção. Responde com a `url` temporária HTTPS do instalador assinado, o `sha256` em hexadecimal minúsculo e `expires_at` em segundos Unix. O link tem validade máxima de 120 segundos. O armazenamento deve servir o arquivo para download por meio de `Content-Disposition: attachment`.
- O portal recusa contrachaves incompatíveis, URLs de download fora da origem configurada e redirecionamentos nas chamadas ao gateway.

## Operação

1. Abra o SSH para o equipamento com a chave de host verificada.
2. Cole no portal o desafio da sua sessão. Confira a impressão digital e a referência exibidas.
3. Gere e copie a contrachave. Cole a resposta naquela sessão SSH antes da expiração.
4. Para preparar um notebook para atendimento sem internet, baixe o instalador Windows, confira a assinatura e o SHA-256 e provisione a credencial pessoal antes de desconectar.

## Verificação local

Use Node.js 22.12 ou posterior e OpenSSL 3. No Windows, a suíte aceita o OpenSSL nativo do Git for Windows. Se estiver em outro caminho, configure `SUPPORT_TEST_OPENSSL`.

```text
npm ci
npm test
npm run build
```

A suíte usa uma identidade simulada, chaves efêmeras e uma CA de teste. Cobre autorização atual, identidade e operação assinadas, validade da asserção, proteção de origem, compatibilidade da contrachave, acesso ao instalador e cadastro independente do gateway. Valide o ciclo real de convite, autenticação e recuperação no Netlify.
