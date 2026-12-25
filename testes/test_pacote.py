"""Testes do pacote: manifesto fechado, varredura de nomes/segredos, skills, freio, portabilidade Windows e git."""
import fnmatch
import ipaddress
import os
import re
import subprocess
import sys
import unittest
from pathlib import Path

from testes.ajuda import HOOKS, KIT, RAIZ, casa_falsa, env_falso

RAIZ_ARQUIVOS = {"README.md", "CHANGELOG.md", "LEIA-PRIMEIRO.md", "MANIFESTO.txt", "VERSAO", "settings.md",
                 ".gitignore", "instalar.py", "preparar.py", "preparar.sh", "preparar.ps1"}
PASTAS_FORA = {".git", "testes", "__pycache__", "arquivo"}  # arquivo/: peças aposentadas, fora do pacote


def fora_do_pacote(rel):
    """.git (pasta, ou arquivo numa cópia de trabalho) e os planos internos docs/PLANO_*.md não são do pacote."""
    partes = rel.split("/")
    return ".git" in partes or (len(partes) == 2 and partes[0] == "docs" and fnmatch.fnmatch(partes[1], "PLANO_*.md"))


def arquivos_do_repo(raiz=RAIZ):
    achados = []
    for pasta, dirs, arqs in os.walk(raiz):
        dirs[:] = sorted(d for d in dirs if d not in PASTAS_FORA)
        for n in sorted(arqs):
            if n.endswith(".pyc"):
                continue
            rel = (Path(pasta) / n).relative_to(raiz).as_posix()
            if not fora_do_pacote(rel):
                achados.append(rel)
    return achados


def texto(rel):
    return (RAIZ / rel).read_text(encoding="utf-8", errors="replace")


class TestVarreduraDoRepo(unittest.TestCase):
    def test_git_como_arquivo_e_plano_interno_ficam_fora(self):
        with casa_falsa() as (home, _):
            raiz = home / "r"
            (raiz / "docs").mkdir(parents=True)
            (raiz / "kit").mkdir()
            (raiz / ".git").write_text("gitdir: /algum/lugar\n", encoding="utf-8")
            (raiz / "docs" / "PLANO_X.md").write_text("interno", encoding="utf-8")
            (raiz / "docs" / "guia.md").write_text("do pacote", encoding="utf-8")
            (raiz / "kit" / "kit.py").write_text("", encoding="utf-8")
            self.assertEqual(arquivos_do_repo(raiz), ["docs/guia.md", "kit/kit.py"])

    def test_git_como_pasta_continua_fora(self):
        with casa_falsa() as (home, _):
            (home / "r" / ".git").mkdir(parents=True)
            (home / "r" / ".git" / "HEAD").write_text("ref", encoding="utf-8")
            (home / "r" / "a.md").write_text("x", encoding="utf-8")
            self.assertEqual(arquivos_do_repo(home / "r"), ["a.md"])

    def test_gitignore_cobre_os_planos_internos(self):
        self.assertIn("docs/PLANO_*.md", {l.strip() for l in texto(".gitignore").splitlines()})


class TestManifesto(unittest.TestCase):
    def test_todo_arquivo_do_pacote_esta_no_manifesto_e_so_ele(self):
        linhas = [l.split() for l in texto("MANIFESTO.txt").splitlines() if l.strip() and not l.startswith("#")]
        origens = {l[0] for l in linhas}
        no_repo = {a for a in arquivos_do_repo() if a not in RAIZ_ARQUIVOS}
        self.assertEqual(sorted(no_repo - origens), [], "arquivo no repositório que o manifesto não lista")
        self.assertEqual(sorted(origens - no_repo), [], "manifesto lista arquivo que não existe")

    def test_nenhum_destino_em_local_ou_rules(self):
        for l in texto("MANIFESTO.txt").splitlines():
            if l.strip() and not l.startswith("#"):
                destino = l.split()[1]
                self.assertNotIn(destino.split("/")[0].lower(), ("local", "rules", "memory", "projects"), l)

    def test_arquivos_da_raiz_conhecidos(self):
        raiz = {a for a in arquivos_do_repo() if "/" not in a}
        self.assertEqual(raiz - RAIZ_ARQUIVOS, set(), "arquivo novo na raiz: decida se entra no pacote")
        self.assertEqual(RAIZ_ARQUIVOS - raiz, set())

    def test_gitignore_tem_a_camada_local(self):
        linhas = {l.strip() for l in texto(".gitignore").splitlines()}
        for item in ("local/", "rules/", "perfil*.md", "*.bak*", "memory*/"):
            self.assertIn(item, linhas)

    def test_versao_e_numero(self):
        self.assertRegex(texto("VERSAO").strip(), r"^\d+\.\d+(?:\.\d+)?(?:-beta\.\d+)?$")
        self.assertIn(texto("VERSAO").strip(), texto("CHANGELOG.md"))

    def test_gitignore_funciona_no_git(self):
        with casa_falsa() as (home, _):
            repo = home / "r"
            repo.mkdir()
            def git(*a):
                return subprocess.run(["git", "-C", str(repo), *a], capture_output=True, text=True,
                                      env=env_falso(home))
            if git("init", "-q").returncode != 0:
                self.skipTest("sem git")
            (repo / ".gitignore").write_text(texto(".gitignore"), encoding="utf-8")
            for rel in ("local/perfil.md", "rules/maquina.md", "perfil-proposto.md", "x.md.bak-1", "memory/a.md",
                        "memory-x/a.md", "agents/a.md", "docs/PLANO_Y.md"):
                (repo / rel).parent.mkdir(parents=True, exist_ok=True)
                (repo / rel).write_text("x", encoding="utf-8")
            ignorados = {l for rel in ("local/perfil.md", "rules/maquina.md", "perfil-proposto.md", "x.md.bak-1",
                                       "memory/a.md", "memory-x/a.md")
                         for l in [rel] if git("check-ignore", rel).returncode == 0}
            self.assertEqual(len(ignorados), 6, ignorados)
            self.assertNotEqual(git("check-ignore", "agents/a.md").returncode, 0)
            self.assertEqual(git("check-ignore", "docs/PLANO_Y.md").returncode, 0)


def nomes_proibidos():
    """Nomes que nao podem aparecer no pacote (pessoa, maquina, produto de cliente). A lista fica FORA do
    repositorio (um nome por linha; '#' comenta): KIT_NOMES_PROIBIDOS ou ~/.claude/local/nomes-proibidos.txt."""
    caminho = os.environ.get("KIT_NOMES_PROIBIDOS") or str(Path.home() / ".claude" / "local" / "nomes-proibidos.txt")
    try:
        linhas = Path(caminho).read_text(encoding="utf-8").splitlines()
    except OSError:
        return None, caminho
    return [l.strip() for l in linhas if l.strip() and not l.lstrip().startswith("#")], caminho


RX_URL_REPO = re.compile(r"github\.com/([A-Za-z0-9_.-]+)/claude-kit\b", re.I)


class TestVarredura(unittest.TestCase):
    """Nada de pessoa, máquina, domínio, e-mail ou IP no pacote. Os nomes NÃO ficam neste arquivo: vêm de uma lista
    local fora do repositório (nomes_proibidos)."""

    def alvos(self):
        return [a for a in arquivos_do_repo() if not a.endswith((".png", ".jpg", ".ico"))]

    def test_sem_nomes_proprios_nem_maquina(self):
        nomes, caminho = nomes_proibidos()
        if nomes is None:
            sys.stderr.write(f"\nAVISO: lista de nomes proibidos ausente ({caminho}); varredura de nomes NAO rodou.\n")
            self.skipTest("sem lista local de nomes proibidos")
        self.assertTrue(nomes, "a lista de nomes proibidos está vazia")
        achados = []
        for rel in self.alvos() + ["testes/" + n for n in sorted(os.listdir(RAIZ / "testes")) if n.endswith(".py")]:
            t = RX_URL_REPO.sub("", texto(rel)).lower()
            for termo in nomes:
                if termo.lower() in t:
                    achados.append(f"{rel}: {termo}")
        self.assertEqual(achados, [])

    def test_sem_caminho_home_de_usuario_nem_dominio_nem_email(self):
        achados = []
        rx_home = re.compile(r"/home/(?![<.\\]|usuario\b|u\b|seu|\$|\{|x\b|nome)[A-Za-z0-9_.-]+")
        rx_dom = re.compile(r"[\w-]+\.com\.br|[\w-]+\.net\.br|[\w-]+\.org\.br")
        rx_mail = re.compile(r"[\w.+-]+@[\w-]+\.[A-Za-z]{2,}")
        for rel in self.alvos():
            t = texto(rel)
            for rx in (rx_home, rx_dom, rx_mail):
                for m in rx.finditer(t):
                    achados.append(f"{rel}: {m.group(0)}")
        self.assertEqual(achados, [])

    def test_sem_ip(self):
        achados = []
        for rel in self.alvos():
            for m in re.finditer(r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?![\w.])", texto(rel)):
                try:
                    ip = ipaddress.ip_address(m.group(0))
                except ValueError:
                    continue
                if not (ip.is_loopback or ip.is_unspecified):
                    achados.append(f"{rel}: {m.group(0)}")
        self.assertEqual(achados, [])

    def test_url_do_repositorio_publico_e_unica_e_so_nos_arquivos_de_apresentacao(self):
        """O único lugar com o nome do dono é a URL do repositório público, num só dono e em poucos arquivos."""
        donos = {}
        for rel in self.alvos():
            for m in RX_URL_REPO.finditer(texto(rel)):
                donos.setdefault(m.group(1).lower(), set()).add(rel)
        self.assertLessEqual(len(donos), 1, f"mais de um dono nas URLs: {sorted(donos)}")
        for dono, arqs in donos.items():
            self.assertLessEqual(arqs, {"README.md", "LEIA-PRIMEIRO.md", "CHANGELOG.md", "settings.md"}, arqs)
            for rel in self.alvos():
                for n, linha in enumerate(texto(rel).splitlines(), 1):
                    if dono in RX_URL_REPO.sub("", linha).lower():
                        self.fail(f"{rel}:{n} cita o dono fora da URL do repositório")

    def test_sem_segredo_com_cara_de_segredo(self):
        rx = re.compile(r"(?i)(?:api[_-]?key|secret|token|password|senha)\s*[=:]\s*[\"']?[A-Za-z0-9_\-]{16,}")
        achados = [f"{rel}: {m.group(0)}" for rel in self.alvos() for m in rx.finditer(texto(rel))]
        self.assertEqual(achados, [])
        for rel in self.alvos():
            self.assertNotRegex(texto(rel), r"(?:ghp_|github_pat_|sk-ant-|AKIA)[A-Za-z0-9_]{10,}", rel)


class TestKitAtualizarNaoExecutaAntesDoOk(unittest.TestCase):
    """O clone baixado traz código novo (instalar.py, hooks). Nada dele roda antes de o dono ver o que muda e dar ok."""

    def test_ordem_dos_passos(self):
        t = texto("skills/kit-atualizar/SKILL.md")
        i_fetch, i_pull = t.index("fetch"), t.index("pull")
        i_ask = t.index("AskUserQuestion")
        i_instalar = t.index("<clone>/instalar.py")
        self.assertLess(i_fetch, i_ask)
        self.assertLess(i_ask, i_pull, "o pull só depois do ok do dono")
        self.assertLess(i_pull, i_instalar, "o instalador só depois do pull aprovado")
        self.assertNotIn("pull", t[:i_ask])
        self.assertIn("--voltar --aplicar", t)
        self.assertGreaterEqual(t.count("AskUserQuestion"), 2, "um ok para baixar e outro para aplicar")


class TestSkillsEAgentes(unittest.TestCase):
    def skills(self):
        return sorted((RAIZ / "skills").glob("*/SKILL.md"))

    def frontmatter(self, p):
        t = p.read_text(encoding="utf-8")
        self.assertTrue(t.startswith("---\n"), p)
        fim = t.index("\n---", 4)
        campos = {}
        for l in t[4:fim].splitlines():
            if ":" in l and not l.startswith(" "):
                k, v = l.split(":", 1)
                campos[k.strip()] = v.strip()
        return campos

    def test_todas_tem_nome_igual_a_pasta_e_descricao(self):
        for p in self.skills():
            f = self.frontmatter(p)
            self.assertEqual(f.get("name"), p.parent.name, p)
            self.assertTrue(f.get("description"), p)

    def test_kit_perfil_e_coletar_so_por_comando_e_atualizar_tambem_por_fala(self):
        atualizar = (RAIZ / "skills" / "kit-atualizar" / "SKILL.md").read_text(encoding="utf-8")
        self.assertNotIn("disable-model-invocation", atualizar)
        self.assertEqual(atualizar.count("Pergunte (AskUserQuestion)"), 2, "baixar e aplicar pedem ok")
        for nome in ("kit-perfil", "kit-coletar"):
            f = self.frontmatter(RAIZ / "skills" / nome / "SKILL.md")
            self.assertEqual(f.get("disable-model-invocation"), "true", nome)

    def test_skills_kit_sem_injecao_de_shell(self):
        for p in self.skills():
            if p.parent.name.startswith("kit-"):
                self.assertNotRegex(p.read_text(encoding="utf-8"), r"!`|^!", p)

    def test_agentes_tem_frontmatter(self):
        agentes = sorted((RAIZ / "agents").glob("*.md"))
        self.assertGreaterEqual(len(agentes), 7)
        for p in agentes:
            self.assertTrue(p.read_text(encoding="utf-8").startswith("---\n"), p)
        self.assertFalse((RAIZ / "agents" / "analista-financeiro.md").exists())

    def test_nucleo_tem_marcador_aviso_de_versao_e_sem_regras_da_maquina(self):
        n = texto("nucleo/CLAUDE.md")
        self.assertIn("<!-- claude-kit v4 -->", n)
        self.assertIn("Aviso de kit", n)
        self.assertNotRegex(n, r"(?m)^##\s+Regras desta m[aá]quina")
        self.assertLess(len(n.encode("utf-8")), 6000)


class TestReadmeDocumenta(unittest.TestCase):
    def test_consulta_ao_github_e_como_desligar(self):
        r = texto("README.md")
        for s in ("12 horas", "KIT_AVISO_VERSAO=0", "local/sem-aviso", "GitHub"):
            self.assertIn(s, r)

    def test_coletar_nao_instala_agendamento_e_exige_ok_do_dono(self):
        r = texto("README.md")
        self.assertIn("O kit não instala agendamento", r)
        self.assertIn("ok dele", r)
        self.assertIn("crontab", r)
        self.assertIn("schtasks", r)
        self.assertNotRegex(r, r"/home/[A-Za-z]")

    def test_rule_da_maquina_manda_ler_o_estado(self):
        import importlib
        sys.path.insert(0, str(KIT))
        pf = importlib.import_module("perfil")
        self.assertIn("local/estado-maquina.md", pf.montar_maquina("a", "b", "c"))
        self.assertIn("kit/coletar.py kit/coletar.py", texto("MANIFESTO.txt"))
        self.assertIn("skills/kit-coletar/SKILL.md", texto("MANIFESTO.txt"))


SCRIPTS_HOOK = ["comando-ditado", "projeto-citado", "aviso-risco", "guarda-fluxo", "guarda-producao", "guarda-sistema", "guarda-docs", "situacao-em-dia", "estado_em_dia", "reinjetar_estado",
                "kit_versao_aviso", "decisoes-pendentes", "botao-ok", "registro"]

# Simula um Windows: sem fcntl, sem O_NOFOLLOW/O_NONBLOCK, sem fchmod/geteuid.
SIMULA_WINDOWS = """
import os, sys, runpy
sys.modules['fcntl'] = None
sys.modules['pwd'] = None
sys.modules['grp'] = None
for a in ('O_NOFOLLOW', 'O_NONBLOCK', 'fchmod', 'geteuid', 'getuid', 'fork', 'setsid'):
    if hasattr(os, a):
        delattr(os, a)
sys.argv = [sys.argv[1]]
runpy.run_path(sys.argv[0], run_name='__main__')
"""


class TestPortabilidade(unittest.TestCase):
    def rodar(self, script, simular_windows):
        with casa_falsa() as (home, _):
            cmd = [sys.executable, "-X", "utf8"]
            cmd += ["-c", SIMULA_WINDOWS, str(script)] if simular_windows else [str(script)]
            return subprocess.run(cmd, input="", capture_output=True, text=True, timeout=10, cwd=str(home),
                                  env=env_falso(home), encoding="utf-8")

    def test_hooks_com_entrada_vazia_saem_0(self):
        for nome in SCRIPTS_HOOK:
            with self.subTest(hook=nome):
                r = self.rodar(HOOKS / f"{nome}.py", False)
                self.assertEqual(r.returncode, 0, r.stderr[-400:])

    def test_hooks_com_entrada_vazia_saem_0_sem_recursos_so_de_linux(self):
        for nome in SCRIPTS_HOOK:
            with self.subTest(hook=nome):
                r = self.rodar(HOOKS / f"{nome}.py", True)
                self.assertEqual(r.returncode, 0, r.stderr[-400:])
                self.assertNotIn("Traceback", r.stderr)

    def test_kit_py_e_perfil_py_rodam_sem_recursos_so_de_linux_e_sem_comandos(self):
        for nome, args in (("perfil.py", []), ("kit.py", ["projetos"]), ("coletar.py", ["--atualizar"])):
            with casa_falsa() as (home, _):
                cmd = [sys.executable, "-X", "utf8", "-c", SIMULA_WINDOWS.replace("sys.argv = [sys.argv[1]]",
                       f"sys.argv = [sys.argv[1]] + {args!r}"), str(KIT / nome)]
                # PATH vazio: nenhum comando do sistema (systemctl, ss, docker) roda; nada real é lido
                vazio = home / "bin-vazio"
                vazio.mkdir()
                r = subprocess.run(cmd, input="", capture_output=True, text=True, timeout=30, cwd=str(home),
                                   env=env_falso(home, PATH=str(vazio)), encoding="utf-8")
                self.assertNotIn("Traceback", r.stderr, nome + r.stderr[-400:])
                if nome == "perfil.py":
                    self.assertIn("Nada foi gravado", r.stdout)
                    self.assertIn("não coletado", r.stdout)  # comando ausente: degrada, não falha
                    self.assertNotIn("Serviços (", r.stdout)
                if nome == "coletar.py":
                    t = (home / ".claude" / "local" / "estado-maquina.md").read_text(encoding="utf-8")
                    self.assertIn("não coletado", t)
                    self.assertLessEqual(len(t.splitlines()), 40)

    def test_codigo_sem_shell_unix_nem_modulos_de_linux(self):
        achados = []
        for rel in (["instalar.py", "preparar.py"] + [f"hooks/{n}.py" for n in SCRIPTS_HOOK]
                    + ["hooks/kit_ctx.py", "kit/perfil.py", "kit/coletar.py"]):
            t = texto(rel)
            for ruim in (r"^\s*import fcntl", r"^\s*import pwd", r"^\s*import grp", r"^\s*import termios",
                         r"os\.fork\(", r"\bshell=True", r"/proc/", r"os\.system\("):
                for m in re.finditer(ruim, t, re.M):
                    achados.append(f"{rel}: {m.group(0).strip()}")
        self.assertEqual(achados, [])


if __name__ == "__main__":
    unittest.main()


class TestSemPercentualDeUso(unittest.TestCase):
    """Regra do dono (R17): nunca mostrar percentual de uso (contexto, janela de 5 h, semana), só em palavras.
    beta.5 conferiu o pacote: nenhum hook nem texto manda mostrar percentual; estes testes seguram isso."""

    HOOKS_QUE_FALAM = ("decisoes-pendentes.py", "reinjetar_estado.py", "estado_em_dia.py",
                       "projeto-citado.py", "comando-ditado.py", "kit_versao_aviso.py",
                   "botao-ok.py")

    def test_textos_dos_hooks_nao_tem_sinal_de_percentual(self):
        import ast
        for nome in self.HOOKS_QUE_FALAM:
            arvore = ast.parse(texto(f"hooks/{nome}"))
            docstrings = {id(n.body[0].value) for n in ast.walk(arvore)
                          if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef)) and n.body
                          and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)}
            for no in ast.walk(arvore):
                if isinstance(no, ast.Constant) and isinstance(no.value, str) and id(no) not in docstrings:
                    self.assertNotIn("%", no.value, f"{nome}: {no.value[:60]!r}")

    def test_nenhum_texto_manda_mostrar_percentual_de_uso(self):
        import re
        arqs = ["nucleo/CLAUDE.md", "README.md", "LEIA-PRIMEIRO.md", "settings.md", "kit/COMANDOS.md"]
        arqs += [a for a in arquivos_do_repo() if a.startswith(("skills/", "agents/"))]
        achou = 0
        for a in arqs:
            for n, linha in enumerate(texto(a).splitlines(), 1):
                if re.search(r"(?i)percentual|porcentagem|\d\s*%\s*(do|de)\s+(uso|contexto|semana|janela)", linha):
                    achou += 1
                    self.assertRegex(linha, r"(?i)\b(nunca|não|sem|nenhum)\b", f"{a}:{n}: {linha[:80]}")
        self.assertGreaterEqual(achou, 1)  # a regra do núcleo (nunca mostrar) tem de continuar escrita
