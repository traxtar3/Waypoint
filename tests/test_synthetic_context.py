import io
import json
import unittest
from unittest.mock import Mock, patch
import synthetic_context


class SyntheticContextTest(unittest.TestCase):
    def test_unrequested_status_proposal_is_rejected(self):
        tag = "Cedar-1234"
        bio = f"This is a completely fictional civilian workshop biography. Sample speaker Riley earned a degree in arts education from Fictional {tag} College. Preparation: read the sample color theory handout."
        ask = synthetic_context.candidate(tag, "09:15", 1, 2, 3, bio)
        prediction = {
            "intent": "propose_confirm",
            "event_id": 1,
            "document_id": None,
            "excerpt_id": None,
        }
        response = json.dumps({"message": {"content": json.dumps(prediction)}}).encode()
        opener = Mock()
        opener.open.return_value = io.BytesIO(response)
        with patch(
            "synthetic_context.urllib.request.build_opener", return_value=opener
        ):
            result = ask(f"What should I read before the {tag} crafts workshop?")
        self.assertNotIn("proposal", result)
        self.assertIn("no explicit change request", result["error"])
