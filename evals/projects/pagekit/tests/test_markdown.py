import unittest

from pagekit.markdown import inline, render


class Inline(unittest.TestCase):
    def test_emphasis_and_code(self):
        self.assertEqual(inline("**bold** and *it* and _it_"), "<strong>bold</strong> and <em>it</em> and <em>it</em>")
        self.assertEqual(inline("use `a < b` here"), "use <code>a &lt; b</code> here")
        self.assertEqual(inline("`**not bold**`"), "<code>**not bold**</code>")

    def test_links_and_images(self):
        self.assertEqual(inline("[home](/)"), '<a href="/">home</a>')
        self.assertEqual(inline("![a cat](/cat.png)"), '<img src="/cat.png" alt="a cat">')
        self.assertEqual(inline("[x](javascript:alert(1))"), '<a href="#">x</a>)')

    def test_escapes_html(self):
        self.assertEqual(inline("<b>hi</b> & bye"), "&lt;b&gt;hi&lt;/b&gt; &amp; bye")

    def test_snake_case_is_not_italic(self):
        self.assertEqual(inline("snake_case_name"), "snake_case_name")


class Blocks(unittest.TestCase):
    def test_paragraphs_and_headings(self):
        self.assertEqual(render("# Title\n\nOne\nline.\n\nTwo."),
                         '<h1 id="title">Title</h1>\n<p>One line.</p>\n<p>Two.</p>')

    def test_lists(self):
        self.assertEqual(render("- a\n- b\n  continued\n\n1. one\n2. two"),
                         "<ul>\n<li>a</li>\n<li>b continued</li>\n</ul>\n<ol>\n<li>one</li>\n<li>two</li>\n</ol>")

    def test_code_fence(self):
        self.assertEqual(render("```py\nif a < b:\n    pass\n```"),
                         '<pre><code class="language-py">if a &lt; b:\n    pass</code></pre>')

    def test_quote_and_rule(self):
        self.assertEqual(render("> quoted\n> text\n\n---"),
                         "<blockquote>\n<p>quoted text</p>\n</blockquote>\n<hr>")

    def test_paragraph_stops_at_a_list(self):
        self.assertEqual(render("Intro:\n- a"), "<p>Intro:</p>\n<ul>\n<li>a</li>\n</ul>")
