# Borion Desktop reference prototype — V74

Implementação de referência isolada para a migração Borion Finance Desktop. **Ainda não é o runtime Windows aprovado.**

## Suíte
O verificador raiz contém **148 gates**. O core Python contém **135 testes**. Ele também valida a whitelist SHA-256 e aceita ranges de gates.

## Estado nativo
- contrato IPC v4, schema SQLite v6, 29 coleções;
- **46/46 comandos com caminho Rust/Tauri em fonte**;
- **0/46 `NativePortPending`**;
- **0/46 compilados/parity-passed** neste host;
- **0/46 custom commands concedidos ao WebView**;
- capability selada: core mínimo + `core:window:allow-close` para close-after-drain;
- Tauri CLI 2.11.4 congelada independentemente; runtime Tauri 2.11.5;
- hardenings V15–V140 preservados;
- V63–V68 tornam o evidence root final autocontido, transacional, com um único certificado, path confinement e provenance binding para updater/RAR/migração;
- V69–V74 adicionam `candidateRunId` end-to-end e prendem máquina, matriz WIN, updater, RAR e migração ao mesmo candidato assinado/executável.

- V75–V92 prendem compiled smoke/ACL ao run desde o início, revalidam assinatura ao vivo, tornam staging transacional, selam fonte/tooling/checkpoint baseline, auditam ambos os grafos Rust e tornam a closure final imutável.
- V93–V94 explicitam a dependência local `rarfile` e fornecem preparação/verificação segura do ambiente em um comando.
- V95–V98 fixam `rarfile 4.5`, incluem wheel/licença verificados, provam instalação offline e adicionam launcher Windows.
- V99–V100 isolam a verificação em `%TEMP%` e adicionam um launcher read-only para o preflight Windows real.
- V101–V106 movem o ciclo temporário para Python testável e protegem a entrada do candidato Windows com hashes, preflight e política sem bypass.
- V107–V112 separam preparação/revisão dos dois `Cargo.lock` do build e permitem somente esses dois arquivos gerados fora da whitelist selada.
- V113–V118 tornam a preparação transacional mesmo após saída parcial, preservam locks anteriores, rejeitam links e validam a estrutura Cargo TOML.

Próxima fase real: **Windows/MSVC + Cargo.lock + cargo test/check + contract-v4 compilado**, depois WIN-01..WIN-20, RAR comprimido real e migração anonimizada no runtime Rust final.

- V119–V134 unem validação/hash dos locks ao preflight/candidato, fixam um Python concreto, hash-boundam os executáveis nativos incluindo cl/link/rc/mt, rejeitam ambiente/config Cargo externos, preservam contexto PATH e endurecem as bordas finais de updater/migração.
- V135–V140 estendem os executáveis exatos ao compiled-smoke/assinatura, proíbem links/hardlinks na closure e na fonte privada, exigem assinatura in-place dos artefatos do staging e repetem guards antes do relatório final do candidato.
