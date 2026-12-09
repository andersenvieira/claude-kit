#!/usr/bin/env python3
"""Testes do modulos/vps/hipertrofia.py: semáforo de disco (previsão), backup, eventos, "Não verificado"
quando falta fonte, saída ≤30 linhas, nada gravado em --seco e nada da máquina de origem no código."""
import contextlib
import getpass
import io
import json
import os
import re
import sqlite3
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

MOD = Path(__file__).resolve().parent.parent / "modulos" / "vps"
sys.path.insert(0, str(MOD))
import hipertrofia as h

def termos_locais():
    """Termos sensíveis NÃO ficam no kit público: vêm de ~/.config/cerebro/proibidos.txt (ou CEREBRO_PROIBIDOS) + usuário da máquina."""
    lista = Path(os.environ.get("CEREBRO_PROIBIDOS") or Path.home() / ".config/cerebro/proibidos.txt")
    termos = [t.strip() for t in lista.read_text(encoding="utf-8").splitlines() if t.strip() and not t.startswith("#")] \
        if lista.is_file() else []
    return termos + [getpass.getuser()]


DIA = 86400


def painel(path, serie=(), eventos=()):
    c = sqlite3.connect(path)
    c.execute("CREATE TABLE serie (m TEXT, ts INTEGER, v REAL)")
    c.execute("CREATE TABLE eventos (ts INTEGER, tipo TEXT, gravidade TEXT)")
    c.executemany("INSERT INTO serie VALUES ('disco', ?, ?)", serie)
    c.executemany("INSERT INTO eventos VALUES (?, ?, ?)", eventos)
    c.commit()
    c.close()


class Disco(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.db = os.path.join(self._t.name, "p.db")

    def tearDown(self):
        self._t.cleanup()

    def test_regressao_linear(self):
        b, fim = h.regressao([(0, 10), (1, 12), (2, 14)])
        self.assertAlmostEqual(b, 2.0)
        self.assertAlmostEqual(fim, 14.0)

    def test_cresce_rapido_fica_vermelho_com_dias_ate_encher(self):
        corte = 100 * DIA
        pts = [(corte - (6 - i) * DIA, 50 + 3 * i) for i in range(7)]  # +3 pp/dia, hoje 68 no replay
        painel(self.db, serie=pts)
        cor, linha, dias = h.disco(corte, True, False, self.db)
        self.assertEqual(cor, "vermelho")
        self.assertLess(dias, 14)
        self.assertIn("cheio em", linha)

    def test_estavel_fica_verde(self):
        corte = 100 * DIA
        painel(self.db, serie=[(corte - (6 - i) * DIA, 40) for i in range(7)])
        cor, linha, _ = h.disco(corte, True, False, self.db)
        self.assertEqual(cor, "verde")
        self.assertIn("estável", linha)

    def test_poucos_pontos_nao_chuta_previsao(self):
        painel(self.db, serie=[(100 * DIA, 40)])
        cor, linha, dias = h.disco(100 * DIA, True, False, self.db)
        self.assertIsNone(dias)
        self.assertIn("não verificada", linha)

    def test_sem_banco_diz_nao_verificado(self):
        cor, linha, dias = h.disco(100 * DIA, True, False, "")
        self.assertIsNone(dias)
        self.assertIn("Não verificado", linha)


class Backup(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.dir = Path(self._t.name)

    def tearDown(self):
        self._t.cleanup()

    def pasta(self, nome, kb, horas_atras):
        p = self.dir / nome
        p.mkdir()
        (p / "dump.bin").write_bytes(b"x" * kb * 1024)
        t = time.time() - horas_atras * 3600
        os.utime(p, (t, t))

    def test_sem_pasta_configurada_nao_verificado(self):
        cor, linhas = h.backup_local(datetime.now(h.fuso()), "")
        self.assertEqual(cor, "amarelo")
        self.assertIn("Não verificado", linhas[0])

    def test_recente_verde(self):
        self.pasta("2026-11-01", 100, 30)
        self.pasta("2026-11-02", 105, 2)
        cor, linhas = h.backup_local(datetime.now(h.fuso()), str(self.dir))
        self.assertEqual(cor, "verde")
        self.assertIn("2026-11-02", linhas[0])

    def test_velho_vermelho(self):
        self.pasta("2026-11-02", 100, 40)
        cor, _ = h.backup_local(datetime.now(h.fuso()), str(self.dir))
        self.assertEqual(cor, "vermelho")

    def test_tamanho_variou_mais_de_30_pct_amarelo(self):
        self.pasta("2026-11-01", 100, 30)
        self.pasta("2026-11-02", 200, 2)
        cor, linhas = h.backup_local(datetime.now(h.fuso()), str(self.dir))
        self.assertEqual(cor, "amarelo")
        self.assertTrue(any("%" in l for l in linhas))


class Eventos(unittest.TestCase):
    def test_conta_top_e_sem_banco(self):
        with tempfile.TemporaryDirectory() as d:
            db = os.path.join(d, "p.db")
            ev = [(100 * DIA - i, "disco_alto", "amarelo") for i in range(3)] + [(100 * DIA - 9, "rum", "vermelho")]
            painel(db, eventos=ev)
            cor, linhas = h.eventos(100 * DIA, db)
            self.assertEqual(cor, "verde")
            self.assertIn("4", linhas[0])
            self.assertIn("disco_alto: 3", linhas[1])
        cor, linhas = h.eventos(100 * DIA, "")
        self.assertEqual(cor, "amarelo")
        self.assertIn("Não verificado", linhas[0])


class Relatorio(unittest.TestCase):
    def test_sem_config_tudo_nao_verificado_e_ate_30_linhas(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = tempfile.NamedTemporaryFile("w", suffix=".json", dir=d, delete=False)
            json.dump({"docs_dir": d + "/docs", "painel_db": d + "/nao-existe.db"}, cfg)
            cfg.close()
            with mock.patch.dict(os.environ, {"CEREBRO_CONFIG": cfg.name}):
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    rc = h.main(["--seco"])
            out = buf.getvalue()
            self.assertLessEqual(len(out.splitlines()), 30)
            self.assertIn("Não verificado", out)
            self.assertFalse(os.path.exists(d + "/docs/saude"), "--seco não grava")
            self.assertIn(rc, (0, 2))

    def test_grava_saude_do_dia_sem_seco(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = Path(d) / "c.json"
            cfg.write_text(json.dumps({"docs_dir": d + "/docs", "painel_db": d + "/x.db"}))
            with mock.patch.dict(os.environ, {"CEREBRO_CONFIG": str(cfg)}):
                with contextlib.redirect_stdout(io.StringIO()):
                    h.main([])
            self.assertEqual(len(list((Path(d) / "docs/saude").glob("saude-*.md"))), 1)


class Limpeza(unittest.TestCase):
    def test_sem_dado_da_maquina_de_origem(self):
        for nome in ("hipertrofia.py", "LEIA-HIPERTROFIA.md"):
            txt = (MOD / nome).read_text(encoding="utf-8")
            self.assertIsNone(re.search(r"/home/|/root/|/var/(www|lib|log|backups)|/opt/", txt, re.I), nome)
            for t in termos_locais():
                self.assertNotIn(t.lower(), txt.lower(), nome)


if __name__ == "__main__":
    unittest.main()
