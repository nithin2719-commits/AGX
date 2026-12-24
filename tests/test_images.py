"""Drawing pictures (images.py) with no network: which engine's picture counts, and what happens to the ones that fail."""
import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

import images
from providers import ProviderError

PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 8 + (64).to_bytes(4, "big") + (48).to_bytes(4, "big") + b"\0" * 40


class Drawing(unittest.TestCase):
    def setUp(self):
        self.rested = {}
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        for p in (mock.patch.object(images, "DIR", d.name), mock.patch.object(images, "ready", lambda e: True),
                  mock.patch.object(images, "resting", lambda e: e in self.rested),
                  mock.patch.object(images.providers, "rest_model", lambda kind, e, secs: self.rested.__setitem__(e, secs))):
            p.start()
            self.addCleanup(p.stop)

    def draw(self, does, engine="quick", patience=(0.1, 3)):
        """generate() with engines that do what `does` says: a picture, an error text, or seconds to hang."""
        asked = []

        def fake(e, *a):
            asked.append(e)
            what = does.get(e, "HTTP 500: broken")
            if isinstance(what, float):
                time.sleep(what)
                return PNG
            if isinstance(what, str):
                raise ProviderError(what)
            return what
        with mock.patch.object(images, "_draw", fake), mock.patch.dict(images.PATIENCE, {"quick": patience, "auto": patience, "named": patience}):
            return images.generate("a fox", engine=engine), asked

    def test_a_failure_goes_on_to_the_next_and_the_quick_ones_come_first(self):
        meta, asked = self.draw({"flux-fast": "refused: CONTENT_FILTERED", "z-image": PNG})
        self.assertEqual((meta["engine"], asked), ("z-image", ["flux-fast", "z-image"]))
        self.assertTrue(os.path.isfile(meta["path"]))
        meta, asked = self.draw({"flux2-dev": PNG}, engine="auto")
        self.assertEqual(asked, ["flux2-dev"])

    def test_a_hanging_engine_does_not_hold_up_the_picture(self):
        t = time.time()
        meta, asked = self.draw({"flux-fast": 2.5, "z-image": 2.5, "hf-flux": PNG})
        self.assertEqual(meta["engine"], "hf-flux")
        self.assertLess(time.time() - t, 1.5)
        self.assertEqual(len(asked), 3)

    def test_never_more_than_three_at_once_and_it_gives_up_in_time(self):
        t = time.time()
        with self.assertRaises(images.ImageError) as e:
            self.draw({k: 5.0 for k in images.ENGINES}, patience=(0.05, 0.6))
        self.assertLess(time.time() - t, 2)
        self.assertIn("no answer", str(e.exception))

    def test_what_was_only_busy_is_asked_once_more(self):
        naps, does = [], {"pollinations": ["HTTP 503: SERVICE_UNAVAILABLE at its limit", "HTTP 402: 1 image every 45 sec", PNG]}

        def fake(e, *a):
            what = does.get(e, "HTTP 500: broken")
            what = what.pop(0) if isinstance(what, list) else what
            if isinstance(what, str):
                raise ProviderError(what)
            return what
        with mock.patch.object(images, "_draw", fake), mock.patch.object(images.time, "sleep", lambda s: naps.append(round(s))):
            self.assertEqual(images.generate("a fox", engine="quick")["engine"], "pollinations")
        self.assertEqual(naps, [6, 45])

    def test_all_failing_says_why(self):
        with self.assertRaises(images.ImageError) as e:
            self.draw({})
        self.assertIn("HTTP 500: broken", str(e.exception))

    def test_an_engine_is_left_alone_for_as_long_as_what_it_said_holds(self):
        for said, secs in (("HTTP 402: Free limit reached: 1 image every 45 sec for anonymous", 45), ("HTTP 402: pay", 3600),
                           ("HTTP 410: Gone", 86400), ("HTTP 429: the Space refused: null", 300), ("unreachable: timed out", 300),
                           ("HTTP 503: Your space is in error, check its status", 3600), ("refused: CONTENT_FILTERED", 600), ("odd", None)):
            self.rested.clear()
            images._bench("z-image", said)
            self.assertEqual(self.rested.get("z-image"), secs, said)

    def test_a_retired_engine_is_replaced_and_an_unknown_one_named(self):
        self.assertNotIn("flux-dev", images.ENGINES)
        self.assertEqual(self.draw({"flux2-dev": PNG}, engine="flux-dev")[0]["engine"], "flux2-dev")
        with self.assertRaisesRegex(images.ImageError, "unknown engine nope"):
            images.generate("a fox", engine="nope")
        for order in (images.AUTO, images.QUICK):
            self.assertEqual(sorted(order), sorted(images.ENGINES))

    def test_a_field_the_service_no_longer_takes_is_left_out(self):
        sent = []

        def fake(req, timeout):
            body = json.loads(req.data)
            sent.append(sorted(body))
            for name in ("seed", "width"):
                if name in body:
                    raise ProviderError('HTTP 422: {"detail":[{"type":"extra_forbidden","loc":["body","%s"],"msg":"Extra inputs are not permitted"}]}' % name)
            return json.dumps({"artifacts": [{"base64": "UE5H", "finishReason": "SUCCESS"}]}).encode(), ""
        with mock.patch.object(images, "_open", fake), mock.patch.object(images.providers, "key_for", return_value="k"):
            self.assertEqual(images._nvidia("m", "a fox", 64, 64, 7), b"PNG")
            self.assertEqual(sent, [["height", "prompt", "seed", "width"], ["height", "prompt", "width"], ["height", "prompt"]])
        with mock.patch.object(images, "_open", side_effect=ProviderError("HTTP 422: something else")), \
                mock.patch.object(images.providers, "key_for", return_value="k"), self.assertRaises(ProviderError):
            images._nvidia("m", "a fox", 64, 64, 7)


if __name__ == "__main__":
    unittest.main()
