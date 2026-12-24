import asyncio
import json
import os
import unittest
from unittest.mock import AsyncMock, patch

from src.ui_observation import coarse_ui_observation
from src import ui_decision, ui_controller


class UIObservationPrivacyTests(unittest.TestCase):
    def test_allowlist_discards_text_images_and_unknown_fields(self):
        self.assertEqual(
            coarse_ui_observation({
                "app": " demo ", "screen": "home", "page": "settings",
                "private_text": "secret", "screenshot": "base64",
                "cookies": "session", "extra": ["untrusted"],
            }),
            {"app": "demo", "screen": "home", "page": "settings"},
        )

    def test_values_are_bounded_and_non_strings_are_dropped(self):
        result = coarse_ui_observation({"dialog": "x" * 500, "mode": 7})
        self.assertEqual(len(result["dialog"]), 160)
        self.assertNotIn("mode", result)

    def test_jev_payload_never_receives_raw_observation(self):
        response = {
            "model": "jev-test",
            "answers": {
                "next_action": {"choice": "open", "confidence": 0.99},
                "needs_deliberation": {"noul": 0.0},
            },
        }
        with patch.dict(os.environ, {"TYPESAFE_API_KEY": "test-key"}):
            with patch("src.ui_decision._request", return_value=response) as request:
                asyncio.run(ui_decision.decide_ui_action(
                    objective="Open settings",
                    observation={"screen": "home", "private_text": "secret", "screenshot": "base64"},
                    candidates=[{"id": "open", "description": "Open settings", "risk": "low"}],
                ))
        state = json.loads(request.call_args.args[0]["state"])
        self.assertEqual(state["ui_observation"], {"screen": "home"})
        self.assertNotIn("secret", request.call_args.args[0]["state"])

    def test_system_two_callback_receives_only_coarse_observation(self):
        async def deliberate(objective, observation, candidates, memory):
            self.assertEqual(observation, {"screen": "home"})
            return {"action_id": None, "rationale": "unclear"}

        with patch.object(ui_controller, "jev_enabled", return_value=False):
            result = asyncio.run(ui_controller.decide(
                objective="Open settings",
                observation={"screen": "home", "private_text": "secret", "screenshot": "base64"},
                candidates=[{"id": "open", "description": "Open settings", "risk": "low"}],
                system2=deliberate,
                db_path=__import__("pathlib").Path(":memory:"),
            ))
        self.assertEqual(result["status"], "abstain")


if __name__ == "__main__":
    unittest.main()
