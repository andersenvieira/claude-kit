---
name: registro-de-sistema
description: Controlar e versionar mudanças no sistema operacional e nos serviços (Linux, XRDP/RDP, pacotes, portas, usuários, serviços) — linha de base, o que usa o quê, como voltar e registro datado. Use antes de instalar, remover, reduzir ("capar"), atualizar ou desativar qualquer coisa no servidor ou em máquina de cliente.
---

# Registro de sistema (mudança controlada)

Objetivo: nenhuma mudança arriscada sem saber quem usa, como voltar e onde ficou anotada.

## Antes (só leitura, livre)
0. Vai instalar algo novo? Primeiro o manual da máquina (`~/docs/maquina/`) e a comparação com a alternativa gerenciada e gratuita (skill `ficha-ferramenta`): só entra no servidor o que não tiver.
1. Linha de base: SO e versão (`/etc/os-release`), kernel, serviços ativos (`systemctl`), portas (`ss -tlnp`), pacote e versão do item, uso de disco/RAM.
2. Quem usa: dependências (`apt rdepends`, `systemctl list-dependencies`), conexões ativas, logs recentes, crontab. Ex.: acesso remoto: há sessão aberta? quem acessa? outro serviço depende dele?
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
Seeder/migrate:fresh/truncate em banco real; apagar ou alterar registro que serve de prova (ponto, auditoria, financeiro); mexer em produção por fora do script de publicação do projeto; senha em chat.
