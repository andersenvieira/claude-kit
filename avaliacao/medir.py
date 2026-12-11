#!/usr/bin/env python3
"""Mede o peso fixo de contexto e o que os hooks injetam por mensagem, v2.3 (main) x v3."""
"""Uso: git worktree add ../claude-kit-v2.3 main && python3 avaliacao/medir.py ../claude-kit-v2.3"""
import json, os, re, subprocess, sys, tempfile
from pathlib import Path

V2 = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("../claude-kit-v2.3")
V3 = Path(__file__).resolve().parent.parent

def fm_desc(p):
    m = re.search(r"^description:\s*(.*)$", p.read_text(encoding="utf-8"), re.M)
    return m.group(1) if m else ""

def peso_fixo(kit):
    nucleo = len((kit / "nucleo/CLAUDE.md").read_text(encoding="utf-8"))
    ag = sum(len(fm_desc(p)) for p in (kit / "agents").glob("*.md"))
    sk = sum(len(fm_desc(p)) for p in (kit / "skills").glob("*/SKILL.md"))
    cmd = len(list((kit / "commands").glob("*.md")))
    return nucleo, ag, sk, cmd

for nome, kit in (("v2.3", V2), ("v3", V3)):
    n, a, s, c = peso_fixo(kit)
    print(f"{nome}: núcleo {n} car (~{n//4} tok) + descrições agentes {a} + skills {s} = ~{(n+a+s)//4} tokens fixos por sessão; "
          f"{len(list((kit/'agents').glob('*.md')))} agentes, {len(list((kit/'skills').glob('*/SKILL.md')))} skills, {c} comandos, "
          f"{len(list((kit/'hooks').glob('*.py')))} hooks")

prompts = ["oi", "ainda temos pendencias ?", "analisa o filacard", "verifica o deploy da cobrança",
           "corrige o botão do cardápio no celular", "git status", "cria a tela de relatório de vendas",
           "o cliente pediu desconto, quanto cobro?", "continua", "revisa as preferências"]

def roda(script, ent, home):
    env = dict(os.environ, HOME=str(home), USERPROFILE=str(home))
    r = subprocess.run([sys.executable, str(script)], input=json.dumps(ent).encode(), capture_output=True, env=env, timeout=20, cwd=str(home))
    out = r.stdout.decode()
    try:
        j = json.loads(out)
    except Exception:
        return 0, False, out
    ctx = (j.get("hookSpecificOutput") or {}).get("additionalContext", "") or ""
    return len(ctx), j.get("decision") == "block", ctx

with tempfile.TemporaryDirectory() as h:
    home = Path(h)
    (home / "docs").mkdir()
    (home / ".claude/bin").mkdir(parents=True)
    for f in (V2 / "bin").glob("*.py"):
        (home / ".claude/bin" / f.name).write_bytes(f.read_bytes())
    for i in range(6):
        corpo = "\n".join(f"- linha de histórico {j} do assunto {i}" for j in range(40))
        (home / f"docs/ESTADO_A{i}.md").write_text(
            f"---\nassunto: assunto {i}\nprojeto: GERAL\npalavras: x\nstatus: aberto\nrelaciona:\natualizado: 2026-12-0{i+1}\n"
            f"resumo: falta coisa {i}\n---\n# ESTADO {i}\n{corpo}\n", encoding="utf-8")
    (home / ".claude/settings.json").write_text(json.dumps({"model": "opusplan"}))
    tp = home / "t.jsonl"
    tp.write_text(json.dumps({"type": "assistant", "message": {"model": "claude-sonnet", "usage": {"input_tokens": 30000}}}) + "\n")
    fiscal = V2 / "hooks/fiscal-economia.py"
    n, _, _ = roda(fiscal, {"hook_event_name": "SessionStart", "cwd": str(home), "session_id": "s", "source": "startup"}, home)
    print(f"\nv2.3 SessionStart injeta {n} car (~{n//4} tok); v3 injeta 0")
    total = 0; com = 0
    for p in prompts:
        n, bloq, ctx = roda(fiscal, {"hook_event_name": "UserPromptSubmit", "session_id": "s", "transcript_path": str(tp), "prompt": p, "cwd": str(home)}, home)
        total += n; com += n > 0
        print(f"  v2.3 '{p}': +{n} car{' (ficha 5 linhas)' if 'Entendi assim' in ctx else ''}")
    print(f"v2.3: {com}/{len(prompts)} mensagens recebem texto extra, total {total} car (~{total//4} tok); v3: 0/{len(prompts)}")
    tp.write_text(json.dumps({"type": "assistant", "message": {"model": "claude-opus", "usage": {"input_tokens": 1000, "cache_read_input_tokens": 120000}}}) + "\n")
    _, b1, _ = roda(fiscal, {"hook_event_name": "UserPromptSubmit", "session_id": "big", "transcript_path": str(tp), "prompt": "faz x", "cwd": str(home)}, home)
    _, b2, _ = roda(fiscal, {"hook_event_name": "UserPromptSubmit", "session_id": "big", "transcript_path": str(tp), "prompt": "e agora?", "cwd": str(home)}, home)
    print(f"v2.3 com 120k de contexto: 1ª mensagem bloqueada={b1}, 2ª bloqueada={b2}; v3: nenhum bloqueio (o Claude Code compacta sozinho)")
