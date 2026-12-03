"""Regression checks for Windows release routing."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


class PublicReleaseTests(unittest.TestCase):
    def test_workflow_preserves_release_and_toolchains(self):
        workflow = (ROOT / ".github/workflows/release.yml").read_text()
        self.assertIn('CARGO_PROFILE_RELEASE_OPT_LEVEL: "3"', workflow)
        self.assertIn("JUSTRUST_TOOLCHAIN: system", workflow)
        self.assertIn('& justrust @cargoArgs', workflow)
        self.assertIn('if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }', workflow)
        cargo = (ROOT / "Cargo.toml").read_text()
        self.assertIn('[profile.release]\nopt-level = 1', cargo)
        self.assertIn('[profile.selfdev]\ninherits = "release"\nopt-level = 0', cargo)


if __name__ == '__main__':
    unittest.main()
