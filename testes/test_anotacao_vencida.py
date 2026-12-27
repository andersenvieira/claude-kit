"""Anotação de situação desatualizada: se há commit (na produção ou no dev) depois do `atualizado:`, `kit onde`,
`kit pendencias` e o hook projeto-citado avisam em 1 linha, e `kit conferir` lista. Só leitura: nada é migrado nem apagado.
Nomes e datas fictícios; HOME falso e repositórios temporários."""
import json
import os
import subprocess
import time
import unittest

from testes.ajuda import HOOKS, KIT, casa_falsa, env_falso, rodar

AVISO = "desatualizada"


def repositorio(pasta, quando, home):
    """Repositório git em `pasta` com um commit na data `quando`."""
    pasta.mkdir(parents=True, exist_ok=True)
    env = {**env_falso(home), "GIT_AUTHOR_DATE": f"{quando}T12:00:00", "GIT_COMMITTER_DATE": f"{quando}T12:00:00"}
    git = ["git", "-C", str(pasta), "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
    for args in (["init", "-q"], ["commit", "-q", "--allow-empty", "-m", "x"]):
        subprocess.run(git + args, check=True, env=env, capture_output=True)


def anotacao(base, atualizado, frentes=()):
    """docs/situacao.md e as frentes: [(nome, atualizado)]."""
    (base / "docs/frentes").mkdir(parents=True, exist_ok=True)
    itens = "".join(f"- {n} (em andamento): r\n" for n, _ in frentes)
    (base / "docs/situacao.md").write_text(
        f"---\nprojeto: {base.name}\napelidos: \nstatus: em andamento\natualizado: {atualizado}\nresumo: r\n---\n"
        f"## Frentes\n{itens}## Documentos\n## Decisões gerais\n", encoding="utf-8")
    for n, quando in frentes:
        (base / f"docs/frentes/{n}.md").write_text(
            f"---\nfrente: {n}\napelidos: \nstatus: em andamento\natualizado: {quando}\nresumo: r\n---\n"
            "## Objetivo\nx\n## Feito\n## Falta\n- a\n## Decisões\n## Em aberto\n", encoding="utf-8")


class Base(unittest.TestCase):
    def setUp(self):
        self._casa = casa_falsa()
        self.home, _ = self._casa.__enter__()
        self.dev, self.prod = self.home / "dev", self.home / "www"
        self.dev.mkdir()
        self.prod.mkdir()
        self.cfg = self.home / "cfg.json"
        self.config(str(self.prod))

    def tearDown(self):
        self._casa.__exit__(None, None, None)

    def config(self, prod):
        self.cfg.write_text(json.dumps({"dev": str(self.dev), "prod": prod, "nginx": []}), encoding="utf-8")

    def projeto(self, atualizado="2026-12-11", dev="2026-11-28", prod="2026-12-26", frentes=(("f1", "2026-12-11"),)):
        base = self.dev / "alfa"
        if dev:
            repositorio(base, dev, self.home)
        if prod:
            repositorio(self.prod / "alfa", prod, self.home)
        anotacao(base, atualizado, frentes)
        return base

    def kit(self, *args):
        return rodar(KIT / "kit.py", *args, home=self.home, KIT_CONFIG=self.cfg, cwd=self.home)

    def hook(self, fala="como está o alfa?"):
        r = rodar(HOOKS / "projeto-citado.py", home=self.home, entrada=json.dumps({"prompt": fala}), KIT_CONFIG=self.cfg)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"] if r.stdout else ""

    def saidas(self):
        return {"onde": self.kit("onde", "alfa").stdout, "pendencias": self.kit("pendencias").stdout,
                "hook": self.hook(), "conferir": self.kit("conferir").stdout}


class TestAvisa(Base):
    def test_commit_na_producao_depois_da_anotacao(self):
        base = self.projeto()
        antes = (base / "docs/situacao.md").read_bytes()
        for nome, saida in self.saidas().items():
            with self.subTest(nome):
                linhas = [l for l in saida.splitlines() if AVISO in l or "vencida" in l]
                self.assertTrue(linhas, saida)
                for trecho in ("2026-12-11", "2026-12-26", "produção"):
                    self.assertIn(trecho, saida)
        self.assertEqual((base / "docs/situacao.md").read_bytes(), antes)  # só leitura

    def test_uma_linha_curta_por_projeto(self):
        self.projeto(frentes=(("f1", "2026-12-11"), ("f2", "2026-12-10")))
        for nome, saida in (("onde", self.kit("onde", "alfa").stdout), ("pendencias", self.kit("pendencias").stdout),
                            ("hook", self.hook())):
            with self.subTest(nome):
                linhas = [l for l in saida.splitlines() if AVISO in l]
                self.assertEqual(len(linhas), 1, saida)
                self.assertLessEqual(len(linhas[0]), 180, linhas[0])

    def test_so_o_dev_andou(self):
        self.projeto(dev="2026-12-20", prod="2026-12-01")
        saida = self.kit("onde", "alfa").stdout
        self.assertIn(AVISO, saida)
        self.assertIn("2026-12-20", saida)
        self.assertIn("no dev", saida)

    def test_sem_producao_configurada_compara_so_o_dev(self):
        self.projeto(dev="2026-12-20")
        self.config("")
        saida = self.kit("onde", "alfa").stdout
        self.assertIn("2026-12-20", saida)
        self.assertNotIn("2026-12-26", saida)

    def test_conferir_lista_e_devolve_1(self):
        base = self.projeto()
        for args in (("conferir",), ("conferir", str(base))):
            with self.subTest(args=args):
                r = self.kit(*args)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn("Anotações vencidas", r.stdout)
                self.assertIn("~/dev/alfa", r.stdout)

    def test_conferir_inclui_projeto_so_de_producao(self):
        repositorio(self.prod / "beta", "2026-12-26", self.home)
        anotacao(self.prod / "beta", "2026-12-11")
        saida = self.kit("conferir").stdout
        self.assertIn("~/www/beta", saida)
        self.assertIn("2026-12-26", saida)


class TestNaoAvisa(Base):
    def calado(self):
        for nome, saida in self.saidas().items():
            with self.subTest(nome):
                self.assertNotIn(AVISO, saida)
                self.assertNotIn("vencida", saida)
                self.assertNotIn("Traceback", saida)

    def test_anotacao_no_dia_do_ultimo_commit(self):
        self.projeto(atualizado="2026-12-26")
        self.calado()

    def test_frente_atualizada_depois_vale(self):
        self.projeto(frentes=(("f1", "2026-12-27"),))
        self.calado()

    def test_sem_repositorio_git(self):
        self.projeto(dev=None, prod=None)
        (self.prod / "alfa").mkdir()
        self.calado()

    def test_pasta_sem_git_nao_herda_o_repositorio_de_cima(self):
        repositorio(self.home, "2026-12-26", self.home)
        self.projeto(dev=None, prod=None)
        self.calado()

    def test_git_travado_nao_segura_o_pedido(self):
        self.projeto()
        d = self.home / "travado"
        d.mkdir()
        g = d / "git"
        g.write_text("#!/bin/sh\nsleep 30\n")  # o sleep é filho do script e segura o cano aberto
        g.chmod(0o755)
        t = time.monotonic()
        r = rodar(HOOKS / "projeto-citado.py", home=self.home, entrada=json.dumps({"prompt": "o alfa"}),
                  KIT_CONFIG=self.cfg, PATH=f"{d}{os.pathsep}{os.environ['PATH']}")
        self.assertLess(time.monotonic() - t, 2)
        self.assertIn("[kit] alfa", r.stdout)
        self.assertNotIn(AVISO, r.stdout)

    def test_data_invalida_na_anotacao(self):
        self.projeto(atualizado="ontem", frentes=())
        self.assertNotIn(AVISO, self.kit("onde", "alfa").stdout)
        self.assertNotIn(AVISO, self.hook())


if __name__ == "__main__":
    unittest.main()
