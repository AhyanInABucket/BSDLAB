from pathlib import Path
import sys
import unittest


ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))

from model_interface import require_model_interface


class LocalClient:
    def installed_models(self, timeout_seconds=15):
        return {}

    def propose(self, model, prompt, schema, timeout_seconds=300):
        return '{}', {}


class ModelInterfaceTests(unittest.TestCase):
    def test_structural_local_model_interface(self):
        client = LocalClient()
        self.assertIs(client, require_model_interface(client))
        with self.assertRaisesRegex(TypeError, 'does not implement'):
            require_model_interface(object())


if __name__ == '__main__':
    unittest.main()
