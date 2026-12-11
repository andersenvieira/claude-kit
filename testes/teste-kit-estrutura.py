#!/usr/bin/env python3
"""Testes de estrutura do kit v3: tudo que é citado existe, frontmatter válido, papéis travados,
orçamento de tamanho do núcleo, lista do LEIA-PRIMEIRO bate com o repositório e nada de segredo.
Uso: python3 testes/teste-kit-estrutura.py"""
import re
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parent.parent
NUCLEO = (KIT / "nucleo/CLAUDE.md").read_text(encoding="utf-8")
AGENTES = {p.stem: p.read_text(encoding="utf-8") for p in (KIT / "agents").glob("*.md")}
SKILLS = {p.parent.name: p.read_text(encoding="utf-8") for p in (KIT / "skills").glob("*/SKILL.md")}
FERRAMENTAS = {"Read", "Grep", "Glob", "Bash", "Write", "Edit", "WebSearch", "WebFetch", "Agent", "NotebookEdit"}


def frontmatter(texto):
    m = re.match(r"---\n(.*?)\n---\n", texto, re.S)
    if not m:
        return None
    campos = {}
    for linha in m.group(1).splitlines():
        if ":" in linha:
            k, v = linha.split(":", 1)
            campos[k.strip()] = v.strip()
    return campos


def lista(valor):
    return {x.strip() for x in valor.split(",") if x.strip()}


class Nucleo(unittest.TestCase):
    def test_orcamento_de_tamanho(self):
        # v2.3 tinha 4708 bytes; v3 promete ficar abaixo de 3400 (~850 tokens)
        self.assertLess(len(NUCLEO.encode("utf-8")), 3400)
        self.assertLessEqual(len(NUCLEO.splitlines()), 50)

    def test_sem_regras_da_v2(self):
        for proibido in ["[nível", "Ficha do pedido", "100k", "Tempo com faixa", "no máximo uma alternativa", "cerebro.py"]:
            self.assertNotIn(proibido, NUCLEO, proibido)

    def test_fecha_com_recomendacao_e_proxima_acao(self):
        self.assertIn("recomendação clara e a próxima ação", NUCLEO)

    def test_agentes_e_skills_citados_existem(self):
        for nome in re.findall(r"`([a-z][a-z-]+)`", NUCLEO):
            if (KIT / f"hooks/{nome}.py").exists():
                self.assertTrue((KIT / f"hooks/{nome}.py").exists(), nome)
            elif nome.startswith("docs") or nome in {"isolation", "kit"}:
                continue
            else:
                self.assertTrue(nome in AGENTES or nome in SKILLS, f"citado e não existe: {nome}")

    def test_todo_agente_aparece_no_nucleo(self):
        for nome in AGENTES:
            self.assertIn(f"`{nome}`", NUCLEO, f"agente sem roteamento no núcleo: {nome}")


class Agentes(unittest.TestCase):
    def test_frontmatter_valido(self):
        for nome, texto in AGENTES.items():
            fm = frontmatter(texto)
            self.assertIsNotNone(fm, nome)
            self.assertEqual(fm.get("name"), nome)
            self.assertTrue(len(fm.get("description", "")) > 40, nome)
            self.assertIn(fm.get("model"), {"opus", "sonnet", "haiku", "inherit"}, nome)
            for campo in ("tools", "disallowedTools"):
                if campo in fm:
                    self.assertTrue(lista(fm[campo]) <= FERRAMENTAS, f"{nome}.{campo}")
            if "skills" in fm:
                for s in lista(fm["skills"]):
                    self.assertIn(s, SKILLS, f"{nome} carrega skill inexistente {s}")

    def test_ninguem_chama_subagente(self):
        # subagente não cria subagente: a orquestração é do gerente (sessão principal)
        for nome, texto in AGENTES.items():
            fm = frontmatter(texto)
            fechado = "tools" in fm and "Agent" not in lista(fm["tools"])
            self.assertTrue(fechado or "Agent" in lista(fm.get("disallowedTools", "")), nome)

    def test_papeis_de_so_leitura_nao_editam(self):
        for nome in ("qa", "revisor-seg"):
            fm = frontmatter(AGENTES[nome])
            self.assertFalse({"Edit", "Write"} & lista(fm.get("tools", "")), nome)
            if "tools" not in fm:
                self.fail(f"{nome} precisa de lista fechada de ferramentas")

    def test_qa_da_veredito(self):
        self.assertIn("APROVADO ou REPROVADO", AGENTES["qa"])

    def test_devops_exige_qa_e_ok(self):
        texto = AGENTES["devops"]
        self.assertIn("QA aprovou", texto)
        self.assertIn("ok", texto)
        self.assertIn("backup", texto)

    def test_so_devops_publica(self):
        for nome, texto in AGENTES.items():
            if nome != "devops" and nome in ("dev-front", "dev-back"):
                self.assertIn("Não faça merge, deploy", texto, nome)

    def test_analista_nao_cita_preco_sem_tabela(self):
        self.assertIn("preço: decisão do dono", AGENTES["analista"])


class Skills(unittest.TestCase):
    def test_frontmatter_valido(self):
        for nome, texto in SKILLS.items():
            fm = frontmatter(texto)
            self.assertIsNotNone(fm, nome)
            self.assertEqual(fm.get("name"), nome)
            self.assertTrue(len(fm.get("description", "")) > 40, nome)

    def test_gatilhos_nao_se_repetem(self):
        # cada frase-gatilho entre aspas na descrição pertence a uma skill só (evita duas disputando o pedido)
        donos = {}
        for nome, texto in SKILLS.items():
            for frase in re.findall(r'"([^"]+)"', frontmatter(texto).get("description", "")):
                self.assertNotIn(frase.lower(), donos, f"{frase} em {nome} e {donos.get(frase.lower())}")
                donos[frase.lower()] = nome
        self.assertLessEqual(sum(len(frontmatter(t).get("description", "")) for t in SKILLS.values()), 2200)

    def test_sem_ficha_obrigatoria(self):
        for nome, texto in SKILLS.items():
            self.assertNotIn("Ficha do pedido", texto, nome)
            self.assertNotIn("[nível", texto, nome)

    def test_desenvolvimento_cita_so_agentes_que_existem(self):
        for nome in re.findall(r"`([a-z][a-z-]+)`", SKILLS["desenvolvimento"]):
            if nome in {"isolation", "kit"} or (KIT / f"hooks/{nome}.py").exists():
                continue
            self.assertTrue(nome in AGENTES or nome in SKILLS, nome)

    def test_auxiliares_citados_existem(self):
        for nome, texto in SKILLS.items():
            for arq in re.findall(r"`([a-z0-9-]+\.md)`", texto):
                if arq in {"ESCOPO_PENTEST.md"}:
                    continue
                self.assertTrue((KIT / "skills" / nome / arq).exists(), f"{nome}: {arq}")


class Manual(unittest.TestCase):
    def test_lista_bate_com_repositorio(self):
        leia = (KIT / "LEIA-PRIMEIRO.md").read_text(encoding="utf-8")
        bloco = leia.split("## 5. Arquivos que o kit cria", 1)[1].split("```")[1]
        listados = {l.split()[0].replace("~/.claude/", "") for l in bloco.strip().splitlines()}
        listados -= {"CLAUDE.md", "kit-versao"}
        reais = set()
        for pasta in ("agents", "skills", "commands", "hooks", "kit"):
            for p in (KIT / pasta).rglob("*"):
                if p.is_file() and "__pycache__" not in p.parts:
                    reais.add(str(p.relative_to(KIT)))
        self.assertEqual(listados, reais)

    def test_settings_cita_os_hooks_que_existem(self):
        settings = (KIT / "settings.md").read_text(encoding="utf-8")
        for p in (KIT / "hooks").glob("*.py"):
            self.assertIn(f"`{p.stem}`", settings, p.stem)

    def test_comandos_documentados(self):
        # todo comando do kit aparece em COMANDOS.md, e nenhum nome antigo confuso volta
        comandos = (KIT / "kit/COMANDOS.md").read_text(encoding="utf-8")
        fonte = (KIT / "kit/kit.py").read_text(encoding="utf-8")
        nomes = re.search(r"COMANDOS = \{(.*?)\}", fonte, re.S).group(1)
        for nome in re.findall(r'"([a-z-]+)":', nomes):
            self.assertIn(f"kit {nome}", comandos, nome)
        for antigo in ("cerebro.py", "mapa.py", "drill.py", "explorador"):
            self.assertNotIn(antigo, comandos + NUCLEO + "".join(SKILLS.values()), antigo)

    def test_versao(self):
        self.assertTrue((KIT / "VERSAO").read_text().strip().startswith("3."))


class SemSegredo(unittest.TestCase):
    PADROES = [
        r"\b(?!127\.0\.0\.1\b|0\.0\.0\.0\b)(?:\d{1,3}\.){3}\d{1,3}\b",  # IP (loopback liberado)
        r"sk-ant-[A-Za-z0-9_-]{10,}",                 # chave Anthropic
        r"gh[pousr]_[A-Za-z0-9]{20,}",                # token GitHub
        r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
        r"(?i)(senha|password|token|secret)\s*[:=]\s*['\"][^'\"<>{}]{6,}['\"]",
        r"[A-Za-z0-9._%+-]+@(?!users\.noreply)[A-Za-z0-9.-]+\.(?:com|br|net|io)\b",
    ]

    def test_nenhum_arquivo_tem_segredo(self):
        achados = []
        for p in KIT.rglob("*"):
            if not p.is_file() or ".git" in p.parts or "__pycache__" in p.parts or p.suffix == ".pyc":
                continue
            if p.name in {"teste-kit-estrutura.py", "teste-aviso-risco.sh", "teste-kit-hooks.py"}:
                continue
            texto = p.read_text(encoding="utf-8", errors="ignore")
            for padrao in self.PADROES:
                for m in re.finditer(padrao, texto):
                    achados.append(f"{p.relative_to(KIT)}: {m.group(0)[:40]}")
        self.assertEqual(achados, [])


if __name__ == "__main__":
    unittest.main(verbosity=1)
