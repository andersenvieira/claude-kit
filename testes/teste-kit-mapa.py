#!/usr/bin/env python3
"""Testes do bin/mapa.py do kit: itens do Falta, limite por caracteres, abertura (mais recente primeiro + Fixo)."""
import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "bin"))
import mapa


class TestItensFalta(unittest.TestCase):
    def test_item_curto_e_longo(self):
        texto = "---\nassunto: x\n---\n## Falta\nS. item curto\nR. " + ("x" * 800) + "\n"
        chaves = dict(mapa.itens_falta(texto))
        self.assertLess(chaves["S"], mapa.LIMITE_ITEM)
        self.assertGreater(chaves["R"], mapa.LIMITE_ITEM)

    def test_sem_secao_falta(self):
        self.assertEqual(mapa.itens_falta("---\nassunto: x\n---\nnada aqui\n"), [])


class TestAbertura(unittest.TestCase):
    def _estado(self, home, nome, falta, status="aberto"):
        txt = (f"---\nassunto: {nome}\nprojeto: TESTE\npalavras: x\nstatus: {status}\n"
               f"relaciona:\natualizado: 2026-10-26\nresumo: resumo curto\n---\n## Falta\n{falta}\n")
        (home / "docs" / f"ESTADO_{nome}.md").write_text(txt, encoding="utf-8")

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        home = Path(self._tmp.name) / "home"
        (home / "docs").mkdir(parents=True)
        self._antigo = mapa.HOME, mapa.RAIZES
        mapa.HOME, mapa.RAIZES = home, [home / "docs"]
        self.home = home

    def tearDown(self):
        mapa.HOME, mapa.RAIZES = self._antigo
        self._tmp.cleanup()

    def _saida(self, fn, *a, **k):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            fn(*a, **k)
        return buf.getvalue()

    def test_checar_aponta_so_o_item_longo(self):
        self._estado(self.home, "curto", "S. item curto\n")
        self._estado(self.home, "longo", "R. " + ("x" * 800) + "\n")
        saida = self._saida(mapa.checar)
        self.assertIn("ESTADO_longo", saida)
        self.assertIn("item 'R'", saida)
        self.assertNotIn("ESTADO_curto", saida)

    def test_abertura_marca_longo_por_caracteres(self):
        self._estado(self.home, "pesado", "R. " + ("x" * 9000) + "\n")
        saida = self._saida(mapa.abertura)
        self.assertIn("ESTADO_pesado", saida)
        self.assertIn("LONGO", saida)

    def test_abertura_mais_recente_primeiro_e_prioridade_1_vira_fixo(self):
        for i, n in enumerate(["velho", "novo", "m1", "m2", "m3", "m4"]):
            self._estado(self.home, n, "S. x\n")
            f = self.home / "docs" / f"ESTADO_{n}.md"
            if n == "velho":
                f.write_text(f.read_text().replace("status: aberto", "status: aberto\nprioridade: 1"))
            os.utime(f, (1_700_000_000 + i * 100,) * 2)   # velho = mais antigo, m4 = mais novo
        linhas = self._saida(mapa.abertura, teto=5000).splitlines()
        itens = [l for l in linhas if l[:2] in ("1.", "2.", "3.", "4.", "5.")]
        self.assertIn("ESTADO_m4", itens[0])
        self.assertNotIn("ESTADO_velho", "".join(itens))
        fixo = [l for l in linhas if l.startswith("Fixo:")]
        self.assertEqual(len(fixo), 1)
        self.assertIn("velho", fixo[0])
        self.assertRegex(itens[0], r"\d\d/\d\d \d\d:\d\d")


if __name__ == "__main__":
    unittest.main()
