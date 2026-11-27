"""
Unit tests for pure-Python QR code generation and `qwiki-builder decals` CLI.
"""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch

from qwikibuilder.cli import main
from qwikibuilder.qr import encode_qr_matrix, render_decal_sheet_html, render_qr_svg


class TestQrAndDecals(unittest.TestCase):

    def test_encode_qr_matrix_finder_patterns_and_ecls(self):
        url = "https://qwiki.wiki/agrico/?share=649cd1183aea7629"
        for ecl in ("L", "M", "Q", "H"):
            matrix = encode_qr_matrix(url, ecl=ecl)
            n = len(matrix)
            self.assertGreaterEqual(n, 21)
            self.assertEqual(n, len(matrix[0]))
            # Top-left, top-right, bottom-left finder corners must be dark
            self.assertTrue(matrix[0][0])
            self.assertTrue(matrix[3][3])
            self.assertTrue(matrix[0][n - 1])
            self.assertTrue(matrix[3][n - 4])
            self.assertTrue(matrix[n - 1][0])
            self.assertTrue(matrix[n - 4][3])
            # Dark module at (n - 8, 8)
            self.assertTrue(matrix[n - 8][8])

    def test_render_qr_svg_structure(self):
        svg = render_qr_svg("https://qwiki.wiki/demo-rovic/?share=abc123def4567890", size=200, ecl="H")
        self.assertTrue(svg.startswith("<svg "))
        self.assertIn('width="200"', svg)
        self.assertIn('fill="#ffffff"', svg)
        self.assertIn('<path d="M', svg)
        self.assertTrue(svg.endswith("</svg>"))

    def test_render_decal_sheet_html_layouts_and_escaping(self):
        decals = [
            {
                "slug": f"ch-{i}",
                "title": f"G4 Pivot & <Panel> #{i}",
                "category": "Pivots",
                "url": f"https://qwiki.wiki/agrico/?share=key{i:012d}",
            }
            for i in range(9)
        ]
        html_2x4 = render_decal_sheet_html(decals, layout="2x4", site_title="Agrico <Field>")
        self.assertIn("grid-template-columns: repeat(2, 1fr);", html_2x4)
        self.assertIn("Agrico &lt;Field&gt;", html_2x4)
        self.assertIn("G4 Pivot &amp; &lt;Panel&gt; #0", html_2x4)
        self.assertIn('class="decal-card page-break"', html_2x4)

        html_3x5 = render_decal_sheet_html(decals[:3], layout="3x5", site_title="Agrico", logo_src="https://example.com/logo.png")
        self.assertIn("grid-template-columns: repeat(3, 1fr);", html_3x5)
        self.assertIn('class="decal-logo"', html_3x5)

    def test_cli_decals_generates_html_and_svgs(self):
        with TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            out_html = root / "agrico-decals.html"
            svg_dir = root / "svgs"
            logo_file = root / "logo.png"
            logo_file.write_bytes(b"\x89PNG\r\n\x1a\n")

            mock_client = MagicMock()
            mock_client.base_url = "https://qwiki.wiki/agrico"
            mock_client.list_chapters.return_value = [
                {
                    "bookId": "pivots",
                    "bookTitle": "Centre Pivots",
                    "slug": "g4-fault-finding",
                    "title": "G4 Fault Finding",
                    "shareKey": "649cd1183aea7629",
                },
                {
                    "bookId": "pivots",
                    "bookTitle": "Centre Pivots",
                    "slug": "internal-only-draft",
                    "title": "Internal Draft",
                    "shareKey": "",
                },
            ]

            with patch("qwikibuilder.cli._get_client_optional_manifest", return_value=(None, mock_client)):
                code = main(
                    [
                        "decals",
                        "--layout",
                        "2x4",
                        "--output",
                        str(out_html),
                        "--svg-dir",
                        str(svg_dir),
                        "--logo",
                        str(logo_file),
                        "--title",
                        "Agrico Field Portal",
                    ]
                )

            self.assertEqual(code, 0)
            self.assertTrue(out_html.is_file())
            content = out_html.read_text(encoding="utf-8")
            self.assertIn("Agrico Field Portal", content)
            self.assertIn("G4 Fault Finding", content)
            self.assertIn("https://qwiki.wiki/agrico/?share=649cd1183aea7629", content)
            self.assertIn("data:image/png;base64,", content)
            self.assertNotIn("Internal Draft", content)

            svg_file = svg_dir / "g4-fault-finding.svg"
            self.assertTrue(svg_file.is_file())
            self.assertIn("<svg ", svg_file.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
