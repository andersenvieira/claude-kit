"""guarda-docs: protege o settings.json e os hooks instalados em ~/.claude (pedem ok do dono) e mantém as regras de docs/."""
import json
import os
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


if __name__ == "__main__":
    unittest.main()
