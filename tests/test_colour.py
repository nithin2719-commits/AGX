"""/colour: the terminal's one accent, by name, by #hex or from the wallpaper."""
import io
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
import agx  # noqa: E402
import agxtui  # noqa: E402
import agxui  # noqa: E402
from rich.console import Console  # noqa: E402
from rich.theme import Theme  # noqa: E402


class Colour(unittest.TestCase):
    def setUp(self):
        self.out = io.StringIO()
        con = Console(file=self.out, theme=Theme(agx.THEME), width=120)
        for p in (mock.patch.object(agx, "con", con), mock.patch("agx_env.core.config.set_config_env_value"),
                  mock.patch("agx_env.core.config.read_config_env", return_value={})):
            self.kept = p.start() if "set_config" in str(getattr(p, "attribute", "")) else (p.start(), getattr(self, "kept", None))[1]
            self.addCleanup(p.stop)
        self.addCleanup(agx.recolour, "blue")

    def test_every_blue_thing_changes(self):
        agx.cmd_colour("green")
        self.assertEqual({agxui.BLUE, agxtui.BLUE, agx.THEME["accent"]}, {"#4ade80"})
        self.assertNotIn("#4f8cff", str(agx.THEME) + str(agxui.EDGE) + agxtui.selected())
        self.assertIn("green  is AGX's colour now", self.out.getvalue())
        self.kept.assert_called_once_with("AGX_COLOUR", "green")

    def test_blue_is_exactly_as_it_was(self):
        agx.recolour("pink")
        agx.recolour("blue")
        self.assertEqual((agxui.BLUE, agxui.BLUE_HI, agxui.BLUE_LO, agxui.EDGE), ("#4f8cff", "#8ab6ff", "#3d74e6", ("#8ab6ff", "#3d74e6")))
        self.assertEqual(agx.THEME["markdown.code"], "#9ecbff")

    def test_hex_and_the_wallpaper(self):
        self.assertEqual(agxui.colour_of("#f80"), "#ff8800")
        self.assertEqual(agxui.colour_of("FF8800"), "#ff8800")
        with mock.patch("workspace.wall_state", return_value={"palette": {"accent": "FFCC00"}}):
            self.assertEqual(agxui.colour_of("wall"), "#ffcc00")
        with mock.patch("workspace.wall_state", return_value={"has": False}):
            self.assertIsNone(agxui.colour_of("wall"))

    def test_a_colour_too_dark_to_read_is_made_lighter(self):
        r, g, b = agxui._hex(agxui.colour_of("#000040"))
        self.assertGreaterEqual(.3 * r + .59 * g + .11 * b, 105)

    def test_an_unknown_one_changes_nothing(self):
        agx.cmd_colour("banana")
        self.assertIn("no colour called banana", self.out.getvalue())
        self.assertEqual(agxui.BLUE, "#4f8cff")
        self.kept.assert_not_called()


class Mark(unittest.TestCase):
    def test_the_mark_is_an_a_and_no_x(self):
        self.assertEqual(agxui.MARK, "Λ")
        self.assertFalse(set("×✕✖") & set("".join(agxui.GLYPHS)))


if __name__ == "__main__":
    unittest.main()
