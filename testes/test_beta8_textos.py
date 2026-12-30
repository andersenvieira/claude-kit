"""beta.8, texto e tela: a lista de proibidos funciona de verdade com grep, e as skills, os agentes, o núcleo e o
settings.md carregam as regras combinadas. Só biblioteca padrão."""
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from testes.ajuda import RAIZ

PROIBIDOS = RAIZ / "skills/texto-interface/proibidos.txt"
SKILL_TEXTO = RAIZ / "skills/texto-interface/SKILL.md"
SKILL_FRONT = RAIZ / "skills/frontend/SKILL.md"


def ler(rel):
    return (RAIZ / rel).read_text(encoding="utf-8")


def grep(texto):
    """Roda o grep exatamente como o qa roda (-niEf), num arquivo de tela de mentira. Devolve as linhas achadas."""
    with tempfile.TemporaryDirectory() as d:
        tela = Path(d) / "tela.blade.php"
        tela.write_text(texto + "\n", encoding="utf-8")
        r = subprocess.run(["grep", "-niEf", str(PROIBIDOS), str(tela)], capture_output=True, text=True, encoding="utf-8",
                           env={**os.environ, "LC_ALL": "C.UTF-8"})
    assert r.returncode in (0, 1), r.stderr
    return r.stdout.strip().splitlines()


class TestProibidosComGrepDeVerdade(unittest.TestCase):
    def test_arquivo_sem_linha_vazia_nem_comentario(self):
        linhas = PROIBIDOS.read_text(encoding="utf-8").splitlines()
        self.assertGreater(len(linhas), 10)
        for n, linha in enumerate(linhas, 1):
            with self.subTest(linha=n):
                self.assertTrue(linha.strip(), "linha vazia casa com tudo")
                self.assertFalse(linha.startswith("#"), "grep -f não tem comentário")

    def test_cada_padrao_e_uma_regex_valida_do_grep(self):
        for linha in PROIBIDOS.read_text(encoding="utf-8").splitlines():
            with self.subTest(padrao=linha):
                r = subprocess.run(["grep", "-qEi", "-e", linha], input="x", capture_output=True, text=True,
                                   env={**os.environ, "LC_ALL": "C.UTF-8"})
                self.assertIn(r.returncode, (0, 1), r.stderr)

    def test_frases_proibidas_sao_achadas(self):
        for frase in ("Ao clicar aqui você confirma", "Clique aqui para reservar", "Toque no botão abaixo", "O sistema irá avisar você",
                      "O sistema vai enviar um e-mail", "Reserva em menos de 2 minutos", "Leva apenas um instante",
                      "Em poucos segundos", "Pagamento rápido", "Confirmação instantânea", "Pagamento seguro",
                      "Garantia de vaga", "100% online", "Reserva confirmada!", "Tudo certo! Até lá", "Aguarde um pouquinho",
                      "Seu botãozinho", "Quadra 1 · Coberta", "Ver mais →", "→ Ver mais", "Quadra →", "O jogo termina às 14:00",
                      "Começo: 13:00", "Hora inicial", "Tempo de jogo", "Por favor, aguarde", "Ops, algo deu errado",
                      "<small>Escolha a data</small>", '<span class="text-xs">Data</span>', "font-size: 10px"):
            with self.subTest(frase=frase):
                self.assertTrue(grep(frase), f"não achou: {frase}")

    def test_frases_boas_passam(self):
        for frase in ("Início", "Término", "Duração", "Valor", "Nome de exibição no painel", "Reservar", "Cancelar reserva",
                      "13:00 → 14:00", "08:30 → 09:30", "Este horário já foi reservado. Escolha outro.",
                      "Reserva confirmada: Quadra 2, 13:00 → 14:00.", "Nenhuma reserva ainda.", "Horários disponíveis",
                      "Quadra 2", "R$ 1.234,56", "31/12/2026", "Partidas abertas", "Vizinho da quadra 3", "Cozinha"):
            with self.subTest(frase=frase):
                self.assertEqual(grep(frase), [], f"achou à toa: {frase}")


class TestSkillsDeTela(unittest.TestCase):
    def test_texto_interface_tem_as_regras_combinadas(self):
        t = SKILL_TEXTO.read_text(encoding="utf-8")
        self.assertTrue(t.startswith("---\nname: texto-interface\n"))
        for termo in ("Início", "Término", "Duração", "Valor", "Nome de exibição no painel", "13:00 → 14:00", "docs/textos-ui.md",
                      "proibidos.txt", "grep -rniEf", "Reservar", "verbo", "substantivo",
                      "exclamação", "diminutivo", "kit shot"):
            with self.subTest(termo=termo):
                self.assertIn(termo.lower(), t.lower())
        self.assertRegex(t, r"(?i)o analista valida")
        self.assertRegex(t, r"(?i)uma frase")

    def test_texto_interface_nomeia_os_apps_de_referencia(self):
        t = SKILL_TEXTO.read_text(encoding="utf-8")
        for nome in ("Playtomic", "Airbnb", "Booking"):
            self.assertIn(nome, t)

    def test_devops_continua_unico_e_o_ok_do_gerente_nao_basta(self):
        for arq in ("agents/devops.md", "nucleo/CLAUDE.md"):
            t = (RAIZ / arq).read_text(encoding="utf-8")
            with self.subTest(arq=arq):
                self.assertNotIn("repassado", t)
                self.assertRegex(t, r"(?i)o ok que o gerente cita[^.]*não basta|ok que o gerente cita, o de outro agente")
                self.assertNotRegex(t, r"ou o gerente, com ok direto")
        nucleo = (RAIZ / "nucleo/CLAUDE.md").read_text(encoding="utf-8")
        self.assertIn("`devops`: único que faz merge, publica ou mexe em servidor.", nucleo)
        self.assertLess(len(nucleo.encode("utf-8")), 6000)

    def test_staging_e_nginx_dizem_o_mesmo_no_nucleo_e_no_devops(self):
        for arq in ("agents/devops.md", "nucleo/CLAUDE.md"):
            t = (RAIZ / arq).read_text(encoding="utf-8")
            with self.subTest(arq=arq):
                self.assertIn("`prod`", t)
                self.assertIn("~/dev", t)
                self.assertRegex(t, r"(?is)nginx.{0,40}compartilhado.{0,60}restart.{0,20}pede\s+ok")
                self.assertIn("reload", t)

    def test_frontend_tem_plano_visual_marcas_de_ia_e_captura(self):
        t = SKILL_FRONT.read_text(encoding="utf-8")
        for termo in ("Paleta", "4 a 6 cores", "hexadecimal", "Tipografia", "Layout", "elemento marcante", "cara de IA",
                      "terracota", "verde-ácido", "CAIXA ALTA", "ponto médio", "numeração", "Animação de entrada",
                      "390", "1280", "kit.py shot", "rolagem horizontal", "44", "primeira", "coluna fixa",
                      "frontend-design", "web-design-guidelines", "se estiver instalada", "texto-interface"):
            with self.subTest(termo=termo):
                self.assertIn(termo.lower(), t.lower())

    def test_frontend_nao_copia_os_plugins(self):
        self.assertLess(len(SKILL_FRONT.read_text(encoding="utf-8")), 7000)

    def test_frontend_manda_ler_o_guia_comum_e_o_guia_tem_as_secoes(self):
        """Identidade única (5.0.0): se a skill deixar de apontar o guia, ou o guia perder botão, menu ou tokens,
        cada sistema volta a ter a sua cara."""
        self.assertIn("~/.claude/skills/frontend/guia-design.md", SKILL_FRONT.read_text(encoding="utf-8"))
        guia = ler("skills/frontend/guia-design.md")
        for secao in ("Tokens", "Botão", "Menu"):
            self.assertRegex(guia, rf"(?m)^## \d+\. {secao}")


class TestAgentes(unittest.TestCase):
    def test_dev_le_as_duas_skills_e_entrega_plano_e_lista(self):
        t = ler("agents/dev.md")
        for termo in ("skills/frontend/SKILL.md", "skills/texto-interface/SKILL.md", "plano visual", "docs/textos-ui.md", "kit.py shot"):
            with self.subTest(termo=termo):
                self.assertIn(termo, t)

    def test_qa_tem_item_obrigatorio_tela_e_texto_que_reprova(self):
        t = ler("agents/qa.md")
        for termo in ("tela e texto", "390", "1280", "kit.py shot", "proibidos.txt", "REPROVADO", "rolagem",
                      "termo exato", "texto inventado"):
            with self.subTest(termo=termo):
                self.assertIn(termo.lower(), t.lower())

    def test_analista_valida_a_lista_de_textos_antes_do_staging(self):
        t = ler("agents/analista.md")
        for termo in ("docs/textos-ui.md", "staging", "texto-interface"):
            with self.subTest(termo=termo):
                self.assertIn(termo, t)

    def test_devops_so_aceita_a_linha_do_ok_e_staging_livre(self):
        # achado de segurança A4: para um subagente, "o dono confirmando a você" é o gerente repassando
        self.assertNotRegex(ler("agents/devops.md") + ler("nucleo/CLAUDE.md"), r"(?i)(dono|ele) confirmando a (você|ele)")
        t = ler("agents/devops.md")
        for termo in ("docs/aprovacoes.md", "sem a linha, pare", "staging", "backup", "changelog"):
            with self.subTest(termo=termo):
                self.assertIn(termo.lower(), t.lower())
        self.assertRegex(t, r"(?i)staging.{0,80}(sem|não pede|livre)")


class TestNucleoESettings(unittest.TestCase):
    def test_nucleo_tem_a_regra_do_ok_duravel_e_continua_pequeno(self):
        t = ler("nucleo/CLAUDE.md")
        self.assertIn("docs/aprovacoes.md", t)
        self.assertIn("texto-interface", t)
        self.assertIn('"ok <dono>"', t)
        self.assertLess(len(t.encode("utf-8")), 6000)

    def test_settings_md_documenta_a_lista_de_leitura_segura(self):
        t = ler("settings.md")
        for termo in ("git status", "git log", "git diff", "ls", "grep", "curl", "localhost", "systemctl status",
                      "crontab -l", "php artisan route:list", "--version", "Bash("):
            with self.subTest(termo=termo):
                self.assertIn(termo, t)

    def test_comandos_documenta_o_kit_shot(self):
        t = ler("kit/COMANDOS.md")
        self.assertIn("kit shot", t)
        self.assertIn("chromium", t.lower())
        self.assertIn("390", t)


class TestVersao(unittest.TestCase):
    def test_versao_atual_no_changelog_e_no_arquivo_de_versao(self):
        self.assertEqual(ler("VERSAO").strip(), "5.0.0")
        self.assertIn("## 5.0.0\n", ler("CHANGELOG.md"))
        self.assertIn("## 4.1\n", ler("CHANGELOG.md"))
        self.assertIn("## 4.0\n", ler("CHANGELOG.md"))
        self.assertIn("## 4.0-beta.10", ler("CHANGELOG.md"))
        self.assertIn("## 4.0-beta.9", ler("CHANGELOG.md"))
        self.assertIn("## 4.0-beta.8", ler("CHANGELOG.md"))

    def test_manifesto_lista_a_skill_nova(self):
        m = ler("MANIFESTO.txt")
        for caminho in ("skills/texto-interface/SKILL.md", "skills/texto-interface/proibidos.txt"):
            self.assertRegex(m, rf"(?m)^{re.escape(caminho)}\b")


if __name__ == "__main__":
    unittest.main()
