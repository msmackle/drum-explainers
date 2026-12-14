import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

from drum_explainers import coach, lesson


class CoachTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.image = Path(tmp.name) / "photo.png"
        Image.new("RGB", (2000, 1200), "gold").save(self.image)
        self.study = dict(kit=lesson.DEFAULT_KIT, title="Private recording",
                          sections=[dict(start=1, target=4, counts={"snare": 14},
                                         pattern="snare rack", title="Test", tip="Practice")])
        self.answer = {"sections": [{"start": 1, "title": "Movement", "tip": "Play softly."}],
                       "layout": {k: {"x": 100-x, "y": y}
                                  for k, (x, y) in lesson.DEFAULT_KIT.items()}}

    @patch.dict(os.environ, {"OPENAI_API_KEY": "placeholder"})
    @patch("drum_explainers.coach.urlopen")
    def test_api_uses_summary_and_resized_image(self, urlopen):
        response = {"output": [{"content": [
            {"type": "output_text", "text": json.dumps(self.answer)}]}]}
        urlopen.return_value = io.BytesIO(json.dumps(response).encode())
        self.assertEqual(coach.provider("auto"), "api")
        coach.coach(self.study, "api", None, self.image)
        req = urlopen.call_args.args[0]
        self.assertEqual(req.get_header("Authorization"), "Bearer placeholder")
        body = json.loads(req.data)
        self.assertFalse(body["store"])
        self.assertTrue(body["text"]["format"]["strict"])
        prompt, image = body["input"][0]["content"]
        self.assertIn("snare rack", prompt["text"])
        self.assertNotIn(self.study["title"], prompt["text"])
        self.assertTrue(image["image_url"].startswith("data:image/jpeg;base64,"))
        self.assertGreater(self.study["kit"]["hat"][0], 50)
        self.assertEqual(self.study["sections"][0]["title"], "Movement")
        lesson.check_kit(self.study["kit"])

    @patch.dict(os.environ, {"OPENAI_API_KEY": "placeholder", "CODEX_API_KEY": "placeholder"})
    @patch("drum_explainers.coach.subprocess.run")
    def test_session_uses_codex_login(self, run):
        def exec_cli(args, cwd, env, **kwargs):
            self.assertEqual(args[:2], ["codex", "exec"])
            self.assertIn("read-only", args)
            self.assertNotIn("OPENAI_API_KEY", env)
            self.assertNotIn("CODEX_API_KEY", env)
            self.assertIn("--image", args)
            with Image.open(cwd / "kit.jpg") as photo:
                self.assertEqual(photo.width, 1536)
            self.assertNotIn(self.study["title"], kwargs["input"])
            self.assertTrue((cwd / "schema.json").is_file())
            (cwd / "plan.json").write_text(json.dumps(self.answer))
            return subprocess.CompletedProcess(args, 0)

        run.side_effect = exec_cli
        coach.coach(self.study, "codex", "test-model", self.image)
        self.assertEqual(self.study["sections"][0]["tip"], "Play softly.")
        self.assertFalse(run.call_args.kwargs["cwd"].exists())

    @patch.dict(os.environ, {}, clear=True)
    @patch("drum_explainers.coach.require")
    def test_no_api_key(self, require):
        self.assertEqual(coach.provider("auto"), "codex")
        require.assert_called_once_with("codex")
        with self.assertRaisesRegex(ValueError, "OPENAI_API_KEY"):
            coach.provider("api")
        with self.assertRaisesRegex(ValueError, "photo"):
            coach.coach(self.study, "off", None, self.image)

    @patch("drum_explainers.coach.api")
    def test_out_of_order_coaching(self, api):
        api.return_value = {"sections": [{"start": 5}]}
        with self.assertRaisesRegex(ValueError, "section order"):
            coach.coach(self.study, "api", None, None)


if __name__ == "__main__":
    unittest.main()
