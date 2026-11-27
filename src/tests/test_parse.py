#!/usr/bin/env python3
# vim: set fileencoding=utf-8 :
# pylint: disable=line-too-long
import unittest

from parse import (
    html_parser,
    clean_wiki_syntax,
    clean_translation,
    is_dummy_sense,
    make_inflection_cleaner,
)


class TestParseHTML(unittest.TestCase):
    def test_entity(self):
        self.assertEqual(
            html_parser.parse(
                "die Art und Weise des Herabhängens von Stoffen o.&nbsp;Ä."
            ),
            "die Art und Weise des Herabhängens von Stoffen o.\xa0Ä.",
        )

    def test_subscript(self):
        self.assertEqual(
            html_parser.parse(
                "Gruppenformel CH<sub>3</sub>–(CH<sub>2</sub>)<sub>8</sub>–</small/>COOH"
            ),
            "Gruppenformel CH₃–(CH₂)₈–COOH",
        )

    def test_trailing_ampersand(self):
        self.assertEqual(html_parser.parse("AT&T"), "AT&T")
        self.assertEqual(html_parser.parse("x<br"), "x")

    def test_no_leak_between_calls(self):
        # The parser is a reused singleton; a value with unterminated markup
        # must not leave buffered data that corrupts the next value's parse.
        html_parser.parse("ends with a bare <")
        self.assertEqual(html_parser.parse("dog <sup>2</sup>"), "dog ²")

    def test_ref(self):
        self.assertEqual(
            html_parser.parse(
                'Beschlag aus Holz, Knochen oder Metall<ref name="Grabungswörterbuch">Grabungswörterbuch, Stichwort [http://ausgraeberei.de/woerterbuch/index.html?Infodeu/Riemenzunge.htm Riemenzunge]</ref> am (herabhängenden<ref name="TemporaNostra">Tempora Nostra: Mode im Hochmittelalter, Lexikon [http://www.gewandung.de/gewandung/index.php?id=lx_riemenzunge&kontextId=178&kontextNav=1 Riemenzunge]</ref>) Ende eines Gürtels, zur Verstärkung<ref name="Grabungswörterbuch" /> und Beschwerung<ref name="TemporaNostra" />'
            ),
            "Beschlag aus Holz, Knochen oder Metall am (herabhängenden) Ende eines Gürtels, zur Verstärkung und Beschwerung",
        )


class TestParseCleanup(unittest.TestCase):
    def test_bold_and_italics(self):
        # remove double and triple ticks, which represent italics and bold in
        # wiki syntax
        self.assertEqual(
            clean_wiki_syntax("Brunnen mit ''Spring''fontänen"),
            "Brunnen mit Springfontänen",
        )
        self.assertEqual(
            clean_wiki_syntax("'''V'''ereinte '''N'''ationen"), "Vereinte Nationen"
        )
        # keep single ticks
        self.assertEqual(clean_wiki_syntax("Karl's test case"), "Karl's test case")

    def test_noise_at_start(self):
        self.assertEqual(clean_wiki_syntax(": Gesamtheit, alle "), "Gesamtheit, alle")

    def test_double_brackets(self):
        for wiki, out in [
            ("Qui est en [[âge]] de se [[marier]]", "Qui est en âge de se marier"),
            ("Voir [[sauter#fr|sauter]]", "Voir sauter"),
            ("[[bloc de béton]]", "bloc de béton"),
            ("[[ojentaa]] ([[käsi|käte]][[-nsa|nsä]])", "ojentaa (kätensä)"),
            ("[[à tes souhaits!]]", "à tes souhaits!"),
            (
                "ruoskia [[yhdeksänhäntäinen kissa|yhdeksänhäntäisellä kissalla]]",
                "ruoskia yhdeksänhäntäisellä kissalla",
            ),
            ("[[античен|Антична]]", "Антична"),
            ("[[falsch positiv|falsch positives]]", "falsch positives"),
            ("[[[[gå]] av]]", "gå av"),
            ("[[уда́рить]]", "уда́рить"),
            ("[[d'accord]] [[uima-allas]]", "d'accord uima-allas"),
        ]:
            with self.subTest(wiki):
                self.assertEqual(clean_wiki_syntax(wiki), out)

    def test_dummy_sense(self):
        dummies = [
            "Traductions à trier suivant le sens",
            "Traductions à trier suivant le sens.",
            "Traductions à trier",
            "À trier",
            "à trier",
            "Traduction à trier",
            "Traductions à vérifier et à trier",
            "À trier selon le sens",
            "Traductions à classer d’après le sens",
            "traduction à classer",
            "A trier",
            "Autres sens à trier",
        ]
        for d in dummies:
            self.assertEqual(is_dummy_sense(d, "fr"), True, d)
        self.assertEqual(is_dummy_sense("Le sense", "fr"), False)
        self.assertEqual(is_dummy_sense("...", "et"), True)
        # the dummy-sense detector is French-only: the same text is not stripped
        # for other languages.
        self.assertEqual(is_dummy_sense("à trier", "de"), False)

    def test_braces_nocat(self):
        self.assertEqual(
            clean_wiki_syntax("Saillir une femelle (la féconder).|9 {{trans|nocat=1"),
            "Saillir une femelle (la féconder).",
        )

    def test_braces_notclosed(self):
        # dbnary issue #25 workaround: an unclosed {{template is stripped from
        # the {{ to the end of the string.
        self.assertEqual(clean_wiki_syntax("Wasser {{Vorlage ohne Ende"), "Wasser")
        # A closed template must be removed whole -- the closing '}}' used to be
        # left behind as visible garbage.
        self.assertEqual(clean_wiki_syntax("a {{tpl|x}} b"), "a  b")
        self.assertEqual(clean_wiki_syntax("{{tpl}} tail"), "tail")


class TestCleanTranslation(unittest.TestCase):
    def test_clean(self):
        for args, out in [
            (("deposito\u200b  armi", "en", "it"), "deposito armi"),
            (("(батерия) - charge", "bg", "en"), "charge"),
            (("(to) be", "en", "en"), "(to) be"),
            (("(9Z)-octadecenoic acid", "fr", "en"), "(9Z)-octadecenoic acid"),
            (("S<u>ö</u>hne  =", "ru", "de"), "Söhne"),
            (("Alkohol  -s", "ru", "de"), "Alkohol"),
            (("Alkohol  -s", "en", "de"), "Alkohol -s"),
            (("(неприятна) - der  Gestank", "bg", "de"), "Gestank"),
            (("der Alte Fritz", "bg", "de"), "der Alte Fritz"),
            (("das Asthma", "bg", "en"), "das Asthma"),
            (("das Seine", "en", "de"), "das Seine"),
            (("گه\u200cنج", "es", "ku"), "گه\u200cنج"),
            (("Kopf&shy;schmerz", "fi", "de"), "Kopfschmerz"),
        ]:
            with self.subTest(args):
                self.assertEqual(clean_translation(*args), out)


class TestCleanInflection(unittest.TestCase):
    def test_de(self):
        cleaner = make_inflection_cleaner("de")
        self.assertEqual(cleaner("er/sie/es geht"), "geht")
        self.assertEqual(cleaner("es ist schön"), "schön")
        self.assertEqual(cleaner("wirf!"), "wirf")
        self.assertEqual(cleaner("die Bäume"), "Bäume")

    def test_other_lang_is_identity(self):
        # only German has an inflection cleaner; every other language passes
        # the form through untouched.
        self.assertEqual(make_inflection_cleaner("en")("the houses"), "the houses")


if __name__ == "__main__":
    unittest.main()
