import unittest
from unittest.mock import mock_open, patch

from atestservice.config import load_settings
from atestservice.llm.models import get_llm_model_config


class ConfigTests(unittest.TestCase):
    def test_server_and_default_model_share_one_file(self):
        config = """
[server]
host = 0.0.0.0
port = 9191
exploration_debug = true
[auth]
token = test-token
[models]
default = qwen
[qwen]
base_url = https://example.test/v1
model = qwen
supports_vision = true
extra_body = {"chat_template_kwargs": {"enable_thinking": false}}
[company]
base_url = https://example.test/v1
model = company
api_key = KEY
employee_no = 001
api_key_env = OLD_MODEL_KEY
employee_no_env = OLD_EMPLOYEE_NO
"""
        with patch("builtins.open", mock_open(read_data=config)):
            settings = load_settings()
            model = get_llm_model_config()
            with patch.dict("os.environ", {"OLD_MODEL_KEY": "OLD_KEY", "OLD_EMPLOYEE_NO": "999"}):
                company = get_llm_model_config("company")
        self.assertEqual((settings.host, settings.port, settings.auth_token), ("0.0.0.0", 9191, "test-token"))
        self.assertTrue(settings.exploration_debug)
        self.assertEqual(model.model, "qwen")
        self.assertTrue(model.capabilities.supports_vision)
        self.assertEqual(model.extra_body, {"chat_template_kwargs": {"enable_thinking": False}})
        self.assertEqual(company.api_key, "KEY")
        self.assertEqual(company.default_headers, {"x-cm-employee-no": "001"})

    def test_invalid_extra_body_does_not_echo_configuration(self):
        prefix = "[models]\ndefault = qwen\n[qwen]\nbase_url=https://example.test\nmodel=qwen\n"
        for extra in ('[]', '{"secret": "SECRET",}', 'null'):
            config = prefix + "extra_body = " + extra
            with patch("builtins.open", mock_open(read_data=config)), self.assertRaisesRegex(ValueError, "JSON 对象") as raised:
                get_llm_model_config()
            self.assertNotIn("SECRET", str(raised.exception))
