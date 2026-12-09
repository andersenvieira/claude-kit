#!/usr/bin/env python3
"""Testes do bin/cerebro_grafo.py do kit: grafo diário (gatilho por mudança), citado_em, relaciona_auto."""
import argparse
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

BIN = Path(__file__).resolve().parent.parent / "bin"
sys.path.insert(0, str(BIN))
import cerebro
import cerebro_grafo


class TestGrafoDiario(unittest.TestCase):
    def _busca_com_idade(self, horas, estado_idade_h=None):
        """estado_idade_h: idade (h) de um ESTADO fictício; None = nenhum ESTADO."""
        with tempfile.TemporaryDirectory() as d:
            gj = Path(d) / "grafo.json"
            gj.write_text('{"nos": [], "arestas": []}')
            t = time.time() - horas * 3600
            os.utime(gj, (t, t))
            fontes = []
            if estado_idade_h is not None:
                e = Path(d) / "ESTADO_X.md"
                e.write_text("x")
                te = time.time() - estado_idade_h * 3600
                os.utime(e, (te, te))
                fontes = [e]
            a = argparse.Namespace(termo=["x"], canal=None)
            with mock.patch.object(cerebro_grafo, "GRAFO_JSON", gj), \
                 mock.patch.object(cerebro_grafo, "_fontes_estado", return_value=fontes), \
                 mock.patch.object(cerebro_grafo, "cmd_inventario") as inv:
                cerebro_grafo.cmd_busca(a)
            return inv.called

    def test_grafo_de_25h_reconstroi(self):
        self.assertTrue(self._busca_com_idade(25))

    def test_grafo_de_1h_nao_reconstroi(self):
        self.assertFalse(self._busca_com_idade(1))

    def test_estado_mais_novo_que_o_grafo_reconstroi(self):
        self.assertTrue(self._busca_com_idade(1, estado_idade_h=0.5))

    def test_estado_mais_velho_que_o_grafo_nao_reconstroi(self):
        self.assertFalse(self._busca_com_idade(1, estado_idade_h=2))


class TestCitadoEm(unittest.TestCase):
    def test_acha_no_corpo_e_nao_repete_direto(self):
        with tempfile.TemporaryDirectory() as d:
            h = Path(d)
            (h / "ESTADO_A.md").write_text("---\nassunto: a\n---\ncorpo com Tailscale aqui\n", encoding="utf-8")
            (h / "ESTADO_B.md").write_text("nada\n", encoding="utf-8")
            g = {"nos": [
                {"id": "estado:A", "tipo": "estado", "nome": "a", "caminho": "~/ESTADO_A.md"},
                {"id": "estado:B", "tipo": "estado", "nome": "b", "caminho": "~/ESTADO_B.md"}]}
            r, _ = cerebro.citado_em(g, "tailscale", home=h)
            self.assertEqual([x[0]["id"] for x in r], ["estado:A"])
            r2, _ = cerebro.citado_em(g, "tailscale", excluir_ids={"estado:A"}, home=h)
            self.assertEqual(r2, [])

    def _grafo_hist(self, h, estado, hist):
        (h / "ESTADO_A.md").write_text(estado, encoding="utf-8")
        (h / "HISTORICO_A.md").write_text(hist, encoding="utf-8")
        return {"nos": [{"id": "estado:A", "tipo": "estado", "nome": "a", "caminho": "~/ESTADO_A.md"}]}

    def test_acha_so_no_historico_com_prefixo(self):
        with tempfile.TemporaryDirectory() as d:
            h = Path(d)
            g = self._grafo_hist(h, "nada aqui\n", "# antigo\nfoi feito o Tailscale em 2026\n")
            r, n = cerebro.citado_em(g, "tailscale", home=h)
            self.assertEqual(n, 1)
            self.assertTrue(r[0][1].startswith("(histórico) "))

    def test_estado_vem_antes_do_historico(self):
        with tempfile.TemporaryDirectory() as d:
            h = Path(d)
            g = self._grafo_hist(h, "atual: tailscale ok\n", "antigo: tailscale instalado\n")
            r, n = cerebro.citado_em(g, "tailscale", home=h)
            self.assertEqual(n, 2)
            self.assertFalse(r[0][1].startswith("(histórico)"))
            self.assertTrue(r[1][1].startswith("(histórico) "))


class TestRelacionaAuto(unittest.TestCase):
    BASE = {
        "ESTADO_ZAP": ({"assunto": "whatsapp bot", "palavras": "whatsapp, meta, webhook"}, "bot do whatsapp com webhook da meta e template aprovado"),
        "ESTADO_META": ({"assunto": "whatsapp meta", "palavras": "meta, whatsapp, template"}, "conta meta business, template whatsapp e webhook"),
        "ESTADO_RAM": ({"assunto": "memoria ram", "palavras": "ram, swap, oom"}, "swap cheia, oom killer derrubou php-fpm, memoria disponivel baixa"),
        "ESTADO_DISCO": ({"assunto": "disco cheio", "palavras": "disco, limpeza"}, "particao raiz em oitenta por cento, apagar logs antigos"),
        "ESTADO_LOGIN": ({"assunto": "login google", "palavras": "oauth, google, sso"}, "login com google via oauth no portal, callback e sso"),
    }

    def test_parecidos_viram_par(self):
        pares = {(a, b) for a, b, _ in cerebro_grafo.relaciona_auto(self.BASE)}
        self.assertIn(("ESTADO_META", "ESTADO_ZAP"), pares)

    def test_diferentes_nao_viram_par(self):
        pares = {frozenset((a, b)) for a, b, _ in cerebro_grafo.relaciona_auto(self.BASE)}
        self.assertNotIn(frozenset(("ESTADO_ZAP", "ESTADO_DISCO")), pares)
        self.assertNotIn(frozenset(("ESTADO_LOGIN", "ESTADO_RAM")), pares)

    def test_manual_prevalece_sem_duplicata(self):
        with tempfile.TemporaryDirectory() as d:
            home = Path(d) / "home"
            (home / "docs").mkdir(parents=True)
            for st, (cab, txt) in self.BASE.items():
                rel = "ESTADO_META" if st == "ESTADO_ZAP" else ""
                (home / "docs" / f"{st}.md").write_text(
                    f"---\nassunto: {cab['assunto']}\nprojeto: GERAL\npalavras: {cab['palavras']}\nstatus: aberto\n"
                    f"relaciona: {rel}\natualizado: 2026-12-06\nresumo: x\n---\n{txt}\n", encoding="utf-8")
            vazio = Path(d) / "vazio"
            vazio.mkdir()
            (home / ".claude/bin").mkdir(parents=True)
            (home / ".claude/bin/mapa.py").write_text((BIN / "mapa.py").read_text(encoding="utf-8"), encoding="utf-8")
            with mock.patch.dict(os.environ, {"HOME": str(home)}):
                g = cerebro.monta_grafo(home=home, www=vazio, nginx_dir=vazio, systemd_dir=vazio,
                                        cron_fontes=[], crontab_linhas=[])
            entre = [a for a in g["arestas"] if {a["de"], a["para"]} == {"estado:ESTADO_ZAP", "estado:ESTADO_META"}]
            self.assertEqual([a["rel"] for a in entre], ["relaciona"])


if __name__ == "__main__":
    unittest.main()
