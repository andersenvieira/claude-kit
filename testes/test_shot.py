"""kit shot <url> [largura] [saida.png]: captura de tela com o chromium e conferência de rolagem lateral, texto cortado
e alvo de toque. Os testes de argumentos usam um chromium de mentira (KIT_CHROMIUM); o teste real só roda se houver
chromium na máquina."""
import functools
import http.server
import json
import os
import shutil
import stat
import struct
import tempfile
import threading
import unittest
from pathlib import Path

from testes.ajuda import KIT, casa_falsa, rodar

KIT_PY = KIT / "kit.py"
CHROMIUM_REAL = shutil.which("chromium") or ("/usr/bin/chromium" if Path("/usr/bin/chromium").exists() else None)

# Chromium de mentira: grava os argumentos e fala o mínimo do protocolo de depuração por pipe (fd 3 entra, fd 4 sai).
# FALSO_MEDIDA = o JSON que a medida devolve; FALSO_SEM_CDP=1 = chromium que não tem o pipe (cai na captura simples);
# FALSO_SAIDA != 0 = captura que falha.
FALSO = """#!/usr/bin/env python3
import base64, json, os, sys
from pathlib import Path
log = Path(os.environ["FALSO_ARGS"]).open("a")
log.write(" ".join(sys.argv[1:]) + "\\n"); log.flush()
PNG = b"\\x89PNG\\r\\n\\x1a\\nfalso"
if "--remote-debugging-pipe" in sys.argv:
    if os.environ.get("FALSO_SEM_CDP"):
        sys.exit(1)
    buf = b""
    def responder(msg, resultado=None, erro=None):
        corpo = {"id": msg["id"]}
        corpo["error" if erro else "result"] = {"message": erro} if erro else (resultado or {})
        os.write(4, json.dumps(corpo).encode() + b"\\0")
    while True:
        dado = os.read(3, 65536)
        if not dado:
            break
        buf += dado
        while b"\\0" in buf:
            bruto, buf = buf.split(b"\\0", 1)
            msg = json.loads(bruto); m = msg["method"]; p = msg.get("params", {})
            log.write("CDP " + m + " " + json.dumps(p)[:200] + "\\n"); log.flush()
            if m == "Target.getTargets":
                responder(msg, {"targetInfos": [{"targetId": "T1", "type": "page"}]})
            elif m == "Target.attachToTarget":
                responder(msg, {"sessionId": "S1"})
            elif m == "Runtime.evaluate":
                valor = os.environ.get("FALSO_MEDIDA", "") if "medir(" in p.get("expression", "") else ""
                responder(msg, {"result": {"type": "string", "value": valor}})
            elif m == "Page.captureScreenshot":
                if os.environ.get("FALSO_SAIDA", "0") != "0":
                    responder(msg, erro="falhou")
                else:
                    responder(msg, {"data": base64.b64encode(PNG).decode()})
            else:
                responder(msg)
                if m == "Page.navigate":
                    os.write(4, json.dumps({"method": "Page.loadEventFired", "sessionId": "S1", "params": {}}).encode() + b"\\0")
    sys.exit(0)
for a in sys.argv[1:]:
    if a.startswith("--screenshot=") and os.environ.get("FALSO_SAIDA", "0") == "0":
        Path(a.split("=", 1)[1]).write_bytes(PNG)
sys.exit(int(os.environ.get("FALSO_SAIDA", "0")))
"""


def chromium_falso(pasta):
    exe = Path(pasta) / "chromium-falso"
    exe.write_text(FALSO, encoding="utf-8")
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    return exe


def medida(**campos):
    base = {"largura": 390, "conteudo": 390, "altura": 900, "cortados": [], "pequenos": []}
    base.update(campos)
    return json.dumps(base)


class TestArgumentos(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="shot-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.falso = chromium_falso(self.tmp)
        self.args = self.tmp / "args.txt"

    def shot(self, *args, home, cwd=None, **env):
        env.setdefault("KIT_CHROMIUM", self.falso)
        env.setdefault("FALSO_ARGS", self.args)
        return rodar(KIT_PY, "shot", *args, home=home, cwd=cwd or home, **env)  # a imagem só vale no projeto atual (aqui, a casa falsa)

    def test_sem_chromium_diz_como_resolver_e_sai_com_3(self):
        with casa_falsa() as (home, _):
            r = rodar(KIT_PY, "shot", "http://localhost:1/", home=home, KIT_CHROMIUM=str(self.tmp / "nao-existe"))
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertIn("chromium", (r.stdout + r.stderr).lower())
        self.assertIn("instal", (r.stdout + r.stderr).lower())

    def test_uso_errado_sai_com_2(self):
        with casa_falsa() as (home, _):
            for args in ((), ("ftp://x/",), ("javascript:alert(1)",), ("http://x/", "abc"), ("http://x/", "50"),
                         ("http://x/", "99999"), ("sem-esquema-e-sem-arquivo",)):
                with self.subTest(args=args):
                    r = self.shot(*args, home=home)
                    self.assertEqual(r.returncode, 2, r.stdout + r.stderr)

    def test_captura_com_os_argumentos_combinados(self):
        with casa_falsa() as (home, _):
            saida = home / "tela.png"
            r = self.shot("http://localhost:8080/reservas", "390", str(saida), home=home, FALSO_MEDIDA=medida(altura=1500),
                          KIT_SEM_SANDBOX="1")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertTrue(saida.read_bytes().startswith(b"\x89PNG"))
            linhas = self.args.read_text().splitlines()
            abertura = linhas[0]
            for parte in ("--headless", "--no-sandbox", "--remote-debugging-pipe"):
                self.assertIn(parte, abertura)
            texto = "\n".join(linhas)
            self.assertIn('"width": 390', texto)
            self.assertIn("http://localhost:8080/reservas", texto)
            self.assertIn('"height": 1500', next(l for l in linhas if l.startswith("CDP Page.captureScreenshot")))
            self.assertIn("390x1500", r.stdout)
            self.assertIn(str(saida), r.stdout)

    def test_sem_o_pipe_cai_na_captura_simples_com_os_argumentos_combinados(self):
        with casa_falsa() as (home, _):
            saida = home / "tela.png"
            r = self.shot("http://localhost:8080/reservas", "390", str(saida), home=home, FALSO_SEM_CDP="1", KIT_SEM_SANDBOX="1")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertTrue(saida.read_bytes().startswith(b"\x89PNG"))
            captura = next(l for l in self.args.read_text().splitlines() if "--screenshot=" in l)
            for parte in ("--headless", "--no-sandbox", "--virtual-time-budget=", f"--screenshot={saida}",
                          "--window-size=390,", "http://localhost:8080/reservas"):
                self.assertIn(parte, captura)
            self.assertIn("indisponível", r.stdout)

    def test_largura_padrao_390_e_nome_padrao(self):
        with casa_falsa() as (home, _):
            r = rodar(KIT_PY, "shot", "http://localhost:8080/", home=home, KIT_CHROMIUM=str(self.falso),
                      FALSO_ARGS=str(self.args), FALSO_MEDIDA=medida())
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            padrao = home / ".claude" / "state" / "shots" / "shot-390.png"
            self.assertTrue(padrao.is_file(), "o padrão é a pasta de estado do kit")
            self.assertIn(str(padrao), r.stdout)
            self.assertFalse((Path.cwd() / "shot-390.png").exists(), "não pode sujar a pasta atual")
            self.assertIn('"width": 390', self.args.read_text())

    def test_arquivo_local_vira_file_url(self):
        with casa_falsa() as (home, _):
            pagina = home / "p.html"
            pagina.write_text("<html></html>", encoding="utf-8")
            r = self.shot(str(pagina), "1280", str(home / "a.png"), home=home, cwd=home,
                          FALSO_MEDIDA=medida(largura=1280, conteudo=1280))
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("file://", self.args.read_text())
            self.assertIn('"width": 1280', self.args.read_text())

    @unittest.skipIf(not hasattr(os, "geteuid") or os.geteuid() == 0 or os.path.exists("/.dockerenv"),
                     "como root ou em contêiner o --no-sandbox é esperado")
    def test_sem_no_sandbox_quando_nao_e_root_nem_conteiner(self):
        with casa_falsa() as (home, _):
            for extra in ({}, {"FALSO_SEM_CDP": "1"}):
                r = self.shot("http://localhost:8080/", "390", str(home / "a.png"), home=home, FALSO_MEDIDA=medida(), **extra)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertNotIn("--no-sandbox", self.args.read_text())
                self.args.unlink()

    def test_no_sandbox_so_se_pedido_por_kit_sem_sandbox(self):
        with casa_falsa() as (home, _):
            r = self.shot("http://localhost:8080/", "390", str(home / "a.png"), home=home, FALSO_MEDIDA=medida(),
                          KIT_SEM_SANDBOX="1")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("--no-sandbox", self.args.read_text())

    def test_destinos_de_teste_sao_aceitos(self):
        with casa_falsa() as (home, _):
            (home / ".config" / "kit").mkdir(parents=True)
            (home / ".config" / "kit" / "config.json").write_text(json.dumps(
                {"staging_dominios": ["exemplo.test"], "staging": ["homolog.cliente.test", "pasta-sem-ponto"]}), encoding="utf-8")
            for url in ("http://localhost:8080/a", "http://127.0.0.1/", "https://reservas-staging.exemplo.test/x",
                        "https://homolog.cliente.test/"):
                with self.subTest(url=url):
                    r = self.shot(url, "390", str(home / "a.png"), home=home, FALSO_MEDIDA=medida())
                    self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_destinos_fora_da_lista_sao_recusados_com_mensagem_clara(self):
        with casa_falsa() as (home, _):
            (home / ".config" / "kit").mkdir(parents=True)
            (home / ".config" / "kit" / "config.json").write_text(json.dumps({"staging_dominios": ["exemplo.test"]}), encoding="utf-8")
            for url in ("https://example.com/", "http://localhost.evil.test/",
                        "http://127.0.0.1.evil.test/", "https://reservas.exemplo.test/", "https://reservas-staging.exemplo.test.evil.test/",
                        "http://169.254.169.254/latest/meta-data/", "http://10.0.0.5:8080/", "http://[::1]/"):
                with self.subTest(url=url):
                    r = self.shot(url, "390", str(home / "a.png"), home=home, FALSO_MEDIDA=medida())
                    self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                    self.assertIn("fora da lista de teste", r.stderr)
                    self.assertIn("staging", r.stderr)
            self.assertFalse(self.args.exists(), "o chromium nem pode ter sido chamado")

    def test_barra_invertida_e_arroba_no_endereco_sao_recusados(self):
        with casa_falsa() as (home, _):
            for url in ("http://0.0.0.0:18765\\@localhost/", "http://user:pw@localhost/", "http://localhost@evil.test/",
                        "http://localhost:80\\@evil.test/", "http://localhost\\.evil.test/", "https://x@127.0.0.1/"):
                with self.subTest(url=url):
                    r = self.shot(url, "390", str(home / "a.png"), home=home, FALSO_MEDIDA=medida())
                    self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                    self.assertIn("não aceito", r.stderr)
            self.assertFalse(self.args.exists())
            r = self.shot("http://localhost:8080/p?email=a@b.c#x\\y", "390", str(home / "a.png"), home=home, FALSO_MEDIDA=medida())
            self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
            r = self.shot("http://localhost:8080/p?email=a@b.c", "390", str(home / "a.png"), home=home, FALSO_MEDIDA=medida())
            self.assertEqual(r.returncode, 0, "@ na consulta (depois do host) não engana ninguém: " + r.stdout + r.stderr)

    def test_imagem_so_png_no_projeto_ou_na_pasta_de_estado_e_sem_sobrescrever_outro_arquivo(self):
        with casa_falsa() as (home, _):
            proj = home / "proj"
            proj.mkdir()
            (home / "fora").mkdir()
            (proj / "notas.png").write_text("não sou imagem", encoding="utf-8")
            (proj / "pasta.png").mkdir()
            (home / "fora" / "alvo.png").write_bytes(b"\x89PNG\r\n\x1a\nvelho")
            (proj / "atalho.png").symlink_to(home / "fora" / "alvo.png")
            recusados = (str(proj / "relatorio.md"), str(proj / "semextensao"), str(proj / "tela.PNG.txt"),
                         str(home / "fora" / "x.png"), "/tmp/kit-shot-teste.png", "../fora/x.png", str(proj / "notas.png"),
                         str(proj / "pasta.png"), str(proj / "atalho.png"), str(home / ".bashrc.png.sh"))
            for saida in recusados:
                with self.subTest(saida=saida):
                    r = self.shot("http://localhost:8080/", "390", saida, home=home, cwd=proj, FALSO_MEDIDA=medida())
                    self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                    self.assertTrue(r.stderr.strip())
            self.assertEqual((proj / "notas.png").read_text(encoding="utf-8"), "não sou imagem")
            self.assertEqual((home / "fora" / "alvo.png").read_bytes(), b"\x89PNG\r\n\x1a\nvelho")
            self.assertFalse(self.args.exists(), "recusou antes de abrir o chromium")
            (proj / "velha.png").write_bytes(b"\x89PNG\r\n\x1a\nantiga")
            for saida in (str(proj / "nova.png"), str(proj / "velha.png"), "tela.png",
                          str(home / ".claude" / "state" / "shots" / "outra.png")):
                with self.subTest(saida=saida):
                    r = self.shot("http://localhost:8080/", "390", saida, home=home, cwd=proj, FALSO_MEDIDA=medida())
                    self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_imagem_na_area_de_teste_e_nunca_por_atalho_para_fora(self):
        with casa_falsa() as (home, _):
            proj, fora, area = home / "proj", home / "fora", home / "testes" / "proj" / "20261230-qa"
            for p in (proj, fora, area):
                p.mkdir(parents=True)
            r = self.shot("http://localhost:8080/", "390", str(area / "tela.png"), home=home, cwd=proj, FALSO_MEDIDA=medida())
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertTrue((area / "tela.png").is_file())
            (area / "saida").symlink_to(fora, target_is_directory=True)
            r = self.shot("http://localhost:8080/", "390", str(area / "saida" / "a.png"), home=home, cwd=proj,
                          FALSO_MEDIDA=medida())
            self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
            (home / "testes").rename(home / "antiga")
            (home / "testes").symlink_to(fora, target_is_directory=True)
            r = self.shot("http://localhost:8080/", "390", str(home / "testes" / "a.png"), home=home, cwd=proj,
                          FALSO_MEDIDA=medida())
            self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
            self.assertEqual(list(fora.iterdir()), [])

    def test_arquivo_so_dentro_da_pasta_do_projeto_e_nunca_env(self):
        with casa_falsa() as (home, _):
            proj = home / "proj"
            proj.mkdir()
            (proj / "ok.html").write_text("<html></html>", encoding="utf-8")
            (proj / ".env.staging").write_text("A=1\n", encoding="utf-8")
            (proj / ".env").write_text("A=1\n", encoding="utf-8")
            (home / "fora.html").write_text("<html></html>", encoding="utf-8")
            (proj / "atalho.html").symlink_to(home / "fora.html")
            recusados = ("../fora.html", str(home / "fora.html"), (home / "fora.html").as_uri(), "/etc/passwd",
                         "file:///etc/passwd", ".env", ".env.staging", (proj / ".env").as_uri(), "atalho.html",
                         "file://outro-host/etc/passwd", "nao-existe.html")
            for entrada in recusados:
                with self.subTest(entrada=entrada):
                    r = self.shot(entrada, "390", str(proj / "a.png"), home=home, cwd=proj, FALSO_MEDIDA=medida())
                    self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                    self.assertIn("não aceito", r.stderr)
            for entrada in ("ok.html", str(proj / "ok.html"), (proj / "ok.html").as_uri()):
                with self.subTest(entrada=entrada):
                    r = self.shot(entrada, "390", str(proj / "a.png"), home=home, cwd=proj, FALSO_MEDIDA=medida())
                    self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_falha_na_medida_sai_com_1_e_diz_o_que_e(self):
        ruim = medida(conteudo=520, cortados=[{"tag": "button", "texto": "Reservar qu…"}],
                      pequenos=[{"tag": "a", "texto": "Sair", "w": 32, "h": 20}])
        with casa_falsa() as (home, _):
            r = self.shot("http://localhost:8080/", "390", str(home / "a.png"), home=home, FALSO_MEDIDA=ruim)
            saida = r.stdout + r.stderr
            self.assertEqual(r.returncode, 1, saida)
            self.assertIn("FALHOU", saida)
            self.assertIn("rolagem", saida)
            self.assertIn("520", saida)
            self.assertIn("cortado", saida)
            self.assertIn("Reservar qu", saida)
            self.assertIn("44", saida)
            self.assertIn("Sair", saida)

    def test_alvo_pequeno_so_conta_em_tela_de_celular(self):
        pequeno = medida(largura=1280, conteudo=1280, pequenos=[{"tag": "a", "texto": "Sair", "w": 32, "h": 20}])
        with casa_falsa() as (home, _):
            r = self.shot("http://localhost:8080/", "1280", str(home / "a.png"), home=home, FALSO_MEDIDA=pequeno)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_sem_medida_avisa_que_precisa_conferir_a_mao(self):
        with casa_falsa() as (home, _):
            r = self.shot("http://localhost:8080/", "390", str(home / "a.png"), home=home, FALSO_MEDIDA="")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("indisponível", r.stdout + r.stderr)
            self.assertTrue((home / "a.png").is_file())

    def test_chromium_que_nao_gera_a_imagem_sai_com_3(self):
        with casa_falsa() as (home, _):
            r = self.shot("http://localhost:8080/", "390", str(home / "sem" / "a.png"), home=home,
                          FALSO_MEDIDA=medida(), FALSO_SAIDA="1")
            self.assertEqual(r.returncode, 3, r.stdout + r.stderr)


PAGINA_BOA = """<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<style>body{margin:0;font:16px sans-serif}button{min-height:48px;min-width:48px;padding:0 16px}
.quadro{overflow-x:auto}table{border-collapse:collapse;width:900px}td{padding:12px;border:1px solid #888}</style>
<h1>Reservas</h1><button>Reservar</button><div class=quadro><table><tr><td>Quadra 1</td><td>08:00 → 09:00</td><td>Livre</td>
<td>Quadra 2</td><td>09:00 → 10:00</td><td>Ocupada</td></tr></table></div>"""
PAGINA_LARGA = PAGINA_BOA.replace('<div class=quadro>', '<div>')
PAGINA_PEQUENA = PAGINA_BOA.replace("<button>Reservar</button>", '<button style="min-height:20px;min-width:30px;padding:0">Sair</button>')
PAGINA_CORTADA = PAGINA_BOA.replace("<button>Reservar</button>", '<p style="width:60px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">Quadra coberta</p><button>Reservar</button>')


@unittest.skipUnless(CHROMIUM_REAL, "sem chromium nesta máquina")
class TestChromiumReal(unittest.TestCase):
    """Chromium de verdade. As páginas de arquivo abrem na hora; página por http pode demorar (rede do chromium)."""

    @classmethod
    def setUpClass(cls):
        cls.pasta = Path(tempfile.mkdtemp(prefix="shot-real-"))
        for nome, html in (("boa", PAGINA_BOA), ("larga", PAGINA_LARGA), ("pequena", PAGINA_PEQUENA), ("cortada", PAGINA_CORTADA)):
            (cls.pasta / f"{nome}.html").write_text(html, encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.pasta, True)

    def shot(self, endereco, largura, home):
        saida = self.pasta / f"tela-{largura}.png"
        r = rodar(KIT_PY, "shot", endereco, str(largura), str(saida), home=home, timeout=150, cwd=self.pasta,
                  KIT_CHROMIUM=CHROMIUM_REAL)
        return r, saida

    def arquivo(self, pagina, largura, home):
        return self.shot((self.pasta / f"{pagina}.html").as_uri(), largura, home)

    def test_pagina_boa_passa_nas_duas_larguras_e_gera_png_na_largura_pedida(self):
        with casa_falsa() as (home, _):
            for largura in (390, 1280):
                r, saida = self.arquivo("boa", largura, home)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                dados = saida.read_bytes()
                self.assertTrue(dados.startswith(b"\x89PNG"))
                self.assertEqual(struct.unpack(">I", dados[16:20])[0], largura)
                self.assertNotIn("indisponível", r.stdout)

    def test_quadro_largo_fora_do_quadro_reprova_por_rolagem_lateral(self):
        with casa_falsa() as (home, _):
            r, _ = self.arquivo("larga", 390, home)
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertIn("rolagem", r.stdout + r.stderr)

    def test_alvo_pequeno_reprova_no_celular_e_nao_no_computador(self):
        with casa_falsa() as (home, _):
            r, _ = self.arquivo("pequena", 390, home)
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertIn("44", r.stdout + r.stderr)
            r, _ = self.arquivo("pequena", 1280, home)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_texto_cortado_com_reticencias_reprova(self):
        with casa_falsa() as (home, _):
            r, _ = self.arquivo("cortada", 390, home)
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertIn("cortado", r.stdout + r.stderr)

    def test_pagina_por_http_tambem_e_medida(self):
        class Quieto(http.server.SimpleHTTPRequestHandler):
            def log_message(self, *a, **k):
                pass

        servidor = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quieto, directory=str(self.pasta)))
        threading.Thread(target=servidor.serve_forever, daemon=True).start()
        self.addCleanup(servidor.server_close)
        self.addCleanup(servidor.shutdown)
        with casa_falsa() as (home, _):
            r, saida = self.shot(f"http://127.0.0.1:{servidor.server_port}/larga.html", 390, home)
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertIn("rolagem", r.stdout + r.stderr)
            self.assertTrue(saida.is_file())


if __name__ == "__main__":
    unittest.main()
