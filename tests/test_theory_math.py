"""Preserve TeX source through Markdown and HTML editing."""
from html import unescape
from pathlib import Path
import tempfile
import unittest

from services.theory_format import clean_html, from_markdown


class TheoryMathTests(unittest.TestCase):
    def test_markdown_preserves_tex_and_currency(self):
        source = (r'Inline $x_1, x_2, x_3$ and $w_i^2$ and $\frac{a+b}{c}$. '
                  r'Price $20 and $30. Escaped \$40. Code `$x_1$`.' + '\n\n'
                  + r'\(a+b\) and \[a+b\].' + '\n\n'
                  + '$$\ny = \\sum_{i=1}^{n} w_i x_i\n$$\n\n'
                  + '| A | B |\n|---|---|\n' + r'| item | $\frac{a+b}{c}$ |')
        with tempfile.TemporaryDirectory() as temp:
            result = from_markdown(source, '1_1', Path(temp))
            for value in (r'$x_1, x_2, x_3$', r'$w_i^2$', r'$\frac{a+b}{c}$',
                          r'\(a+b\)', r'\[a+b\]', r'\$40',
                          '$$\ny = \\sum_{i=1}^{n} w_i x_i\n$$'):
                self.assertIn(value, unescape(result))
            self.assertIn('<code>$x_1$</code>', result)
            self.assertIn('$20 and $30', result)
            self.assertIn('<td>$\\frac{a+b}{c}$</td>', result)

    def test_manual_html_save_keeps_delimiters_and_backslashes(self):
        html = (r'<p>$\frac{a+b}{c}$ and \(x_1\), price $20, literal \$30</p>'
                r'<ul><li>$$y = \sum_{i=1}^{n} w_i x_i$$</li></ul>'
                r'<pre><code>$x_1$ \[a\]</code></pre>')
        with tempfile.TemporaryDirectory() as temp:
            saved = clean_html(html, '1_1', Path(temp))
        for value in (r'$\frac{a+b}{c}$', r'\(x_1\)', r'\$30',
                      r'$$y = \sum_{i=1}^{n} w_i x_i$$', r'<code>$x_1$ \[a\]</code>'):
            self.assertIn(value, saved)


if __name__ == '__main__':
    unittest.main()
