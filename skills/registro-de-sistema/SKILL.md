---
name: registro-de-sistema
description: Controlar e versionar mudanças no sistema operacional e nos serviços (Linux, XRDP/RDP, pacotes, portas, usuários, serviços) — linha de base, o que usa o quê, como voltar e registro datado. Use antes de remover, reduzir ("capar"), atualizar ou desativar qualquer coisa na VPS ou em máquina de cliente.
---

# Registro de sistema (mudança controlada)

Objetivo: nenhuma mudança arriscada sem saber quem usa, como voltar e onde ficou anotada.

## Antes (só leitura, livre)
1. Linha de base: SO e versão (`/etc/os-release`), kernel, serviços ativos (`systemctl`), portas (`ss -tlnp`), pacote e versão do item, uso de disco/RAM.
2. Quem usa: dependências (`apt rdepends`, `systemctl list-dependencies`), conexões ativas, logs recentes, crontab. Ex.: XRDP/RDP — há sessão aberta? quem acessa? o painel/Guacamole depende?
3. Evidência de uso (últimos 30 dias) antes de chamar algo de "sem uso".
4. Como voltar: backup do arquivo/config, versão exata do pacote, comando de reversão testável. Sem reversão clara → parar e pedir ok.

## Proposta ao dono (esperar o ok do dono)
Mostrar: o que muda, ganho (espaço/segurança/RAM), risco, reversão, janela. Exige ok: apagar/arquivar, parar ou reiniciar serviço de produção, firewall/SSH/DNS, agendamento, atualização de versão maior. Arquivar antes de remover.

## Depois
- Executar só o aprovado, um passo por vez, conferindo (comando + saída curta).
- Registrar em `~/docs/CHANGELOG_INFRA.md`: data, ID, o que mudou, versão antes/depois, motivo, quem aprovou, **como reverter**.
- Se a mudança "capa" função (ex.: versão sem módulo X, serviço desligado), anotar a limitação para ninguém tentar usar depois.
- Ficha da ferramenta afetada em `~/docs/ferramentas/` atualizada (skill `ficha-ferramenta`).

## Proibido
Seeder/migrate:fresh/truncate em banco real; apagar ou alterar logs de ponto eletrônico real; mexer em produção por fora do `deploy.sh`; senha em chat.
