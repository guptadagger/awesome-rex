import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("catalog", ROOT / "scripts/catalog.py")
catalog = importlib.util.module_from_spec(spec)
spec.loader.exec_module(catalog)


class CatalogTests(unittest.TestCase):
    def test_entries_keep_categories_and_strip_decoration(self):
        text = """# List
## Contents
- [Tools](#tools)
## Tools
- [One](https://github.com/example/one) ![Stars](https://img.shields.io/github/stars/example/one?style=social) - Does one thing. ([demo](https://example.com/demo.gif))
- [Two](https://example.com/two) - Does another thing.
## Official resources
- [Docs](https://example.com/docs) - Documentation.
"""
        result = catalog.parse_catalog(text)
        self.assertEqual(len(result["projects"]), 3)
        self.assertEqual(result["projects"][0], {"name": "One", "url": "https://github.com/example/one", "category": "Tools", "description": "Does one thing."})
        self.assertEqual(result["projects"][2]["category"], "Official resources")

    def test_duplicate_urls_rejected(self):
        with self.assertRaises(ValueError):
            catalog.parse_catalog("## Tools\n- [One](https://example.com/a) - First.\n- [Two](https://EXAMPLE.com/a/) - Second.")

    def test_checked_in_catalog_matches_readme(self):
        expected = catalog.render(catalog.parse_catalog((ROOT / "README.md").read_text()))
        self.assertEqual((ROOT / "catalog.json").read_text(), expected)


if __name__ == "__main__":
    unittest.main()
