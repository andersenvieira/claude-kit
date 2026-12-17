"""kit.py: `pendencias` avisa de frentes fora dos projetos mapeados (sem varrer a pasta pessoal) e `conferir` aceita
': ' e ' — ' como separador no índice (e cita o formato esperado quando a linha não bate)."""
import json
import os
import unittest
from pathlib import Path

from testes.ajuda import KIT, casa_falsa, rodar

KIT_PY = KIT / "kit.py"


def situacao(nome, frentes="", docs="", extra=""):
    return (f"---\nprojeto: {nome}\napelidos: \nstatus: em andamento\natualizado: 2026-12-16\nresumo: teste\n---\n"
            f"## Frentes\n{frentes}\n## Documentos\n{docs}\n## Decisões gerais\n{extra}\n")


def frente(nome, status="em andamento", falta="- fazer a coisa"):
    return (f"---\nfrente: {nome}\napelidos: \nstatus: {status}\natualizado: 2026-12-16\nresumo: r\n---\n"
            f"## Objetivo\nx\n## Feito\n## Falta\n{falta}\n## Decisões\n## Em aberto\n")


def projeto(base, nome, frentes_idx="", frentes=(), docs_idx="", docs=()):
    p = base / nome
    (p / "docs/frentes").mkdir(parents=True)
    (p / "docs/situacao.md").write_text(situacao(nome, frentes_idx, docs_idx), encoding="utf-8")
    for n, st in frentes:
        (p / "docs/frentes" / f"{n}.md").write_text(frente(n, st), encoding="utf-8")
    for d in docs:
        (p / d).parent.mkdir(parents=True, exist_ok=True)
        (p / d).write_text("# x\n", encoding="utf-8")
    return p


def kit(home, *args, cwd=None, **env):
    cfg = home / "cfg.json"
    cfg.write_text(json.dumps({"dev": str(home / "dev"), "prod": "", "nginx": []}), encoding="utf-8")
    old = os.getcwd()
    os.chdir(cwd or home)
    try:
        return rodar(KIT_PY, *args, home=home, KIT_CONFIG=cfg, **env)
    finally:
        os.chdir(old)


class TestPendenciasForaDosProjetos(unittest.TestCase):
    def test_avisa_em_1_linha_de_frente_em_andamento_em_home_docs(self):
        with casa_falsa() as (home, _):
            (home / "dev").mkdir()
            projeto(home / "dev", "alfa", "- f1 (em andamento): x", [("f1", "em andamento")])
            (home / "docs/frentes").mkdir(parents=True)
            (home / "docs/situacao.md").write_text(situacao("docs", "- minha (em andamento): y"), encoding="utf-8")
            (home / "docs/frentes/minha.md").write_text(frente("minha"), encoding="utf-8")
            r = kit(home, "pendencias")
            avisos = [l for l in r.stdout.splitlines() if "fora de" in l]
            self.assertEqual(avisos, ["há frentes fora de ~/dev: ~/docs"], r.stdout)
            self.assertIn("alfa / f1", r.stdout)  # o mapeamento de projetos continua igual

    def test_sem_frente_em_andamento_fora_nao_avisa(self):
        with casa_falsa() as (home, _):
            (home / "dev").mkdir()
            (home / "docs/frentes").mkdir(parents=True)
            (home / "docs/situacao.md").write_text(situacao("docs", "- velha (concluido): y"), encoding="utf-8")
            (home / "docs/frentes/velha.md").write_text(frente("velha", "concluido"), encoding="utf-8")
            r = kit(home, "pendencias")
            self.assertNotIn("fora de", r.stdout)
            self.assertIn("Nenhuma frente em andamento.", r.stdout)

    def test_nao_varre_a_pasta_pessoal(self):
        with casa_falsa() as (home, _):
            (home / "dev").mkdir()
            # projeto com frente em andamento em pasta qualquer da HOME: fora do que o kit olha, nada de aviso
            projeto(home / "outros", "beta", "- f (em andamento): x", [("f", "em andamento")])
            projeto(home / "Documentos", "gama", "- f (em andamento): x", [("f", "em andamento")])
            r = kit(home, "pendencias")
            self.assertNotIn("fora de", r.stdout)
            self.assertIn("Nenhuma frente em andamento.", r.stdout)

    def test_projeto_mapeado_em_home_docs_nao_conta_como_fora(self):
        with casa_falsa() as (home, _):
            (home / "docs/frentes").mkdir(parents=True)
            (home / "docs/situacao.md").write_text(situacao("docs", "- minha (em andamento): y"), encoding="utf-8")
            (home / "docs/frentes/minha.md").write_text(frente("minha"), encoding="utf-8")
            cfg = home / "cfg.json"
            cfg.write_text(json.dumps({"dev": str(home / "dev"), "prod": "", "nginx": [],
                                       "extras": [str(home)]}), encoding="utf-8")
            r = rodar(KIT_PY, "pendencias", home=home, KIT_CONFIG=cfg)
            self.assertNotIn("fora de", r.stdout)
            self.assertIn(f"{home.name} / minha", r.stdout)

    def test_so_indice_com_frente_em_andamento_tambem_avisa(self):
        with casa_falsa() as (home, _):
            (home / "dev").mkdir()
            (home / "docs").mkdir()
            (home / "docs/situacao.md").write_text(situacao("docs", "- minha (em andamento): y"), encoding="utf-8")
            r = kit(home, "pendencias")
            self.assertIn("há frentes fora de ~/dev: ~/docs", r.stdout)


class TestConferirSeparador(unittest.TestCase):
    def conferir(self, frentes_idx, docs_idx, frentes=(("f1", "em andamento"),), docs=("docs/guia.md",)):
        with casa_falsa() as (home, _):
            p = projeto(home / "dev", "alfa", frentes_idx, frentes, docs_idx, docs)
            r = kit(home, "conferir", str(p))
            return r.stdout

    def test_dois_pontos_e_travessao_sao_aceitos_nas_frentes_e_nos_documentos(self):
        for sep in (": ", " — "):
            with self.subTest(sep=sep):
                saida = self.conferir(f"- f1 (em andamento){sep}faz a coisa", f"- docs/guia.md{sep}guia do projeto")
                self.assertIn("Tudo no padrão.", saida)

    def test_frente_sem_separador_continua_valendo(self):
        self.assertIn("Tudo no padrão.", self.conferir("- f1 (em andamento) faz a coisa", "- docs/guia.md: guia"))

    def test_linha_fora_do_formato_cita_o_formato_esperado(self):
        saida = self.conferir("- f1 em andamento faz a coisa", "- docs/guia.md = guia")
        self.assertNotIn("Tudo no padrão.", saida)
        self.assertIn("linha fora do formato", saida)
        self.assertIn("- nome (status): resumo", saida)
        self.assertIn("— resumo", saida)
        self.assertIn("- caminho.md: para que serve", saida)

    def test_frente_fora_do_indice_cita_o_formato_esperado(self):
        saida = self.conferir("", "- docs/guia.md: guia")
        self.assertIn("docs/frentes/f1.md: não está em ## Frentes do índice (acrescente - nome (status): resumo)", saida)

    def test_subitem_recuado_texto_livre_e_extensao_maiuscula_nao_dao_alarme_falso(self):
        saida = self.conferir("- f1 (em andamento): faz a coisa\n  - detalhe do item\ntexto solto da pessoa",
                              "- docs/guia.md: guia\n  - nota\n- docs/Manual.PDF: manual", docs=("docs/guia.md", "docs/Manual.PDF"))
        self.assertIn("Tudo no padrão.", saida)

    def test_travessao_no_resumo_da_frente_nao_fica_no_texto(self):
        with casa_falsa() as (home, _):
            projeto(home / "dev", "alfa", "- f1 (em andamento) — faz a coisa", [("f1", "em andamento")],
                    "- docs/guia.md — guia", ["docs/guia.md"])
            r = kit(home, "projetos")
            self.assertEqual(r.returncode, 0)
            self.assertNotIn("—  ", r.stdout)


if __name__ == "__main__":
    unittest.main()
