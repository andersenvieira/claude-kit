"""Testes do instalar.py. Tudo com HOME falso; nenhum teste toca o ~/.claude real.
Windows: o comando do hook e a lógica por sistema são testados por simulação (não testado em Windows real)."""
import copy
import importlib.util
import io
import json
import os
import shlex
import shutil
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from testes.ajuda import RAIZ, casa_falsa, copiar_repo, env_falso, rodar

SPEC = importlib.util.spec_from_file_location("instalar", RAIZ / "instalar.py")
inst = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(inst)

INSTALAR = RAIZ / "instalar.py"
VERSAO = (RAIZ / "VERSAO").read_text(encoding="utf-8").strip()


def snapshot(claude):
    """rel -> bytes de todo arquivo fora de backups/."""
    claude = Path(claude)
    saida = {}
    for p in sorted(claude.rglob("*")):
        rel = p.relative_to(claude).as_posix()
        if rel == "backups" or rel.startswith("backups/") or p.is_dir():
            continue
        saida[rel] = p.read_bytes()
    return saida


def montar_ambiente(claude):
    """Um ~/.claude que já tem de tudo: arquivos do dono, settings com hooks alheios, perfil local."""
    (claude / "agents").mkdir()
    (claude / "agents" / "meu-agente.md").write_text("# meu agente\n", encoding="utf-8")
    (claude / "agents" / "dev.md").write_text("# meu dev editado\n", encoding="utf-8")
    (claude / "skills" / "minha").mkdir(parents=True)
    (claude / "skills" / "minha" / "SKILL.md").write_text("minha skill\n", encoding="utf-8")
    (claude / "rules").mkdir()
    (claude / "rules" / "maquina.md").write_text("regra da maquina\n", encoding="utf-8")
    (claude / "local").mkdir()
    (claude / "local" / "perfil.md").write_text("perfil local\n", encoding="utf-8")
    (claude / "memory").mkdir()
    (claude / "memory" / "MEMORY.md").write_text("- [x](x.md)\n", encoding="utf-8")
    (claude / "CLAUDE.md").write_text("# meu claude\nregra minha\n", encoding="utf-8")
    settings = {
        "env": {"A": "1"},
        "permissions": {"allow": ["Bash(ls)"], "deny": ["Bash(rm -rf /)"]},
        "model": "opus",
        "hooks": {
            "UserPromptSubmit": [
                {"hooks": [{"type": "command", "command": "python3 /opt/alheio/outro-hook.py", "timeout": 5}]},
                {"hooks": [{"type": "command", "timeout": 5,
                            "command": "test -r /home/x/.claude/hooks/freio-pausa.py && env FREIO_PAUSA_MIN=55 "
                                       "python3 -I /home/x/.claude/hooks/freio-pausa.py || exit 0"}]},
            ],
            "PreToolUse": [
                {"matcher": "Bash", "hooks": [{"type": "command", "timeout": 5,
                                               "command": "python3 /home/x/.claude/hooks/aviso-risco.py"}]},
            ],
        },
    }
    (claude / "settings.json").write_text(json.dumps(settings, indent=2), encoding="utf-8")
    return settings


def comandos_do_hook(settings, script):
    achados = []
    for evento, grupos in settings.get("hooks", {}).items():
        for g in grupos:
            for h in g.get("hooks", []):
                if script in h.get("command", ""):
                    achados.append((evento, g.get("matcher"), h["command"]))
    return achados


class TestManifesto(unittest.TestCase):
    def test_le_pares_e_ignora_comentarios(self):
        r = inst.ler_manifesto("# c\n\nagents/a.md agents/a.md\nnucleo/CLAUDE.md CLAUDE.md\n")
        self.assertEqual(r, [("agents/a.md", "agents/a.md"), ("nucleo/CLAUDE.md", "CLAUDE.md")])

    def test_recusa_destino_proibido(self):
        for ruim in ("local/x.md", "rules/maquina.md", "Rules/x.md", "./local/x", "rules\\x.md", "local",
                     "settings.json", "memory/x.md", "backups/x", "projects/x", "../fora.md", "/abs/x.md",
                     "C:/x.md", "a/../local/x.md", ".credentials.json"):
            with self.subTest(ruim=ruim):
                with self.assertRaises(inst.ErroInstalacao):
                    inst.ler_manifesto(f"hooks/x.py {ruim}\n")

    def test_recusa_origem_fora_do_repo_e_linha_mal_formada_e_duplicado(self):
        for texto in ("../x.py hooks/x.py\n", "/etc/passwd hooks/x.py\n", "so-uma-coluna\n", "a b c\n",
                      "a.py hooks/x.py\nb.py hooks/x.py\n"):
            with self.subTest(texto=texto):
                with self.assertRaises(inst.ErroInstalacao):
                    inst.ler_manifesto(texto)

    def test_manifesto_do_repo_e_valido_e_completo(self):
        pares = inst.ler_manifesto((RAIZ / "MANIFESTO.txt").read_text(encoding="utf-8"))
        for origem, destino in pares:
            self.assertTrue((RAIZ / origem).is_file(), origem)
            self.assertFalse(destino.split("/")[0] in ("local", "rules"), destino)
        for _, _, script, _ in inst.HOOKS:
            self.assertIn(f"hooks/{script}.py", [d for _, d in pares], script)


class TestComandoHook(unittest.TestCase):
    def test_linux(self):
        c = inst.comando_hook("/usr/bin/python3", "/home/u/.claude/hooks/x.py", "Linux")
        self.assertEqual(c, "'/usr/bin/python3' -X utf8 '/home/u/.claude/hooks/x.py'")

    def test_linux_com_espaco_entre_aspas(self):
        c = inst.comando_hook("/usr/bin/python3", "/home/u/meu dir/.claude/hooks/x.py", "Linux")
        self.assertEqual(c, "'/usr/bin/python3' -X utf8 '/home/u/meu dir/.claude/hooks/x.py'")

    def test_windows_barras_normais_aspas_sempre_e_sem_shell_unix(self):
        c = inst.comando_hook("C:\\Python312\\python.exe", "C:\\Users\\Maria\\.claude\\hooks\\x.py", "Windows")
        self.assertEqual(c, '"C:/Python312/python.exe" -X utf8 "C:/Users/Maria/.claude/hooks/x.py"')

    def test_windows_com_espaco_entre_aspas_duplas(self):
        c = inst.comando_hook("C:\\Program Files\\Python312\\python.exe",
                              "C:\\Users\\Maria Silva\\.claude\\hooks\\x.py", "Windows")
        self.assertEqual(c, '"C:/Program Files/Python312/python.exe" -X utf8 "C:/Users/Maria Silva/.claude/hooks/x.py"')

    def test_aspas_sempre_mesmo_sem_espaco_e_aspa_dentro_do_caminho_nao_escapa(self):
        for sistema, py, cam in (("Linux", "/usr/bin/python3", "/home/u/.claude/hooks/x.py"),
                                 ("Windows", "C:\\Py\\python.exe", "C:\\Users\\u\\.claude\\hooks\\x.py")):
            c = inst.comando_hook(py, cam, sistema)
            self.assertIn(c[0], "'\"", (sistema, c))
            self.assertRegex(c, r"""^(['"]).+\1 -X utf8 (['"]).+\2$""")
        c = inst.comando_hook("/usr/bin/python3", "/home/o'brien/.claude/hooks/x.py", "Linux")
        self.assertEqual(shlex.split(c), ["/usr/bin/python3", "-X", "utf8", "/home/o'brien/.claude/hooks/x.py"])

    def test_nenhum_comando_tem_shell_unix_nem_til(self):
        for sistema, py, cam in (("Linux", "/usr/bin/python3", "/home/u/.claude/hooks/x.py"),
                                 ("Windows", "C:\\Py\\python.exe", "C:\\Users\\u\\.claude\\hooks\\x.py")):
            c = inst.comando_hook(py, cam, sistema)
            for proibido in ("~", "test -r", "env ", "&&", "||", "$", "\\"):
                self.assertNotIn(proibido, c, (sistema, proibido))


class TestHooksNoSettings(unittest.TestCase):
    def comando(self, script):
        return f"/usr/bin/python3 -X utf8 /h/.claude/hooks/{script}.py"

    def test_acrescenta_e_e_idempotente(self):
        s1, add1 = inst.acrescentar_hooks({}, self.comando)
        self.assertEqual(len(add1), len(inst.HOOKS))
        s2, add2 = inst.acrescentar_hooks(s1, self.comando)
        self.assertEqual(add2, [])
        self.assertEqual(s1, s2)

    def test_preserva_alheios_chaves_e_ordem(self):
        base = {"env": {"A": "1"}, "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "alheio.sh"}]}]},
                "model": "x"}
        orig = copy.deepcopy(base)
        novo, _ = inst.acrescentar_hooks(base, self.comando)
        self.assertEqual(base, orig, "não pode alterar o dicionário recebido")
        self.assertEqual(list(novo)[:3], ["env", "hooks", "model"])
        self.assertEqual(novo["env"], {"A": "1"})
        self.assertEqual(novo["hooks"]["Stop"][0], orig["hooks"]["Stop"][0])

    def test_reconhece_comando_antigo_da_vps_pelo_nome_do_script(self):
        base = montar_ambiente_settings = {
            "hooks": {"UserPromptSubmit": [{"hooks": [{"type": "command", "command":
                "test -r /home/x/.claude/hooks/projeto-citado.py && env X=1 "
                "python3 -I /home/x/.claude/hooks/projeto-citado.py || exit 0"}]}]}}
        novo, add = inst.acrescentar_hooks(base, self.comando)
        self.assertNotIn(("UserPromptSubmit", None, "projeto-citado"), [(e, m, s) for e, m, s in add])
        self.assertEqual(len(comandos_do_hook(novo, "projeto-citado.py")), 1)

    def test_nome_parecido_nao_conta_como_presente(self):
        base = {"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [
            {"type": "command", "command": "python3 /x/meu-aviso-risco.py"},
            {"type": "command", "command": "python3 /x/aviso-risco.pyc"}]}]}}
        _, add = inst.acrescentar_hooks(base, self.comando)
        self.assertIn(("PreToolUse", "Bash|PowerShell", "aviso-risco"), add)

    def test_matcher_diferente_e_hook_diferente(self):
        s, _ = inst.acrescentar_hooks({}, self.comando)
        achados = comandos_do_hook(s, "guarda-producao.py")
        self.assertEqual(sorted(m for _, m, _ in achados), sorted(["Bash", "Edit|Write|MultiEdit|NotebookEdit"]))

    def test_aviso_risco_cobre_bash_e_powershell(self):
        s, _ = inst.acrescentar_hooks({}, self.comando)
        self.assertEqual([m for _, m, _ in comandos_do_hook(s, "aviso-risco.py")], ["Bash|PowerShell"])

    def test_aviso_risco_antigo_so_em_bash_ganha_so_o_que_falta(self):
        base = {"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [
            {"type": "command", "command": "python3 /h/.claude/hooks/aviso-risco.py"}]}]}}
        novo, add = inst.acrescentar_hooks(base, self.comando)
        self.assertIn(("PreToolUse", "PowerShell", "aviso-risco"), add)
        self.assertEqual(sorted(m for _, m, _ in comandos_do_hook(novo, "aviso-risco.py")), ["Bash", "PowerShell"])
        _, de_novo = inst.acrescentar_hooks(novo, self.comando)
        self.assertNotIn("aviso-risco", [s for _, _, s in de_novo])

    def test_matcher_vazio_ou_curinga_ja_cobre_tudo(self):
        for m in (None, "", "*", ".*"):
            g = {"hooks": [{"type": "command", "command": "python3 /h/hooks/aviso-risco.py"}]}
            if m is not None:
                g["matcher"] = m
            _, add = inst.acrescentar_hooks({"hooks": {"PreToolUse": [g]}}, self.comando)
            self.assertNotIn("aviso-risco", [s for _, _, s in add], m)

    def test_sessionstart_tem_startup_e_compact_clear(self):
        s, _ = inst.acrescentar_hooks({}, self.comando)
        self.assertEqual([m for _, m, _ in comandos_do_hook(s, "kit_versao_aviso.py")], ["startup"])
        self.assertEqual([m for _, m, _ in comandos_do_hook(s, "reinjetar_estado.py")], ["compact|clear"])

    def test_timeouts(self):
        s, _ = inst.acrescentar_hooks({}, self.comando)
        for g in s["hooks"]["Stop"]:
            for h in g["hooks"]:
                self.assertEqual(h["timeout"], 10)
        for g in s["hooks"]["PreToolUse"]:
            for h in g["hooks"]:
                self.assertEqual(h["timeout"], 5)

    def test_hooks_com_formato_estranho_aborta(self):
        for ruim in ({"hooks": []}, {"hooks": {"Stop": {}}}, {"hooks": {"Stop": ["x"]}}):
            with self.subTest(ruim=ruim):
                with self.assertRaises(inst.ErroInstalacao):
                    inst.acrescentar_hooks(ruim, self.comando)


class TestInstalacao(unittest.TestCase):
    def rodar(self, home, *args, repo=None, **kw):
        return rodar((repo or RAIZ) / "instalar.py", *args, home=home, timeout=kw.pop("timeout", 120), **kw)

    def test_sem_aplicar_nao_altera_nada(self):
        with casa_falsa() as (home, claude):
            montar_ambiente(claude)
            antes = snapshot(claude)
            r = self.rodar(home)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertEqual(snapshot(claude), antes)
            self.assertFalse((claude / "backups").exists())
            self.assertIn("Simulação", r.stdout)
            self.assertIn("nada foi alterado", r.stdout)
            self.assertIn("--aplicar", r.stdout)
            self.assertIn("agents/dev.md", r.stdout)  # o que substitui aparece

    def test_ambiente_limpo_instala_tudo(self):
        with casa_falsa() as (home, claude):
            r = self.rodar(home, "--aplicar", "--canal", "v4", "--origem", "dono/repo")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            for origem, destino in inst.ler_manifesto((RAIZ / "MANIFESTO.txt").read_text(encoding="utf-8")):
                self.assertEqual((claude / destino).read_bytes(), (RAIZ / origem).read_bytes(), destino)
            self.assertEqual((claude / "kit-versao").read_text().strip(), VERSAO)
            self.assertEqual((claude / "kit" / "canal").read_text().strip(), "v4")
            self.assertEqual((claude / "kit" / "origem").read_text().strip(), "dono/repo")
            self.assertEqual((claude / "kit" / "clone").read_text().strip(), RAIZ.as_posix())
            s = json.loads((claude / "settings.json").read_text(encoding="utf-8"))
            for _, _, script, _ in inst.HOOKS:
                self.assertTrue(comandos_do_hook(s, f"{script}.py"), script)
            for _, _, c in comandos_do_hook(s, ".py"):
                self.assertNotIn("~", c)
                self.assertEqual(shlex.split(c)[0], sys.executable, c)
                self.assertIn(claude.as_posix(), c)
            self.assertFalse((claude / "rules").exists())
            self.assertFalse((claude / "local").exists())
            self.assertIn("Primeira vez nesta máquina: rode python3 ~/.claude/kit/perfil.py (ou /kit-perfil)", r.stdout)
            self.assertIn("perfil preservado", r.stdout)
            self.assertEqual(len(list((claude / "backups").glob("kit-*/manifesto.json"))), 1)

    def test_segunda_vez_nao_muda_nada(self):
        with casa_falsa() as (home, claude):
            self.rodar(home, "--aplicar", "--canal", "v4")
            antes = snapshot(claude)
            backups = sorted((claude / "backups").iterdir())
            r = self.rodar(home, "--aplicar", "--canal", "v4")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("Já está em dia", r.stdout)
            self.assertNotIn("Primeira vez", r.stdout)
            self.assertEqual(snapshot(claude), antes)
            self.assertEqual(sorted((claude / "backups").iterdir()), backups)
            s = json.loads((claude / "settings.json").read_text(encoding="utf-8"))
            self.assertEqual(len(comandos_do_hook(s, "aviso-risco.py")), 1)
            self.assertEqual(len(comandos_do_hook(s, "guarda-producao.py")), 2)

    def test_preserva_perfil_alheios_e_nao_duplica_hook_da_vps(self):
        with casa_falsa() as (home, claude):
            antes_cfg = montar_ambiente(claude)
            perfil = {k: v for k, v in snapshot(claude).items() if k.startswith(("rules/", "local/", "memory/"))}
            r = self.rodar(home, "--aplicar")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            depois = snapshot(claude)
            for k, v in perfil.items():
                self.assertEqual(depois[k], v, k)
            self.assertEqual(depois["agents/meu-agente.md"], b"# meu agente\n")
            self.assertEqual(depois["skills/minha/SKILL.md"], b"minha skill\n")
            s = json.loads((claude / "settings.json").read_text(encoding="utf-8"))
            for chave in ("env", "model"):
                self.assertEqual(s[chave], antes_cfg[chave])
            self.assertEqual(s["permissions"]["allow"], antes_cfg["permissions"]["allow"])
            self.assertEqual(s["permissions"]["deny"][:1], antes_cfg["permissions"]["deny"])  # o do dono continua primeiro
            self.assertEqual(s["hooks"]["UserPromptSubmit"][0], antes_cfg["hooks"]["UserPromptSubmit"][0])
            self.assertEqual(comandos_do_hook(s, "freio-pausa.py"), [])  # aposentado: o registro antigo sai
            self.assertEqual(sorted(m for _, m, _ in comandos_do_hook(s, "aviso-risco.py")), ["Bash", "PowerShell"])
            self.assertIn("outro-hook.py", json.dumps(s))
            self.assertEqual(depois["agents/dev.md"], (RAIZ / "agents" / "dev.md").read_bytes())

    def test_instalar_e_voltar_deixa_tudo_igual(self):
        with casa_falsa() as (home, claude):
            montar_ambiente(claude)
            (claude / "CLAUDE.md").write_text("# meu claude\nregra minha\n", encoding="utf-8")
            antes = snapshot(claude)
            r = self.rodar(home, "--aplicar")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertNotEqual(snapshot(claude), antes)
            r = self.rodar(home, "--voltar", "--aplicar")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertEqual(snapshot(claude), antes)
            self.assertIn("Voltei", r.stdout)
            novos = list((claude / "backups").glob("kit-*/novos/hooks/projeto-citado.py"))
            self.assertEqual(len(novos), 1, "o que foi criado vai para novos/, nada é apagado")

    def test_voltar_em_ambiente_limpo_e_voltar_duas_vezes(self):
        with casa_falsa() as (home, claude):
            antes = snapshot(claude)
            self.rodar(home, "--aplicar")
            self.assertEqual(self.rodar(home, "--voltar", "--aplicar").returncode, 0)
            self.assertEqual(snapshot(claude), antes)
            r = self.rodar(home, "--voltar", "--aplicar")
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("Nenhum backup", r.stdout)

    def test_voltar_pasta_indicada_e_sem_backup(self):
        with casa_falsa() as (home, claude):
            r = self.rodar(home, "--voltar", "--aplicar")
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("Nenhum backup", r.stdout)
            self.rodar(home, "--aplicar")
            pasta = next((claude / "backups").glob("kit-*"))
            r = self.rodar(home, "--voltar", str(pasta), "--aplicar")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            r = self.rodar(home, "--voltar", str(claude / "nao-existe"), "--aplicar")
            self.assertNotEqual(r.returncode, 0)

    def test_voltar_guarda_o_que_o_dono_mudou_depois(self):
        with casa_falsa() as (home, claude):
            self.rodar(home, "--aplicar")
            (claude / "agents" / "dev.md").write_text("mudei depois\n", encoding="utf-8")
            self.rodar(home, "--voltar", "--aplicar")
            guardado = list((claude / "backups").glob("kit-*/novos/agents/dev.md"))
            self.assertEqual(len(guardado), 1)
            self.assertEqual(guardado[0].read_text(encoding="utf-8"), "mudei depois\n")

    def test_settings_invalido_aborta_sem_mudar_nada(self):
        with casa_falsa() as (home, claude):
            (claude / "settings.json").write_text("{ isto nao e json", encoding="utf-8")
            antes = snapshot(claude)
            r = self.rodar(home, "--aplicar")
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("settings.json", r.stdout)
            self.assertIn("inválido", r.stdout)
            self.assertEqual(snapshot(claude), antes)
            self.assertFalse((claude / "backups").exists())
            # a simulação também avisa
            r = self.rodar(home)
            self.assertNotEqual(r.returncode, 0)

    def test_hook_quebrado_aborta_sem_mudar_nada(self):
        with tempfile.TemporaryDirectory() as t, casa_falsa() as (home, claude):
            repo = Path(t) / "repo"
            copiar_repo(repo)
            (repo / "hooks" / "guarda-docs.py").write_text("import sys\nsys.exit(1)\n", encoding="utf-8")
            antes = snapshot(claude)
            r = self.rodar(home, "--aplicar", repo=repo)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("guarda-docs", r.stdout)
            self.assertEqual(snapshot(claude), antes)

    def test_hook_lento_aborta(self):
        with tempfile.TemporaryDirectory() as t, casa_falsa() as (home, claude):
            repo = Path(t) / "repo"
            copiar_repo(repo)
            (repo / "hooks" / "guarda-docs.py").write_text("import time\ntime.sleep(8)\n", encoding="utf-8")
            inicio = time.time()
            r = self.rodar(home, "--aplicar", repo=repo)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("guarda-docs", r.stdout)
            self.assertLess(time.time() - inicio, 30)
            self.assertEqual(snapshot(claude), {})

    def test_origem_do_manifesto_faltando_aborta(self):
        with tempfile.TemporaryDirectory() as t, casa_falsa() as (home, claude):
            repo = Path(t) / "repo"
            copiar_repo(repo)
            (repo / "agents" / "dev.md").unlink()
            r = self.rodar(home, "--aplicar", repo=repo)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("agents/dev.md", r.stdout)
            self.assertEqual(snapshot(claude), {})

    def test_manifesto_com_destino_em_local_aborta(self):
        with tempfile.TemporaryDirectory() as t, casa_falsa() as (home, claude):
            repo = Path(t) / "repo"
            copiar_repo(repo)
            with open(repo / "MANIFESTO.txt", "a", encoding="utf-8") as f:
                f.write("agents/dev.md rules/maquina.md\n")
            r = self.rodar(home, "--aplicar", repo=repo)
            self.assertNotEqual(r.returncode, 0)
            self.assertFalse((claude / "rules").exists())

    def test_claude_md_com_regras_da_maquina_nao_e_substituido(self):
        with casa_falsa() as (home, claude):
            (claude / "CLAUDE.md").write_text("# meu\n\n## Regras desta máquina\n- so eu libero\n\n## Outro\nx\n",
                                              encoding="utf-8")
            antes = (claude / "CLAUDE.md").read_bytes()
            r = self.rodar(home, "--aplicar")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertEqual((claude / "CLAUDE.md").read_bytes(), antes)
            self.assertIn("Regras desta máquina", r.stdout)
            self.assertTrue((claude / "agents" / "dev.md").exists())

    def test_claude_md_com_a_marca_do_kit_e_substituido_com_backup(self):
        with casa_falsa() as (home, claude):
            (claude / "CLAUDE.md").write_text("<!-- claude-kit v4 antigo -->\n# velho\n", encoding="utf-8")
            self.rodar(home, "--aplicar")
            self.assertEqual((claude / "CLAUDE.md").read_bytes(), (RAIZ / "nucleo" / "CLAUDE.md").read_bytes())
            copia = next((claude / "backups").glob("kit-*/arquivos/CLAUDE.md"))
            self.assertEqual(copia.read_text(encoding="utf-8"), "<!-- claude-kit v4 antigo -->\n# velho\n")

    def test_claude_md_que_nao_e_do_kit_nao_e_substituido_e_avisa(self):
        for conteudo in ("# velho\n", "# meu\n\nregra minha\n", "x"):
            with self.subTest(conteudo=conteudo), casa_falsa() as (home, claude):
                (claude / "CLAUDE.md").write_text(conteudo, encoding="utf-8")
                sim = self.rodar(home)
                self.assertIn("NÃO substituo CLAUDE.md", sim.stdout)
                r = self.rodar(home, "--aplicar")
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertEqual((claude / "CLAUDE.md").read_text(encoding="utf-8"), conteudo)
                self.assertIn("não substituí CLAUDE.md", r.stdout)
                self.assertTrue((claude / "agents" / "dev.md").exists())

    def test_guia_de_design_preenchido_pelo_dono_nao_e_substituido(self):
        rel = "skills/frontend/guia-design.md"
        with casa_falsa() as (home, claude), tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            copiar_repo(repo)
            self.assertEqual(self.rodar(home, "--aplicar", repo=repo).returncode, 0)
            with open(repo / rel, "a", encoding="utf-8") as f:
                f.write("\nseção nova do kit\n")
            self.assertEqual(self.rodar(home, "--aplicar", repo=repo).returncode, 0)
            self.assertIn("seção nova do kit", (claude / rel).read_text(encoding="utf-8"), "sem edição do dono, atualiza")
            with open(claude / rel, "a", encoding="utf-8") as f:
                f.write("\nCor principal: azul\n")
            preenchido = (claude / rel).read_bytes()
            with open(repo / rel, "a", encoding="utf-8") as f:
                f.write("\noutra seção nova\n")
            for vez in (1, 2):  # a marca do que o kit instalou não pode passar a ser a do arquivo do dono
                with self.subTest(vez=vez):
                    r = self.rodar(home, "--aplicar", repo=repo)
                    self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                    self.assertIn(f"não substituí {rel}", r.stdout)
                    self.assertEqual((claude / rel).read_bytes(), preenchido)

    def test_link_simbolico_no_destino_aborta(self):
        with casa_falsa() as (home, claude):
            (claude / "agents").mkdir()
            alvo = home / "fora.md"
            alvo.write_text("fora\n", encoding="utf-8")
            try:
                (claude / "agents" / "dev.md").symlink_to(alvo)
            except OSError:
                self.skipTest("sem link simbólico")
            r = self.rodar(home, "--aplicar")
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("link", r.stdout)
            self.assertEqual(alvo.read_text(encoding="utf-8"), "fora\n")

    def test_pasta_pai_que_e_link_simbolico_aborta_e_nao_escreve_fora(self):
        for pasta in ("agents", "hooks", "skills/ficha-ferramenta"):
            with self.subTest(pasta=pasta), casa_falsa() as (home, claude):
                fora = home / "fora"
                fora.mkdir()
                (claude / Path(pasta).parent).mkdir(parents=True, exist_ok=True)
                try:
                    (claude / pasta).symlink_to(fora, target_is_directory=True)
                except OSError:
                    self.skipTest("sem link simbólico")
                r = self.rodar(home, "--aplicar")
                self.assertNotEqual(r.returncode, 0, r.stdout)
                self.assertIn("link", r.stdout)
                self.assertEqual(list(fora.iterdir()), [], "escreveu através do link")
                self.assertFalse((claude / "kit-versao").exists())

    def test_o_proprio_destino_pode_ser_link_para_dotfiles(self):
        with casa_falsa() as (home, claude):
            real = home / "dotfiles-claude"
            real.mkdir()
            claude.rmdir()
            try:
                claude.symlink_to(real, target_is_directory=True)
            except OSError:
                self.skipTest("sem link simbólico")
            r = self.rodar(home, "--aplicar")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertTrue((real / "kit-versao").exists())

    def test_python_indicado_vai_para_o_comando_e_python_invalido_aborta(self):
        with casa_falsa() as (home, claude):
            r = self.rodar(home, "--aplicar", "--python", str(claude / "nao-existe" / "python"))
            self.assertNotEqual(r.returncode, 0)
            self.assertEqual(snapshot(claude), {})
            r = self.rodar(home, "--aplicar", "--python", sys.executable)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_canal_e_origem_padrao_sem_git(self):
        with tempfile.TemporaryDirectory() as t, casa_falsa() as (home, claude):
            repo = Path(t) / "repo"
            copiar_repo(repo)
            r = self.rodar(home, "--aplicar", repo=repo)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertFalse((claude / "kit" / "origem").exists())
            self.assertEqual((claude / "kit" / "canal").read_text().strip(), "main")

    def test_destino_pelo_argumento(self):
        with tempfile.TemporaryDirectory() as t, casa_falsa() as (home, claude):
            outro = Path(t) / "outro-claude"
            r = self.rodar(home, "--aplicar", "--destino", str(outro))
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertTrue((outro / "agents" / "dev.md").exists())
            self.assertEqual(snapshot(claude), {})

    def test_o_instalado_roda_e_o_aviso_de_versao_le_o_que_foi_gravado(self):
        with casa_falsa() as (home, claude):
            self.rodar(home, "--aplicar", "--canal", "v4")
            r = rodar(claude / "hooks" / "kit_versao_aviso.py", home=home, entrada="")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(r.stdout, "")  # sem cache e sem origem: calado


class TestVoltar(unittest.TestCase):
    def rodar(self, home, *args, repo=None, **kw):
        return rodar(INSTALAR if repo is None else Path(repo) / "instalar.py", *args, home=home, **kw)

    def test_voltar_sem_aplicar_so_simula(self):
        with casa_falsa() as (home, claude):
            montar_ambiente(claude)
            self.rodar(home, "--aplicar")
            instalado = snapshot(claude)
            r = self.rodar(home, "--voltar")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("Simulação", r.stdout)
            self.assertIn('--voltar "', r.stdout)
            self.assertIn('" --aplicar', r.stdout)
            self.assertNotIn("Voltei", r.stdout)
            self.assertEqual(snapshot(claude), instalado)
            m = json.loads(next((claude / "backups").glob("kit-*/manifesto.json")).read_text(encoding="utf-8"))
            self.assertFalse(m["revertido"])
            self.assertEqual(self.rodar(home, "--voltar", "--aplicar").returncode, 0)  # e ainda dá para voltar de verdade

    def test_voltar_confere_o_hash_de_rules_local_e_memory(self):
        for pasta in ("rules", "local", "memory"):
            with self.subTest(pasta=pasta), casa_falsa() as (home, claude):
                montar_ambiente(claude)
                self.rodar(home, "--aplicar")
                original = inst.restaurar

                def restaurar_e_estraga(*a, **k):
                    original(*a, **k)
                    (claude / pasta / "intruso.md").write_text("x\n", encoding="utf-8")

                saida = io.StringIO()
                with mock.patch.dict(os.environ, env_falso(home), clear=True), redirect_stdout(saida), \
                        mock.patch.object(inst, "restaurar", restaurar_e_estraga):
                    codigo = inst.main(["--voltar", "--aplicar", "--destino", str(claude)])
                self.assertNotEqual(codigo, 0, saida.getvalue())
                self.assertIn(pasta + "/", saida.getvalue())

    def test_voltar_preserva_o_modo_original_do_settings_e_dos_arquivos(self):
        with casa_falsa() as (home, claude):
            montar_ambiente(claude)
            os.chmod(claude / "settings.json", 0o664)
            os.chmod(claude / "agents" / "dev.md", 0o640)
            self.rodar(home, "--aplicar")
            self.rodar(home, "--voltar", "--aplicar")
            self.assertEqual((claude / "settings.json").stat().st_mode & 0o777, 0o664)
            self.assertEqual((claude / "agents" / "dev.md").stat().st_mode & 0o777, 0o640)

    def test_aplicar_mantem_o_modo_do_settings_existente(self):
        with casa_falsa() as (home, claude):
            montar_ambiente(claude)
            os.chmod(claude / "settings.json", 0o664)
            self.rodar(home, "--aplicar")
            self.assertEqual((claude / "settings.json").stat().st_mode & 0o777, 0o664)

    def test_manifesto_de_backup_adulterado_e_recusado(self):
        for ruim in ("../fora.txt", "/etc/passwd", "rules/maquina.md", "local/perfil.md", "memory/MEMORY.md",
                     "settings.json", "a/../../fora.txt", "backups/x"):
            for campo in ("criados", "substituidos"):
                with self.subTest(ruim=ruim, campo=campo), casa_falsa() as (home, claude):
                    montar_ambiente(claude)
                    (home / "fora.txt").write_text("fora\n", encoding="utf-8")
                    self.rodar(home, "--aplicar")
                    arq = next((claude / "backups").glob("kit-*/manifesto.json"))
                    m = json.loads(arq.read_text(encoding="utf-8"))
                    m[campo].append(ruim)
                    arq.write_text(json.dumps(m), encoding="utf-8")
                    (arq.parent / "arquivos" / "rules").mkdir(parents=True, exist_ok=True)
                    (arq.parent / "arquivos" / "rules" / "maquina.md").write_text("trocado\n", encoding="utf-8")
                    antes = snapshot(claude)
                    for args in (("--voltar",), ("--voltar", "--aplicar")):
                        r = self.rodar(home, *args)
                        self.assertNotEqual(r.returncode, 0, r.stdout)
                        self.assertIn("manifesto", r.stdout.lower())
                    self.assertEqual(snapshot(claude), antes)
                    self.assertEqual((home / "fora.txt").read_text(encoding="utf-8"), "fora\n")

    def test_voltar_recusa_pasta_com_link_simbolico_no_caminho(self):
        with casa_falsa() as (home, claude):
            self.rodar(home, "--aplicar")
            fora = home / "fora"
            fora.mkdir()
            (fora / "dev.md").write_text("fora\n", encoding="utf-8")
            shutil.rmtree(claude / "agents")
            try:
                (claude / "agents").symlink_to(fora, target_is_directory=True)
            except OSError:
                self.skipTest("sem link simbólico")
            r = self.rodar(home, "--voltar", "--aplicar")
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("link", r.stdout)
            self.assertEqual((fora / "dev.md").read_text(encoding="utf-8"), "fora\n")


class TestTravaDeDuasInstalacoes(unittest.TestCase):
    def rodar(self, home, *args, **kw):
        return rodar(INSTALAR, *args, home=home, **kw)

    def test_trava_presente_recusa_sem_mudar_nada(self):
        for args in (("--aplicar",), ("--voltar", "--aplicar")):
            with self.subTest(args=args), casa_falsa() as (home, claude):
                if args[0] == "--voltar":
                    self.rodar(home, "--aplicar")
                trava = claude / inst.NOME_TRAVA
                trava.write_text("999999\n", encoding="utf-8")
                antes = snapshot(claude)
                r = self.rodar(home, *args)
                self.assertNotEqual(r.returncode, 0, r.stdout)
                self.assertIn("outra", r.stdout)
                self.assertEqual(snapshot(claude), antes)
                self.assertTrue(trava.exists(), "não pode apagar a trava dos outros")

    def test_simulacao_ignora_a_trava(self):
        with casa_falsa() as (home, claude):
            (claude / inst.NOME_TRAVA).write_text("1\n", encoding="utf-8")
            r = self.rodar(home)
            self.assertEqual(r.returncode, 0, r.stdout)
            self.assertIn("Simulação", r.stdout)

    def test_trava_velha_e_esquecida(self):
        with casa_falsa() as (home, claude):
            trava = claude / inst.NOME_TRAVA
            trava.write_text("1\n", encoding="utf-8")
            velho = time.time() - inst.TRAVA_VALIDADE_S - 60
            os.utime(trava, (velho, velho))
            r = self.rodar(home, "--aplicar")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertFalse(trava.exists())

    def test_trava_e_solta_no_fim_e_no_erro(self):
        with casa_falsa() as (home, claude):
            self.assertEqual(self.rodar(home, "--aplicar").returncode, 0)
            self.assertFalse((claude / inst.NOME_TRAVA).exists())
        with casa_falsa() as (home, claude):
            r = self.rodar(home, "--aplicar", "--python", str(claude / "nao-existe"))
            self.assertNotEqual(r.returncode, 0)
            self.assertFalse((claude / inst.NOME_TRAVA).exists())

    def test_segunda_instalacao_durante_a_primeira_e_recusada(self):
        with casa_falsa() as (home, claude):
            internos = []

            def segunda():
                saida = io.StringIO()
                with redirect_stdout(saida):
                    internos.append((inst.main(["--aplicar", "--destino", str(claude)]), saida.getvalue()))

            saida = io.StringIO()
            with mock.patch.dict(os.environ, env_falso(home), clear=True), redirect_stdout(saida):
                codigo = inst.main(["--aplicar", "--destino", str(claude)], _gancho=segunda)
            self.assertEqual(codigo, 0, saida.getvalue())
            self.assertEqual(len(internos), 1)
            self.assertNotEqual(internos[0][0], 0)
            self.assertIn("outra", internos[0][1])
            self.assertFalse((claude / inst.NOME_TRAVA).exists())


class TestNegacoesDeLeitura(unittest.TestCase):
    def rodar(self, home, *args, **kw):
        return rodar(INSTALAR, *args, home=home, **kw)

    def deny(self, claude):
        return json.loads((claude / "settings.json").read_text(encoding="utf-8"))["permissions"]["deny"]

    def test_acrescenta_negacao_de_leitura_de_env_e_ssh_sem_tirar_nada(self):
        with casa_falsa() as (home, claude):
            antes = montar_ambiente(claude)
            r = self.rodar(home, "--aplicar")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            deny = self.deny(claude)
            self.assertEqual(deny[0], antes["permissions"]["deny"][0])
            for regra in inst.NEGACOES_LEITURA:
                self.assertIn(regra, deny)
            joined = " ".join(deny)
            self.assertIn(".env", joined)
            self.assertIn(".ssh", joined)
            self.assertNotIn(".env.example", joined)
            s = json.loads((claude / "settings.json").read_text(encoding="utf-8"))
            self.assertEqual(s["permissions"]["allow"], antes["permissions"]["allow"])

    def test_settings_novo_ganha_a_negacao_e_segunda_vez_nao_duplica(self):
        with casa_falsa() as (home, claude):
            self.rodar(home, "--aplicar")
            deny = self.deny(claude)
            self.assertEqual(sorted(deny), sorted(inst.NEGACOES_LEITURA))
            self.assertEqual(self.rodar(home, "--aplicar").returncode, 0)
            self.assertEqual(self.deny(claude), deny)

    def test_so_negacao_faltando_ainda_conta_como_mudanca(self):
        with casa_falsa() as (home, claude):
            self.rodar(home, "--aplicar")
            arq = claude / "settings.json"
            s = json.loads(arq.read_text(encoding="utf-8"))
            s["permissions"]["deny"] = []
            arq.write_text(json.dumps(s), encoding="utf-8")
            r = self.rodar(home, "--aplicar")
            self.assertNotIn("Já está em dia", r.stdout)
            self.assertEqual(sorted(self.deny(claude)), sorted(inst.NEGACOES_LEITURA))

    def test_permissions_com_forma_estranha_aborta_sem_mexer(self):
        for ruim in ({"permissions": "x"}, {"permissions": {"deny": "x"}}, {"permissions": []}):
            with self.subTest(ruim=ruim), casa_falsa() as (home, claude):
                (claude / "settings.json").write_text(json.dumps(ruim), encoding="utf-8")
                antes = snapshot(claude)
                r = self.rodar(home, "--aplicar")
                self.assertNotEqual(r.returncode, 0)
                self.assertEqual(snapshot(claude), antes)

    def test_simulacao_mostra_as_negacoes(self):
        with casa_falsa() as (home, claude):
            r = self.rodar(home)
            self.assertIn("Read(", r.stdout)
            self.assertFalse((claude / "settings.json").exists())

    def test_voltar_tira_as_negacoes(self):
        with casa_falsa() as (home, claude):
            montar_ambiente(claude)
            antes = snapshot(claude)
            self.rodar(home, "--aplicar")
            self.rodar(home, "--voltar", "--aplicar")
            self.assertEqual(snapshot(claude), antes)


class TestNomesDeDestinoDoWindows(unittest.TestCase):
    """Windows tira ponto e espaço do fim do nome e trata ':' como fluxo alternativo (arquivo.txt:escondido)."""

    def test_recusa_ponto_ou_espaco_no_fim_e_dois_pontos(self):
        for ruim in ("agents/x.md.", "agents/x.md ", "agents./x.md", "agents /x.md", "agents/x.md:fluxo",
                     "agents/x:y.md", "hooks/aviso-risco.py::$DATA", "a/b. /c.md", "agents/x..", "agents/x. "):
            with self.subTest(ruim=ruim):
                with self.assertRaises(inst.ErroInstalacao):
                    inst._destino_valido(ruim)

    def test_continua_aceitando_nomes_normais(self):
        for bom in ("agents/dev.md", "hooks/aviso-risco.py", "skills/kit-perfil/SKILL.md", "./agents/dev.md", "kit/canal",
                    "agents/.oculto", "agents/a.b.c"):
            with self.subTest(bom=bom):
                self.assertTrue(inst._destino_valido(bom))

    def test_manifesto_do_backup_com_nome_assim_e_recusado(self):
        for ruim in ("agents/x.md.", "agents/x.md:fluxo"):
            with self.subTest(ruim=ruim):
                with self.assertRaises(inst.ErroInstalacao):
                    inst._conferir_manifesto_do_backup({"criados": [ruim], "substituidos": []}, "/tmp/nada")


class TestVoltarSoDeBackupsDoKit(unittest.TestCase):
    def rodar(self, home, *args, **kw):
        return rodar(INSTALAR, *args, home=home, **kw)

    def instalar(self, home, claude):
        montar_ambiente(claude)
        self.rodar(home, "--aplicar")
        return next((claude / "backups").glob("kit-*"))

    def test_pasta_fora_de_backups_e_recusada_mesmo_com_manifesto_valido(self):
        with casa_falsa() as (home, claude):
            bk = self.instalar(home, claude)
            fora = home / "fora" / "kit-20260101-000000"
            shutil.copytree(bk, fora)
            for args in (("--voltar", str(fora)), ("--voltar", str(fora), "--aplicar")):
                antes = snapshot(claude)
                r = self.rodar(home, *args)
                self.assertNotEqual(r.returncode, 0, r.stdout)
                self.assertIn("backups", r.stdout)
                self.assertEqual(snapshot(claude), antes)

    def test_pasta_com_nome_que_nao_e_de_backup_do_kit_e_recusada(self):
        with casa_falsa() as (home, claude):
            bk = self.instalar(home, claude)
            for nome in ("meu-backup", "kit-x", "kit-20260101", "outro-20260101-000000"):
                copia = claude / "backups" / nome
                shutil.copytree(bk, copia)
                r = self.rodar(home, "--voltar", str(copia), "--aplicar")
                self.assertNotEqual(r.returncode, 0, nome)
                self.assertIn("backups/kit-", r.stdout.replace("\\", "/"), nome)

    def test_caminho_com_ponto_ponto_ou_relativo_que_sai_e_recusado(self):
        with casa_falsa() as (home, claude):
            bk = self.instalar(home, claude)
            fora = home / "kit-20260101-000000"
            shutil.copytree(bk, fora)
            for pedido in (str(claude / "backups" / ".." / ".." / "kit-20260101-000000"),
                           "../../kit-20260101-000000", "..", ".", str(claude / "backups")):
                r = self.rodar(home, "--voltar", pedido, "--aplicar")
                self.assertNotEqual(r.returncode, 0, pedido)

    def test_backup_que_e_link_simbolico_e_recusado(self):
        with casa_falsa() as (home, claude):
            bk = self.instalar(home, claude)
            fora = home / "fora"
            shutil.copytree(bk, fora)
            alvo = claude / "backups" / "kit-20260101-000000"
            try:
                alvo.symlink_to(fora, target_is_directory=True)
            except OSError:
                self.skipTest("sem link simbólico")
            r = self.rodar(home, "--voltar", str(alvo), "--aplicar")
            self.assertNotEqual(r.returncode, 0)

    def test_nome_curto_e_pasta_do_backup_valida_continuam_valendo(self):
        with casa_falsa() as (home, claude):
            bk = self.instalar(home, claude)
            r = self.rodar(home, "--voltar", bk.name)  # só o nome, relativo a backups/
            self.assertEqual(r.returncode, 0, r.stdout)
            r = self.rodar(home, "--voltar", str(bk))
            self.assertEqual(r.returncode, 0, r.stdout)
            r = self.rodar(home, "--voltar", str(bk), "--aplicar")
            self.assertEqual(r.returncode, 0, r.stdout)


class TestSimulacaoDaVolta(unittest.TestCase):
    def rodar(self, home, *args, **kw):
        return rodar(INSTALAR, *args, home=home, **kw)

    def preparar(self, home, claude):
        montar_ambiente(claude)
        (claude / "hooks").mkdir()
        (claude / "hooks" / "aviso-risco.py").write_text("# meu hook antigo\n", encoding="utf-8")
        self.rodar(home, "--aplicar")
        return next((claude / "backups").glob("kit-*"))

    def test_mostra_o_diff_do_settings_e_dos_hooks(self):
        with casa_falsa() as (home, claude):
            self.preparar(home, claude)
            antes = snapshot(claude)
            r = self.rodar(home, "--voltar")
            self.assertEqual(r.returncode, 0, r.stdout)
            self.assertEqual(snapshot(claude), antes)
            out = r.stdout
            self.assertIn("settings.json", out)
            self.assertRegex(out, r"(?m)^\s+[-+].*(projeto-citado|PowerShell|Read\()")  # linha do diff do settings
            self.assertIn("hooks/aviso-risco.py", out)
            self.assertIn("# meu hook antigo", out)  # diff do hook que volta

    def test_imprime_a_pasta_no_comando_para_voltar(self):
        with casa_falsa() as (home, claude):
            bk = self.preparar(home, claude)
            r = self.rodar(home, "--voltar")
            self.assertIn(f'--voltar "{bk}" --aplicar', r.stdout)

    def test_comando_impresso_funciona_com_pasta_com_espaco(self):
        with casa_falsa() as (home, claude):
            bk = self.preparar(home, claude)
            r = self.rodar(home, "--voltar", str(bk))
            linha = next(l for l in r.stdout.splitlines() if "--voltar" in l and "--aplicar" in l)
            pasta = linha.split('--voltar "', 1)[1].split('" --aplicar', 1)[0]
            self.assertEqual(Path(pasta), bk)


class TestRestaurarRecusaLinkEUsaManifestoValidado(unittest.TestCase):
    def preparar(self):
        ctx = casa_falsa()
        home, claude = ctx.__enter__()
        self.addCleanup(ctx.__exit__, None, None, None)
        montar_ambiente(claude)
        r = rodar(INSTALAR, "--aplicar", home=home)
        self.assertEqual(r.returncode, 0, r.stdout)
        bk = next((claude / "backups").glob("kit-*"))
        m = json.loads((bk / "manifesto.json").read_text(encoding="utf-8"))
        return home, claude, bk, m

    def test_usa_o_manifesto_recebido_e_nao_le_o_arquivo_de_novo(self):
        home, claude, bk, m = self.preparar()
        (bk / "manifesto.json").write_text("isto não é json", encoding="utf-8")  # trocado depois da validação
        inst.restaurar(bk, claude, m, True)
        self.assertEqual((claude / "agents" / "dev.md").read_text(encoding="utf-8"), "# meu dev editado\n")

    def test_copia_do_backup_que_e_link_e_recusada(self):
        home, claude, bk, m = self.preparar()
        segredo = home / "segredo.txt"
        segredo.write_text("não copiar\n", encoding="utf-8")
        copia = bk / "arquivos" / "agents" / "dev.md"
        copia.unlink()
        try:
            copia.symlink_to(segredo)
        except OSError:
            self.skipTest("sem link simbólico")
        antes = snapshot(claude)
        with self.assertRaises(inst.ErroInstalacao):
            inst.restaurar(bk, claude, m, True)
        self.assertEqual(snapshot(claude), antes, "nada foi mexido antes de recusar")

    def test_arquivo_instalado_que_virou_link_e_recusado(self):
        home, claude, bk, m = self.preparar()
        fora = home / "fora.md"
        fora.write_text("fora\n", encoding="utf-8")
        (claude / "agents" / "dev.md").unlink()
        try:
            (claude / "agents" / "dev.md").symlink_to(fora)
        except OSError:
            self.skipTest("sem link simbólico")
        with self.assertRaises(inst.ErroInstalacao):
            inst.restaurar(bk, claude, m, True)
        self.assertEqual(fora.read_text(encoding="utf-8"), "fora\n")

    def test_criado_que_virou_link_e_recusado(self):
        home, claude, bk, m = self.preparar()
        rel = m["criados"][0]
        alvo = claude / rel
        fora = home / "fora.md"
        fora.write_text("fora\n", encoding="utf-8")
        alvo.unlink()
        try:
            alvo.symlink_to(fora)
        except OSError:
            self.skipTest("sem link simbólico")
        with self.assertRaises(inst.ErroInstalacao):
            inst.restaurar(bk, claude, m, True)

    def test_pasta_novos_que_e_link_e_recusada(self):
        home, claude, bk, m = self.preparar()
        fora = home / "fora"
        fora.mkdir()
        try:
            (bk / "novos").symlink_to(fora, target_is_directory=True)
        except OSError:
            self.skipTest("sem link simbólico")
        with self.assertRaises(inst.ErroInstalacao):
            inst.restaurar(bk, claude, m, True)
        self.assertEqual(list(fora.iterdir()), [])


class TestVoltaGuardaOQueOdonoMudouDepois(unittest.TestCase):
    """Arquivo SUBSTITUÍDO pela instalação (existia antes) e editado depois: a volta guarda o atual em novos/.
    Mutação conferida à mão: trocar a condição `guardar_atual and ...` por `if False` faz estes testes falharem."""

    def rodar(self, home, *args, **kw):
        return rodar(INSTALAR, *args, home=home, **kw)

    def test_arquivo_substituido_e_editado_depois_vai_para_novos(self):
        with casa_falsa() as (home, claude):
            montar_ambiente(claude)  # agents/dev.md já existe: a instalação o SUBSTITUI
            self.rodar(home, "--aplicar")
            self.assertEqual((claude / "agents" / "dev.md").read_bytes(), (RAIZ / "agents" / "dev.md").read_bytes())
            (claude / "agents" / "dev.md").write_text("editei depois da instalação\n", encoding="utf-8")
            r = self.rodar(home, "--voltar", "--aplicar")
            self.assertEqual(r.returncode, 0, r.stdout)
            self.assertEqual((claude / "agents" / "dev.md").read_text(encoding="utf-8"), "# meu dev editado\n")
            guardado = list((claude / "backups").glob("kit-*/novos/agents/dev.md"))
            self.assertEqual(len(guardado), 1)
            self.assertEqual(guardado[0].read_text(encoding="utf-8"), "editei depois da instalação\n")

    def test_arquivo_substituido_e_intacto_nao_vai_para_novos(self):
        with casa_falsa() as (home, claude):
            montar_ambiente(claude)
            self.rodar(home, "--aplicar")
            self.rodar(home, "--voltar", "--aplicar")
            self.assertEqual(list((claude / "backups").glob("kit-*/novos/agents/dev.md")), [])

    def test_settings_editado_depois_vai_para_novos(self):
        with casa_falsa() as (home, claude):
            montar_ambiente(claude)
            self.rodar(home, "--aplicar")
            s = json.loads((claude / "settings.json").read_text(encoding="utf-8"))
            s["model"] = "mudei-depois"
            (claude / "settings.json").write_text(json.dumps(s), encoding="utf-8")
            r = self.rodar(home, "--voltar", "--aplicar")
            self.assertEqual(r.returncode, 0, r.stdout)
            guardado = list((claude / "backups").glob("kit-*/novos/settings.json"))
            self.assertEqual(len(guardado), 1)
            self.assertEqual(json.loads(guardado[0].read_text(encoding="utf-8"))["model"], "mudei-depois")
            self.assertEqual(json.loads((claude / "settings.json").read_text(encoding="utf-8"))["model"], "opus")

    def test_simulacao_avisa_que_o_atual_vai_para_novos(self):
        with casa_falsa() as (home, claude):
            montar_ambiente(claude)
            self.rodar(home, "--aplicar")
            (claude / "agents" / "dev.md").write_text("editei depois\n", encoding="utf-8")
            r = self.rodar(home, "--voltar")
            self.assertIn("o atual vai para novos/", r.stdout)


class TestNegacoesDeEnvComSufixo(unittest.TestCase):
    def test_cobre_os_sufixos_comuns_e_nao_o_exemplo(self):
        regras = " ".join(inst.NEGACOES_LEITURA)
        for suf in ("local", "production", "development", "staging", "test", "prod", "dev", "*.local"):
            self.assertIn(f".env.{suf}", regras, suf)
        for ok in ("example", "sample", "template", "dist"):
            self.assertNotIn(f".env.{ok}", regras, ok)
        self.assertNotIn(".env.*)", regras, "o curinga puro negaria também o .env.example (deny vence allow)")
        for r in inst.NEGACOES_LEITURA:
            self.assertTrue(r.startswith("Read(") and r.endswith(")"), r)


class TestRodada3Voltar(unittest.TestCase):
    """Rodada 3: --voltar sem pasta aplica o nome do backup, links nas subpastas de arquivos/ e novos/ e a
    mensagem do settings.json. Mutacao conferida: `mexeu = False` na simulacao do settings faz o 1o teste falhar."""

    def rodar(self, home, *args, **kw):
        return rodar(INSTALAR, *args, home=home, **kw)

    def test_simulacao_do_settings_diz_que_mudou_depois_da_instalacao(self):
        with casa_falsa() as (home, claude):
            montar_ambiente(claude)
            self.rodar(home, "--aplicar")
            r = self.rodar(home, "--voltar")
            self.assertIn("settings.json: devolve o de antes", r.stdout)
            linha = [l for l in r.stdout.splitlines() if "settings.json: devolve" in l][0]
            self.assertNotIn("mudou depois", linha, "settings intacto nao pode dizer que mudou")
            s = json.loads((claude / "settings.json").read_text(encoding="utf-8"))
            s["model"] = "mudei-depois"
            (claude / "settings.json").write_text(json.dumps(s), encoding="utf-8")
            r = self.rodar(home, "--voltar")
            linha = [l for l in r.stdout.splitlines() if "settings.json: devolve" in l][0]
            self.assertIn("(mudou depois da instalação: o atual vai para novos/)", linha)

    def test_simulacao_do_settings_criado_pelo_kit_tambem_avisa(self):
        with casa_falsa() as (home, claude):
            self.rodar(home, "--aplicar")  # sem settings antes: o kit cria
            (claude / "settings.json").write_text('{"model": "x"}', encoding="utf-8")
            r = self.rodar(home, "--voltar")
            linha = [l for l in r.stdout.splitlines() if "settings.json: move o criado" in l][0]
            self.assertIn("mudou depois da instalação", linha)

    def test_voltar_sem_pasta_ignora_pasta_com_nome_fora_do_padrao(self):
        with casa_falsa() as (home, claude):
            montar_ambiente(claude)
            self.rodar(home, "--aplicar")
            real = next((claude / "backups").glob("kit-*"))
            shutil.copytree(real, claude / "backups" / "kit-zzz")
            shutil.copytree(real, claude / "backups" / "kit-9999")
            r = self.rodar(home, "--voltar")
            self.assertEqual(r.returncode, 0, r.stdout)
            self.assertIn(real.name, r.stdout)
            self.assertNotIn("kit-zzz", r.stdout)
            self.assertNotIn("kit-9999", r.stdout)

    def test_voltar_sem_pasta_ignora_backup_que_e_link(self):
        with casa_falsa() as (home, claude):
            montar_ambiente(claude)
            self.rodar(home, "--aplicar")
            real = next((claude / "backups").glob("kit-*"))
            fora = home / "fora" / "kit-20990101-000000"
            fora.parent.mkdir()
            shutil.copytree(real, fora)
            try:
                (claude / "backups" / "kit-20990101-000000").symlink_to(fora, target_is_directory=True)
            except OSError:
                self.skipTest("sem link simbólico")
            r = self.rodar(home, "--voltar")
            self.assertEqual(r.returncode, 0, r.stdout)
            self.assertIn(real.name, r.stdout)
            self.assertNotIn("20990101", r.stdout)

    def test_subpasta_de_arquivos_que_e_link_aborta_sem_mexer(self):
        with casa_falsa() as (home, claude):
            montar_ambiente(claude)
            self.rodar(home, "--aplicar")
            backup = next((claude / "backups").glob("kit-*"))
            fora = home / "fora"
            shutil.move(str(backup / "arquivos" / "agents"), str(fora))
            try:
                (backup / "arquivos" / "agents").symlink_to(fora, target_is_directory=True)
            except OSError:
                self.skipTest("sem link simbólico")
            antes = snapshot(claude)
            r = self.rodar(home, "--voltar", "--aplicar")
            self.assertNotEqual(r.returncode, 0, r.stdout)
            self.assertIn("link", r.stdout)
            self.assertEqual(snapshot(claude), antes)

    def test_subpasta_de_novos_que_e_link_aborta_e_nao_escreve_fora(self):
        with casa_falsa() as (home, claude):
            montar_ambiente(claude)
            self.rodar(home, "--aplicar")
            backup = next((claude / "backups").glob("kit-*"))
            fora = home / "fora"
            fora.mkdir()
            (backup / "novos").mkdir(exist_ok=True)
            try:
                (backup / "novos" / "agents").symlink_to(fora, target_is_directory=True)
            except OSError:
                self.skipTest("sem link simbólico")
            antes = snapshot(claude)
            r = self.rodar(home, "--voltar", "--aplicar")
            self.assertNotEqual(r.returncode, 0, r.stdout)
            self.assertIn("link", r.stdout)
            self.assertEqual(list(fora.iterdir()), [], "escreveu através do link")
            self.assertEqual(snapshot(claude), antes)


class TestNegacoesDeEnvBackup(unittest.TestCase):
    def test_cobre_copias_comuns_de_env(self):
        regras = " ".join(inst.NEGACOES_LEITURA)
        for suf in ("bak", "backup", "old", "ci", "live"):
            self.assertIn(f"Read(//**/.env.{suf})", regras, suf)

    def test_settings_md_documenta_o_limite_da_lista(self):
        t = (RAIZ / "settings.md").read_text(encoding="utf-8")
        for suf in ("bak", "backup", "old", "ci", "live"):
            self.assertIn(f"`{suf}`", t)
        self.assertIn("fora da lista", t)
        self.assertIn("não é uma barreira completa", t)


class TestTravaDeHash(unittest.TestCase):
    def test_mudou_rules_durante_a_instalacao_desfaz_o_kit(self):
        with casa_falsa() as (home, claude):
            montar_ambiente(claude)
            antes = snapshot(claude)

            def estraga():
                (claude / "rules" / "maquina.md").write_text("alguem mexeu\n", encoding="utf-8")

            saida = io.StringIO()
            with mock.patch.dict(os.environ, env_falso(home), clear=True), redirect_stdout(saida):
                codigo = inst.main(["--aplicar", "--destino", str(claude)], _gancho=estraga)
            self.assertEqual(codigo, 3, saida.getvalue())
            self.assertIn("rules", saida.getvalue())
            depois = snapshot(claude)
            esperado = dict(antes)
            esperado["rules/maquina.md"] = b"alguem mexeu\n"
            self.assertEqual(depois, esperado)

    def test_mudou_local_ou_memory_durante_a_instalacao_tambem_desfaz_o_kit(self):
        for pasta in ("local", "memory"):
            with self.subTest(pasta=pasta), casa_falsa() as (home, claude):
                montar_ambiente(claude)
                antes = snapshot(claude)

                def estraga():
                    (claude / pasta / "intruso.md").write_text("x\n", encoding="utf-8")

                saida = io.StringIO()
                with mock.patch.dict(os.environ, env_falso(home), clear=True), redirect_stdout(saida):
                    codigo = inst.main(["--aplicar", "--destino", str(claude)], _gancho=estraga)
                self.assertEqual(codigo, 3, saida.getvalue())
                self.assertIn(pasta + "/", saida.getvalue())
                esperado = dict(antes)
                esperado[f"{pasta}/intruso.md"] = b"x\n"
                self.assertEqual(snapshot(claude), esperado)

    def test_erro_no_meio_desfaz(self):
        with casa_falsa() as (home, claude):
            montar_ambiente(claude)
            antes = snapshot(claude)

            def falha():
                raise OSError("disco cheio simulado")

            saida = io.StringIO()
            with mock.patch.dict(os.environ, env_falso(home), clear=True), redirect_stdout(saida):
                codigo = inst.main(["--aplicar", "--destino", str(claude)], _gancho=falha)
            self.assertNotEqual(codigo, 0)
            self.assertEqual(snapshot(claude), antes)

    def test_hash_da_arvore_ve_conteudo_e_nome(self):
        with casa_falsa() as (home, claude):
            (claude / "rules").mkdir()
            h0 = inst.hash_arvore(claude / "rules")
            (claude / "rules" / "a.md").write_text("x", encoding="utf-8")
            h1 = inst.hash_arvore(claude / "rules")
            (claude / "rules" / "a.md").write_text("y", encoding="utf-8")
            h2 = inst.hash_arvore(claude / "rules")
            self.assertEqual(len({h0, h1, h2}), 3)
            self.assertEqual(inst.hash_arvore(claude / "nao-existe"), inst.hash_arvore(claude / "nem-esta"))


if __name__ == "__main__":
    unittest.main()
