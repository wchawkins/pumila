import tempfile
import unittest
from pathlib import Path

from pagekit.errors import TemplateError
from pagekit.templates import Environment


class Page:
    title = "Fish & chips"
    tags = ["a", "b"]


class Templates(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = Environment(Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def render(self, source, **ctx):
        return self.env.from_string(source).render(ctx)

    def test_values_are_escaped(self):
        self.assertEqual(self.render("<h1>{{ page.title }}</h1>", page=Page()), "<h1>Fish &amp; chips</h1>")
        self.assertEqual(self.render("{{ html | safe }}", html="<b>x</b>"), "<b>x</b>")

    def test_dict_and_attribute_lookup(self):
        self.assertEqual(self.render("{{ a.b.c }}", a={"b": {"c": 3}}), "3")

    def test_missing_names_are_errors(self):
        with self.assertRaisesRegex(TemplateError, r"<string>, line 2: 'nope' is undefined"):
            self.render("ok\n{{ nope }}")
        with self.assertRaisesRegex(TemplateError, "'titel' is missing"):
            self.render("{{ page.titel.title }}", page=Page())

    def test_default_and_if_tolerate_missing_names(self):
        self.assertEqual(self.render('{{ nope | default("none") }}'), "none")
        self.assertEqual(self.render("{% if nope %}yes{% else %}no{% endif %}"), "no")

    def test_if_elif_else(self):
        source = "{% if n == 1 %}one{% elif n == 2 %}two{% else %}many{% endif %}"
        self.assertEqual([self.render(source, n=n) for n in (1, 2, 3)], ["one", "two", "many"])

    def test_for_and_loop(self):
        source = "{% for t in page.tags %}{{ loop.index }}:{{ t }}{% if not loop.last %}, {% endif %}{% endfor %}"
        self.assertEqual(self.render(source, page=Page()), "1:a, 2:b")

    def test_filters(self):
        self.assertEqual(self.render('{{ xs | join(" / ") | upper }}', xs=["a", "b"]), "A / B")
        with self.assertRaisesRegex(TemplateError, "unknown filter 'shout'"):
            self.render("{{ x | shout }}", x=1)

    def test_include(self):
        (Path(self.tmp.name) / "part.html").write_text("[{{ x }}]")
        self.assertEqual(self.render('a{% include "part.html" %}b', x=1), "a[1]b")

    def test_unclosed_blocks(self):
        with self.assertRaisesRegex(TemplateError, "never closed"):
            self.render("{% for x in xs %}")
        with self.assertRaisesRegex(TemplateError, "unexpected"):
            self.render("{% endif %}")
