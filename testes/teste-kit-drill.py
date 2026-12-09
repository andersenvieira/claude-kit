#!/usr/bin/env python3
"""Testes do bin/drill.py do kit: gerar (só pergunta com gabarito), corrigir (lição sem duplicar),
replay só com origem no config (sem origem = "Não verificado", sem tocar em rclone)."""
import contextlib
import getpass
import io
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

BIN = Path(__file__).resolve().parent.parent / "bin"
sys.path.insert(0, str(BIN))
import drill

def termos_locais():
    """Termos sensíveis NÃO ficam no kit público: vêm de ~/.config/cerebro/proibidos.txt (ou CEREBRO_PROIBIDOS) + usuário da máquina."""
    lista = Path(os.environ.get("CEREBRO_PROIBIDOS") or Path.home() / ".config/cerebro/proibidos.txt")
    termos = [t.strip() for t in lista.read_text(encoding="utf-8").splitlines() if t.strip() and not t.startswith("#")] \
        if lista.is_file() else []
    return termos + [getpass.getuser()]


BANCO = [(f"q{i}", f"Pergunta {i}?", "num", f"echo {i * 100}") for i in range(1, 7)] + [
    ("vazia", "Sem saída?", "txt", "true"),
    ("txt1", "Texto?", "txt", "echo Abc"),
]


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.home = Path(self._tmp.name)
        self.cfg = self.home / "config.json"
        self._env = mock.patch.dict(os.environ, {"CEREBRO_CONFIG": str(self.cfg)})
        self._env.start()
        self._banco = mock.patch.object(drill, "BANCO", BANCO)
        self._banco.start()
        self.docs = self.home / "docs"
        self.grava_cfg({"docs_dir": str(self.docs)})

    def tearDown(self):
        self._banco.stop()
        self._env.stop()
        self._tmp.cleanup()

    def grava_cfg(self, dados):
        self.cfg.write_text(json.dumps(dados), encoding="utf-8")

    def roda(self, fn, *a):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            fn(*a)
        return buf.getvalue()


class Gerar(Base):
    def test_grava_5_itens_com_gabarito_e_pula_comando_sem_saida(self):
        for _ in range(20):  # sorteio: "vazia" nunca pode entrar
            self.roda(drill.gerar)
            d = json.loads(next((self.docs / "drill").glob("drill-*.json")).read_text(encoding="utf-8"))
            self.assertEqual(len(d["itens"]), 5)
            self.assertTrue(all(i["gabarito"] != "" for i in d["itens"]))
        md = next((self.docs / "drill").glob("*-perguntas.md")).read_text(encoding="utf-8")
        self.assertNotIn("gabarito", md.lower().replace("sem olhar", ""))

    def test_banco_extra_vem_do_config(self):
        self.grava_cfg({"docs_dir": str(self.docs), "drill_banco": [["extra", "Extra?", "txt", "echo zzz"]]})
        ids = {q[0] for q in drill.banco()}
        self.assertIn("extra", ids)


class Corrigir(Base):
    def _gera_e_responde(self, certas):
        self.roda(drill.gerar)
        arq = next((self.docs / "drill").glob("drill-????-??-??.json"))
        gab = json.loads(arq.read_text(encoding="utf-8"))
        resp = {}
        for i, it in enumerate(gab["itens"]):
            resp[it["id"]] = it["gabarito"] if i < certas else "999999"
        r = self.home / "resp.json"
        r.write_text(json.dumps(resp), encoding="utf-8")
        return r

    def test_erro_vira_licao_uma_vez_so(self):
        r = self._gera_e_responde(3)
        out = self.roda(drill.corrigir, str(r))
        self.assertIn("3/5 acertos", out)
        licoes = (self.docs / "LICOES.md").read_text(encoding="utf-8")
        self.assertEqual(licoes.count("errei"), 2)
        self.roda(drill.corrigir, str(r))  # de novo: não duplica
        self.assertEqual((self.docs / "LICOES.md").read_text(encoding="utf-8").count("errei"), 2)

    def test_tudo_certo_nao_cria_licao(self):
        r = self._gera_e_responde(5)
        out = self.roda(drill.corrigir, str(r))
        self.assertIn("5/5 acertos", out)
        self.assertFalse((self.docs / "LICOES.md").exists())

    def test_tolerancia_numerica_10_pct(self):
        self.assertTrue(drill.confere("num", "100", "109"))
        self.assertFalse(drill.confere("num", "100", "120"))
        self.assertTrue(drill.confere("txt", "Abc", " abc "))


class Replay(Base):
    def test_sem_origem_no_config_diz_nao_verificado_e_nao_chama_rclone(self):
        with mock.patch.object(drill.subprocess, "run") as run:
            with self.assertRaises(SystemExit) as e:
                drill.replay("2026-11-01")
        self.assertIn("Não verificado", str(e.exception))
        run.assert_not_called()

    def test_data_invalida(self):
        self.grava_cfg({"docs_dir": str(self.docs), "drill_replay": {"remote": "x:", "pasta": "B"}})
        with self.assertRaises(SystemExit) as e:
            drill.replay("ontem")
        self.assertIn("AAAA-MM-DD", str(e.exception))

    def test_origem_do_config_e_chave_ilegivel_vira_nao_verificado(self):
        self.grava_cfg({"docs_dir": str(self.docs),
                        "drill_replay": {"remote": "meu:", "pasta": "Bkp", "chave": str(self.home / "nao-existe")}})
        chamadas = []

        def falso(cmd, **kw):
            chamadas.append(cmd)
            r = mock.Mock(returncode=0, stdout="", stderr="")
            if cmd[:2] == ["rclone", "lsf"]:
                r.stdout = "system\n"
            elif cmd[:2] == ["rclone", "size"]:
                r.stdout = json.dumps({"bytes": 1234, "count": 2})
            elif cmd[:2] == ["rclone", "copyto"]:
                Path(cmd[3]).write_text("a install\nb install\nc deinstall\n")
            return r

        with mock.patch.object(drill.subprocess, "run", side_effect=falso):
            out = self.roda(drill.replay, "2026-11-01")
        self.assertTrue(any("meu:Bkp/2026-11-01" in " ".join(c) for c in chamadas))
        self.assertIn("backup_bytes: 1234", out)
        self.assertIn("crontab_linhas: Não verificado", out)
        self.assertIn("nginx_confs: Não verificado", out)
        j = json.loads((self.docs / "drill" / "replay-2026-11-01.json").read_text(encoding="utf-8"))
        self.assertIn("não legível", next(i for i in j["itens"] if i["id"] == "crontab_linhas")["motivo"])


class Limpeza(unittest.TestCase):
    def test_sem_dado_da_maquina_de_origem(self):
        txt = (BIN / "drill.py").read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"/home/|/root/|/var/www|/opt/", txt))
        for t in termos_locais():
            self.assertNotIn(t.lower(), txt.lower())


if __name__ == "__main__":
    unittest.main()
