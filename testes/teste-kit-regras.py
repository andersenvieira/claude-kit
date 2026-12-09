#!/usr/bin/env python3
"""Testes das peças de texto do kit v2.3: regra "zero chute" no nucleo/CLAUDE.md, modelo LICOES.md, módulo vps."""
import re
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parent.parent


class ZeroChute(unittest.TestCase):
    def setUp(self):
        self.linhas = (KIT / "nucleo/CLAUDE.md").read_text(encoding="utf-8").splitlines()

    def _regra(self):
        for i, l in enumerate(self.linhas):
            if l.startswith("- Zero chute"):
                bloco = [l]
                for prox in self.linhas[i + 1:]:
                    if prox.startswith("  "):  # continuação indentada da mesma linha de lista
                        bloco.append(prox)
                    else:
                        break
                return bloco
        return []

    def test_regra_existe_com_nao_verificado_e_comando(self):
        bloco = self._regra()
        self.assertTrue(bloco, "falta a linha '- Zero chute' no nucleo/CLAUDE.md")
        texto = " ".join(bloco)
        self.assertIn("Não verificado", texto)
        self.assertRegex(texto, r"comando")

    def test_regra_tem_no_maximo_2_linhas(self):
        self.assertLessEqual(len(self._regra()), 2)

    def test_regra_nao_duplicada(self):
        self.assertEqual(sum(l.startswith("- Zero chute") for l in self.linhas), 1)


class ModeloLicoes(unittest.TestCase):
    def setUp(self):
        self.txt = (KIT / "modelos/LICOES.md").read_text(encoding="utf-8")

    def test_cabecalho_teto_e_formato(self):
        self.assertIn("teto 20", self.txt)
        self.assertRegex(self.txt, r"Formato:.*comando")

    def test_sem_licao_preenchida(self):
        self.assertEqual([l for l in self.txt.splitlines() if re.match(r"- \d\d/\d\d ·", l)], [],
                         "o modelo não pode levar lição de ninguém")


class ModuloVps(unittest.TestCase):
    def test_leia_do_modulo_cita_hipertrofia(self):
        t = (KIT / "modulos/vps/LEIA.md").read_text(encoding="utf-8")
        self.assertIn("hipertrofia.py", t)
        self.assertIn("LEIA-HIPERTROFIA.md", t)


if __name__ == "__main__":
    unittest.main()
