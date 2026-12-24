"""Os testes nunca escrevem no registro nem no estado reais do aviso-risco (~/.claude/state)."""
import os
import subprocess
import sys
import unittest
from pathlib import Path

from testes.ajuda import HOOKS, RAIZ

REAL = Path.home() / ".claude" / "state"
CODIGO = ("import importlib.util as u, sys\n"
          "{importar}\n"
          "s = u.spec_from_file_location('h', sys.argv[1]); h = u.module_from_spec(s); s.loader.exec_module(h)\n"
          "h.registrar('motivo', 'rm -rf /')\n"
          "print(h.LOG); print(h.ESTADO)\n")


class TestRegistroIsolado(unittest.TestCase):
    def _caminhos(self, importar, cwd):
        r = subprocess.run([sys.executable, "-c", CODIGO.format(importar=importar), str(HOOKS / "aviso-risco.py")],
                           capture_output=True, text=True, cwd=cwd, timeout=20,
                           env={k: v for k, v in os.environ.items() if not k.startswith("AVISO_RISCO_")})
        self.assertEqual(r.returncode, 0, r.stderr)
        return [Path(p) for p in r.stdout.split()]

    def test_importar_testes_ajuda_desvia_registro_e_estado(self):
        for p in self._caminhos("import testes.ajuda", RAIZ):
            self.assertNotIn(REAL, p.parents, p)

    def test_importar_ajuda_solto_desvia_registro_e_estado(self):
        for p in self._caminhos("import sys; sys.path.insert(0, 'testes'); import ajuda", RAIZ):
            self.assertNotIn(REAL, p.parents, p)


if __name__ == "__main__":
    unittest.main()
