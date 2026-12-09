#!/usr/bin/env python3
"""Cérebro da máquina — CLI.

  cerebro.py custo [--semana AAAA-WW | --de AAAA-MM-DD --ate AAAA-MM-DD | --dias N] [--top N]
      soma o uso de tokens dos transcripts (~/.claude/projects/**/*.jsonl), por modelo,
      por pasta e por conversa. Zero token: só lê arquivo.

  cerebro.py registrar
      grava a linha de ontem em ~/docs/cerebro/medidas.md. Cron, uma vez por dia.

  cerebro.py amostra
      peso de hoje até agora × "sem %" do /usage em ~/docs/cerebro/calibracao.jsonl. Cron, de hora em hora.

  cerebro.py calibrar
      peso por 1% da cota semanal, a partir das amostras (a cota da assinatura não é pública).

  cerebro.py iniciar [--sim]
      detecta esta máquina (nginx, ~/dev) e grava ~/.config/cerebro/config.json. Primeiro uso.

  cerebro.py inventario / busca / vizinhos
      grafo da máquina (projetos, bancos, vhosts, serviços, cron, ESTADO, sessões) e kanban ITIL.

  cerebro.py ia
      uma linha por IA instalada (Claude, Gemini/Antigravity) com o que resta de franquia
      (Claude) ou disponibilidade (Gemini). Sem chamar API: só leitura de arquivo local.

"Peso" = custo equivalente em US$ de API (tabela PRECO em cerebro_custo.py). Não é o que se paga;
serve para comparar conversas, modelos e rotinas na mesma régua, e para converter em % da semana.

O código está dividido em cerebro_config.py (config), cerebro_custo.py (custo/registro/calibração),
cerebro_grafo.py (grafo/inventário/busca) e cerebro_kanban.py (kanban ITIL); este arquivo só junta
a CLI e reexporta os nomes de sempre para quem faz `import cerebro`.
"""
import argparse

from cerebro_config import config
from cerebro_custo import (
    FUSO, PRECO, MEDIDAS, CALIB,
    familia, peso, respostas, somar, k, tabela, periodo, taxa, uso_semana,
    cmd_custo, cmd_registrar, cmd_amostra, cmd_calibrar,
    status_ia, franquia_alta, cmd_ia,
)
from cerebro_grafo import (
    GRAFO_JSON, GRAFO_VAR, IGNORAR_PASTAS,
    ler_env_banco, monta_grafo, busca_grafo, citado_em, _salva_json,
    cmd_inventario, cmd_busca, cmd_vizinhos,
)
from cerebro_kanban import monta_kanban
from cerebro_iniciar import cmd_iniciar


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("custo")
    c.add_argument("--semana")
    c.add_argument("--de")
    c.add_argument("--ate")
    c.add_argument("--dias", type=int, default=7)
    c.add_argument("--top", type=int, default=10)
    sub.add_parser("registrar")
    sub.add_parser("amostra")
    sub.add_parser("calibrar")
    sub.add_parser("ia")
    ini = sub.add_parser("iniciar")
    ini.add_argument("--sim", action="store_true", help="grava sem perguntar")
    ini.add_argument("--fuso", help="fuso IANA, ex.: America/Sao_Paulo")
    ini.add_argument("--aprovador", help="nome de quem aprova ações de risco")
    sub.add_parser("inventario")
    b = sub.add_parser("busca")
    b.add_argument("termo", nargs="+")
    b.add_argument("--canal", choices=["vscode", "rdp", "web", "telegram", "voz"], default=None)
    vz = sub.add_parser("vizinhos")
    vz.add_argument("id")
    a = ap.parse_args()
    return {
        "custo": cmd_custo,
        "registrar": cmd_registrar,
        "amostra": cmd_amostra,
        "calibrar": cmd_calibrar,
        "ia": cmd_ia,
        "iniciar": cmd_iniciar,
        "inventario": cmd_inventario,
        "busca": cmd_busca,
        "vizinhos": cmd_vizinhos,
    }[a.cmd](a) or 0


if __name__ == "__main__":
    raise SystemExit(main())
