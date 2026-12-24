"""guarda-docs: protege o settings.json e os hooks instalados em ~/.claude (pedem ok do dono) e mantém as regras de docs/."""
import datetime
import json
import os
import time
import unittest
from pathlib import Path

from testes.ajuda import HOOKS, casa_falsa, rodar

HOOK = HOOKS / "guarda-docs.py"


def chamar(home, ferramenta, caminho, **env):
    ti = {"file_path": str(caminho)}
    if ferramenta == "Write":
        ti["content"] = "x\n"
    elif ferramenta == "MultiEdit":
        ti["edits"] = [{"old_string": "a", "new_string": "b"}]
    else:
        ti.update(old_string="a", new_string="b")
    r = rodar(HOOK, home=home, entrada=json.dumps({"tool_name": ferramenta, "tool_input": ti}), **env)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)["hookSpecificOutput"] if r.stdout.strip().startswith("{\"hookSpecificOutput") else None


class TestProtecaoDoKitInstalado(unittest.TestCase):
    def test_pede_ok_para_settings_e_hooks_instalados(self):
        with casa_falsa() as (home, claude):
            for ferramenta in ("Write", "Edit", "MultiEdit"):
                for rel in ("settings.json", "settings.local.json", "hooks/aviso-risco.py", "hooks/sub/x.py",
                            "agents/../settings.json", "hooks/../hooks/guarda-docs.py"):
                    with self.subTest(ferramenta=ferramenta, rel=rel):
                        s = chamar(home, ferramenta, claude / rel)
                        self.assertIsNotNone(s, rel)
                        self.assertEqual(s["permissionDecision"], "ask")
                        self.assertIn("dono", s["permissionDecisionReason"])

    def test_vale_para_o_destino_de_CLAUDE_CONFIG_DIR(self):
        with casa_falsa() as (home, claude):
            outro = home / "outro-claude"
            outro.mkdir()
            s = chamar(home, "Edit", outro / "settings.json", CLAUDE_CONFIG_DIR=outro)
            self.assertEqual(s["permissionDecision"], "ask")

    def test_link_para_o_settings_tambem_e_protegido(self):
        with casa_falsa() as (home, claude):
            (claude / "settings.json").write_text("{}", encoding="utf-8")
            try:
                (home / "atalho.json").symlink_to(claude / "settings.json")
            except OSError:
                self.skipTest("sem link simbólico")
            self.assertEqual(chamar(home, "Edit", home / "atalho.json")["permissionDecision"], "ask")

    def test_nao_atrapalha_o_resto(self):
        with casa_falsa() as (home, claude):
            for caminho in (claude / "agents" / "dev.md", claude / "rules" / "maquina.md",
                            claude / "memory" / "MEMORY.md", home / "dev" / "kit" / "hooks" / "x.py",
                            home / "dev" / "app" / ".claude" / "settings.json", claude / "hooks.md",
                            claude / "settings.json.bak-1"):
                with self.subTest(caminho=str(caminho)):
                    self.assertIsNone(chamar(home, "Edit", caminho))

    def test_regras_de_docs_continuam(self):
        with casa_falsa() as (home, claude):
            docs = home / "docs"
            docs.mkdir()
            ti = {"file_path": str(docs / "a.md"), "content": "senha: abc123XYZ789qq\n"}
            r = rodar(HOOK, home=home, entrada=json.dumps({"tool_name": "Write", "tool_input": ti}))
            self.assertEqual(json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"], "deny")


class TestAvisoDe12KB(unittest.TestCase):
    """Arquivo grande avisa uma vez por arquivo e por sessão; o estado não cresce sem limite."""

    def setUp(self):
        self._cm = casa_falsa()
        self.home, self.claude = self._cm.__enter__()
        self.docs = self.home / "docs"
        self.docs.mkdir()
        self.estado = self.claude / "state" / "guarda-docs-avisos.json"

    def tearDown(self):
        self._cm.__exit__(None, None, None)

    def grande(self, nome="a.md"):
        f = self.docs / nome
        f.write_text("linha de texto comum\n" * 700, encoding="utf-8")  # mais de 12 KB
        return f

    def editar(self, arquivo, sessao="s1", novo="b"):
        dados = {"tool_name": "Edit", "tool_input": {"file_path": str(arquivo), "old_string": "linha", "new_string": novo}}
        if sessao:
            dados["session_id"] = sessao
        r = rodar(HOOK, home=self.home, entrada=json.dumps(dados))
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip()

    def test_avisa_na_primeira_e_cala_na_seguinte_da_mesma_sessao(self):
        f = self.grande()
        self.assertIn("passa de 12 KB", self.editar(f))
        self.assertEqual(self.editar(f), "")
        self.assertEqual(self.editar(f), "")

    def test_outro_arquivo_ou_outra_sessao_avisa_de_novo(self):
        f, g = self.grande("a.md"), self.grande("b.md")
        self.assertIn("a.md", self.editar(f))
        self.assertIn("b.md", self.editar(g))
        self.assertIn("a.md", self.editar(f, sessao="s2"))
        self.assertEqual(self.editar(f, sessao="s2"), "")

    def test_sem_sessao_avisa_sempre(self):
        f = self.grande()
        self.assertIn("12 KB", self.editar(f, sessao=""))
        self.assertIn("12 KB", self.editar(f, sessao=""))
        self.assertFalse(self.estado.exists())

    def test_nao_marca_como_avisado_o_que_nao_apareceu(self):
        f = self.grande()
        r = self.editar(f, novo="CPF 123.456.789-09")  # vira pergunta: o aviso de tamanho não é mostrado
        self.assertIn("ask", r)
        self.assertIn("12 KB", self.editar(f))

    def test_outros_avisos_e_as_negacoes_continuam_a_cada_vez(self):
        f = self.grande()
        self.editar(f)
        amanha = datetime.date.today() + datetime.timedelta(days=1)
        if amanha.year == datetime.date.today().year:
            futuro = f"ultimo: {amanha.day}/{amanha.month} depois\n"
            for _ in range(2):
                r = self.editar(f, novo=futuro)
                self.assertIn("data futura", r)
                self.assertNotIn("12 KB", r)
        for _ in range(2):
            self.assertIn("deny", self.editar(f, novo="senha: abc123XYZ789qq"))

    def test_o_estado_nao_cresce_sem_limite(self):
        agora = time.time()
        self.estado.parent.mkdir(parents=True)
        antigo = {f"velha{n}": {"t": agora - 3 * 86400, "a": ["/x"]} for n in range(50)}
        self.estado.write_text(json.dumps(antigo), encoding="utf-8")
        f = self.grande()
        self.editar(f, sessao="nova")
        dados = json.loads(self.estado.read_text(encoding="utf-8"))
        self.assertEqual(list(dados), ["nova"])
        for n in range(60):  # muitos arquivos na mesma sessão: o registro para num teto
            self.editar(self.grande(f"c{n}.md"), sessao="nova")
        dados = json.loads(self.estado.read_text(encoding="utf-8"))
        self.assertLessEqual(len(dados["nova"]["a"]), 50)
        self.assertLess(self.estado.stat().st_size, 20_000)

    def test_estado_quebrado_ou_ilegivel_nao_derruba(self):
        self.estado.parent.mkdir(parents=True)
        f = self.grande()
        for lixo in ("", "{", "[]", '{"s1": 7}', '{"s1": {"a": 3, "t": "x"}}'):
            self.estado.write_text(lixo, encoding="utf-8")
            self.assertIn("12 KB", self.editar(f), lixo)
            self.estado.unlink()
        self.estado.mkdir()  # o caminho do estado virou pasta: avisa e não quebra
        self.assertIn("12 KB", self.editar(f))


class TestVariavelDeSegredoComValor(unittest.TestCase):
    """`DB_PASSWORD=valor` (e *_SECRET, *_TOKEN, *_KEY) não entra em docs/; o nome sozinho e o que é só modelo passam."""
    NEGA = (
        "DB_PASSWORD=valor", "DB_PASSWORD=hunter2", "DB_PASSWORD='valor'", 'DB_PASSWORD="valor"',
        "export DB_PASSWORD=valor", "`DB_PASSWORD=valor`", "DB_PASSWORD = valor", "DB_PASSWORD: valor",
        "APP_SECRET=valor", "STRIPE_SECRET=abc", "GITHUB_TOKEN=abc", "API_TOKEN=abc", "APP_KEY=abc",
        "AWS_SECRET_ACCESS_KEY=abc", "MAIL_PASSWORD=abc", "REDIS_PASSWORD=abc", "PASSWORD=abc",
        "docker run -e DB_PASSWORD=valor app", "- DB_PASSWORD=valor\n- DB_USER=app", "DB_USER=app\nDB_PASSWORD=abc\n",
        "APP_KEY=base64:abcdef", "DB_SENHA=abc",
        "DB_PASSWORD=x1", "DB_PASSWORD: abc123", "export DB_PASSWORD=x1", "`DB_PASSWORD=x1`", "DB_PASSWORD='x1'",
        'DB_PASSWORD="x1"', "DB_PASSWORD=senha", "PGPASSWORD=abc", "SECRET_KEY=abc", "ACCESS_KEY=abc", "PRIVATE_KEY=abc",
        "ENCRYPTION_KEY=abc", "JWT_SECRET=abc", "ADMIN_TOKEN=abc", "DB_PASSWORD=123456", "TOKEN=abc123",
        "STRIPE_API_KEY=abc", "AWS_ACCESS_KEY=abc", "- DB_PASSWORD=x1", "env: DB_PASSWORD=x1",
        # _KEY: nega todos, menos os que a lista de isentos justifica
        "SUPABASE_SERVICE_ROLE_KEY=abc", "STRIPE_KEY=abc", "PUSHER_KEY=abc", "AWS_KEY=abc", "SSH_KEY=abc", "SECRET_KEY: abc",
        "MAILGUN_KEY=abc", "SESSION_KEY=abc", "export SSH_KEY=abc",
        # sem o "_" antes de KEY
        "APPKEY=abc", "SECRETKEY=abc", "ACCESSKEY=abc", "PRIVATEKEY=abc", "APIKEY=abc", "MY_APPKEY=abc",
        # limite so isenta com valor numerico; modelo so isenta sem digito
        "MAX_TOKEN=abc123", "MAX_TOKEN=abc", "MIN_PASSWORD=hunter", "LIMIT_TOKEN=x1", "API_KEY=sua-chave-123",
        "API_KEY=changeme1", "DB_PASSWORD=your-password2", "TOKEN: string2", "API_KEY=example123",
    )
    PASSA = (
        "DB_PASSWORD", "A variável DB_PASSWORD guarda a senha do banco.", "DB_PASSWORD=", "`DB_PASSWORD=`",
        "DB_PASSWORD=\nDB_USER=app", "DB_PASSWORD=<sua-senha>", "DB_PASSWORD='<sua-senha>'", "DB_PASSWORD=***",
        "DB_PASSWORD='***'", "DB_PASSWORD=[SENHA-FORA]", "DB_PASSWORD=${DB_PASSWORD}", "DB_PASSWORD=$SENHA",
        "DB_PASSWORD=$(cat /run/secrets/db)", "DB_PASSWORD=\"\"", "DB_PASSWORD=...", "APP_KEY=", "APP_SECRET=<segredo>",
        "GITHUB_TOKEN=<token>", "API_TOKEN=***", "MAX_TOKENS=4000", "TOKEN_TTL=3600", "SSH_KEY_PATH=/root/.ssh/id",
        "PWD=/home/app", "DB_HOST=localhost\nDB_PORT=3306", "| DB_PASSWORD | senha do banco |",
        "token = request.token", "password: o dono informa na instalação", "GITHUB_TOKEN={{ secrets.GITHUB_TOKEN }}",
        "DB_PASSWORD=[oculto]", "DB_PASSWORD=xxxx",
        # texto comum de documento (achados do qa): sudoers, colunas, tipos, modelos
        "NOPASSWD: ALL", "NOPASSWD = ...", "usuario ALL=(ALL) NOPASSWD: ALL", "%sudo ALL=(ALL:ALL) NOPASSWD:ALL",
        "PRIMARY_KEY=id", "FOREIGN_KEY: id", "CACHE_KEY=users", "SORT_KEY=ts", "MAX_TOKEN=100", "MIN_TOKEN=5",
        "CSRF_TOKEN: obrigatório", "PASSWORD: obrigatório", "TOKEN: string", "TOKEN: opcional", "PASSWORD: required",
        "API_KEY=sua-chave-aqui", "API_KEY=changeme", "API_KEY=seu-token", "DB_PASSWORD=your-password",
        "DB_PASSWORD=(vazio)", "DB_PASSWORD=(sem senha)", "PARTITION_KEY=id",
        "PUBLIC_KEY=abc", "SSH_PUBLIC_KEY=ssh-rsa", "HASH_KEY=id", "RANGE_KEY=ts", "SHARD_KEY=tenant", "INDEX_KEY=name",
        "UNIQUE_KEY=email", "LOOKUP_KEY=slug", "KEY=value", "MAX_TOKEN=100", "MAX_TOKEN=1.5", "LIMIT_TOKEN=4000",
        "COUNT_PASSWORD=3", "MAX_TOKEN: 100", "API_KEY=seu-token-aqui", "TOKEN: string", "API_KEY=Changeme",
    )

    def decisao(self, texto):
        with casa_falsa() as (home, _):
            docs = home / "docs"
            docs.mkdir()
            ti = {"file_path": str(docs / "a.md"), "content": texto + "\n"}
            r = rodar(HOOK, home=home, entrada=json.dumps({"tool_name": "Write", "tool_input": ti}))
            self.assertEqual(r.returncode, 0, r.stderr)
            if not r.stdout.strip().startswith("{\"hookSpecificOutput"):
                return None
            return json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"]

    def test_variavel_de_segredo_com_valor_e_negada(self):
        for texto in self.NEGA:
            self.assertEqual(self.decisao(texto), "deny", texto)

    def test_nome_sem_valor_e_modelo_passam(self):
        for texto in self.PASSA:
            self.assertIsNone(self.decisao(texto), texto)

    def test_vale_tambem_em_edit_e_multiedit(self):
        with casa_falsa() as (home, _):
            docs = home / "docs"
            docs.mkdir()
            for ti, nome in (({"file_path": str(docs / "a.md"), "old_string": "x", "new_string": "DB_PASSWORD=valor"}, "Edit"),
                             ({"file_path": str(docs / "a.md"), "edits": [{"old_string": "x", "new_string": "APP_KEY=abc"}]}, "MultiEdit")):
                r = rodar(HOOK, home=home, entrada=json.dumps({"tool_name": nome, "tool_input": ti}))
                self.assertEqual(json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"], "deny", nome)

    def test_fora_de_docs_nao_muda(self):
        with casa_falsa() as (home, _):
            ti = {"file_path": str(home / "app" / ".env.example"), "content": "DB_PASSWORD=valor\n"}
            r = rodar(HOOK, home=home, entrada=json.dumps({"tool_name": "Write", "tool_input": ti}))
            self.assertEqual(r.stdout.strip(), "")


class TestTempoLinear(unittest.TestCase):
    """Texto grande e hostil nao pode passar dos 5 s do hook (estourou, a escrita passaria sem conferir)."""

    def tempo(self, texto):
        with casa_falsa() as (home, _):
            docs = home / "docs"
            docs.mkdir()
            ti = {"file_path": str(docs / "a.md"), "content": texto}
            t = time.monotonic()
            r = rodar(HOOK, home=home, entrada=json.dumps({"tool_name": "Write", "tool_input": ti}))
            self.assertEqual(r.returncode, 0, r.stderr)
            return time.monotonic() - t, r.stdout

    def test_100_kb_e_400_kb_de_formas_hostis_em_menos_de_2_s(self):
        formas = {"token=": "token=", "token= e valor sem digito": "token=aaaa", "password: ": "password: ", "senha=": "senha=",
                  "secret e espacos": "secret" + " " * 20, "api_key": "api_key=", "variavel": "A_" * 8 + "TOKEN=x ",
                  "chave": "_KEY", "sem separador": "A_B ", "cpf junto": "token=a 123.456.789-09 "}
        for nome, trecho in formas.items():
            for tamanho in (100_000, 400_000):
                with self.subTest(nome, tamanho=tamanho):
                    seg, _ = self.tempo((trecho * (tamanho // len(trecho) + 1))[:tamanho] + "\n")
                    self.assertLess(seg, 2.0)

    def test_cpf_com_token_hostil_e_senha_curta_em_menos_de_2_s(self):
        seg, saida = self.tempo("token=" * 20000 + " CPF 123.456.789-09\n")
        self.assertLess(seg, 2.0)

    def test_o_que_era_negado_continua_negado(self):
        for texto in ("token=a1b2c3d4e5f6g7h8", "password: Abcdef123456", "senha = x1y2z3w4v5u6t7", "api_key=sk12abc34def56g"):
            with self.subTest(texto):
                _, saida = self.tempo(texto + "\n")
                self.assertEqual(json.loads(saida)["hookSpecificOutput"]["permissionDecision"], "deny")


if __name__ == "__main__":
    unittest.main()
