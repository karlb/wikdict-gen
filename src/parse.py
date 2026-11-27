import re

from html.parser import HTMLParser
from html.entities import name2codepoint

superscript = {
    "1": "\u00b9",
    "2": "\u00b2",
    "3": "\u00b3",
    "4": "\u2074",
    "5": "\u2075",
    "6": "\u2076",
    "7": "\u2077",
    "8": "\u2078",
    "9": "\u2079",
}

subscript = {
    "1": "\u2081",
    "2": "\u2082",
    "3": "\u2083",
    "4": "\u2084",
    "5": "\u2085",
    "6": "\u2086",
    "7": "\u2087",
    "8": "\u2088",
    "9": "\u2089",
}

ignore_tag_content = ["ref"]


class MyHTMLParser(HTMLParser):
    def _flush_tag(self):
        self.output += self.tag_data
        self.tag_data = ""

    def handle_starttag(self, tag, attrs):
        self._flush_tag()

    def handle_endtag(self, tag):
        if tag == "sup":
            self.tag_data = superscript.get(self.tag_data, self.tag_data)
        elif tag == "sub":
            self.tag_data = subscript.get(self.tag_data, self.tag_data)
        elif tag in ignore_tag_content:
            self.tag_data = ""

        self._flush_tag()

    def handle_data(self, data):
        self.tag_data += data

    def handle_entityref(self, name):
        try:
            c = chr(name2codepoint[name])
        except KeyError:
            c = name
        self.tag_data += c

    def parse(self, html):
        if html is None:
            return None
        if "<" not in html and "&" not in html:  # performance optimization
            return html
        # This is a reused module-level singleton run as a per-row SQLite UDF.
        # reset() discards any data a previous, malformed value left buffered
        # (e.g. a trailing bare '<'), which would otherwise corrupt this parse.
        self.reset()
        self.output = ""
        self.tag_data = ""

        self.feed(html)
        # Text after a bare '&' ('AT&T') stays buffered until close(). Flush it,
        # but not a leftover incomplete tag ('x<br'): close() would emit that as text.
        if not self.rawdata.startswith("<"):
            self.close()

        self._flush_tag()
        return self.output


html_parser = MyHTMLParser()


bold_and_italics = re.compile(r"'{2,3}")
noise_at_start = re.compile(r"^[:\|] ?")
double_brackets = re.compile(r"\[\[(?:[^\[\]|]*\|)?([^\[\]|]*)\]\]")
braces_nocat = re.compile(r"\|(?:\d+ )?{{.*nocat=1")
# A dbnary workaround (issue #25): strip leftover templates. Consume any trailing
# '}' too, otherwise a closed template like "{{tpl|x}}" leaves a dangling "}}".
braces_notclosed = re.compile(r"{{[^}]*}*")


def repeated_sub(regex, replacement, string):
    """Repeat substituion as often as possible"""
    while True:
        string, n = regex.subn(replacement, string)
        if n == 0:
            return string


def clean_wiki_syntax(x):
    x = noise_at_start.sub("", x)
    x = repeated_sub(double_brackets, r"\1", x)
    x = bold_and_italics.sub("", x)
    x = braces_nocat.sub("", x)
    # remove when https://bitbucket.org/serasset/dbnary/issues/25 is fixed
    x = braces_notclosed.sub("", x)
    return x.strip()


invisible = re.compile("[\u00ad\u200b\u200e\u200f\u2060\ufeff]")  # not ZWNJ/ZWJ (ku)
usage_label = re.compile(r"^\([^)]*\)\s+[-–—]\s+")  # "(батерия) - charge"
ru_grammar = re.compile(r"\s{2,}(?:-\s*\w{0,4}|=|\))\s*$")  # "Alkohol  -s"
de_article = re.compile(r"^(?:der|die|das)\s+(?=[A-ZÄÖÜ]\S*$)")


def clean_translation(x, from_lang, to_lang):
    x = clean_wiki_syntax(html_parser.parse(x))
    if from_lang == "ru":
        x = ru_grammar.sub("", x)
    x = usage_label.sub("", " ".join(invisible.sub("", x).split()))
    if from_lang == "bg" and to_lang == "de":  # "der Hund"
        x = de_article.sub("", x)
    return x


fr_dummy_sense = re.compile(
    r"^(?:(?:traductions|sens)?.* )?[àa] (?:trier|classer)", re.IGNORECASE
)
fr_sense_ref = re.compile(r"^(.*?)[.]?\s*(?:\(\d+\)|\|\d+)?:?$", re.DOTALL)


def is_dummy_sense(sense, lang):
    # Placeholder definitions like "..." (common in et)
    if not sense.strip(".… "):
        return True
    if lang == "fr":
        return bool(fr_dummy_sense.search(sense))
    return False


def remove_sense_refs(sense, lang):
    """Remove trailing sense-number references from french glosses."""
    if lang == "fr":
        return fr_sense_ref.match(sense).group(1)
    return sense


def make_inflection_cleaner(lang):
    if lang == "de":
        pronouns = re.compile(r"^(er/sie/es|ich|du|er|sie|es|wir|ihr|sie)\s+(ist\s+)?")
        imperative_exclamation_mark = re.compile("!$")
        remove_articles = re.compile(r"^(der|die|das)\s+")
        return lambda x: remove_articles.sub(
            "", imperative_exclamation_mark.sub("", pronouns.sub("", x))
        )
    return lambda x: x
