"""Extract the public New Coffee glossary's DefinedTerm cards."""
import json
import pathlib
import re
from html.parser import HTMLParser
from blog_index import read, BASE

OUTPUT = pathlib.Path(__file__).resolve().parents[1] / "data" / "terms.json"
URL = BASE + "/pages/kahve-terimleri-sozlugu"

class Terms(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.items = []
        self.term = None
        self.field = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "article" and "nc-gl-term" in attrs.get("class", "").split():
            self.term = {"title": "", "english": "", "definition": "", "keywords": attrs.get("data-search", "")}
        if self.term is not None:
            self.field = {"name":"title", "description":"definition"}.get(attrs.get("itemprop"))
            if "nc-en" in attrs.get("class", "").split():
                self.field = "english"

    def handle_data(self, data):
        if self.term is not None and self.field:
            self.term[self.field] += data

    def handle_endtag(self, tag):
        if tag == "article" and self.term is not None:
            item = {k:" ".join(v.split()) for k,v in self.term.items()}
            if item["title"] and item["definition"]:
                self.items.append(item)
            self.term = None
        self.field = None

def extract(raw):
    match = re.search(r'<script[^>]*id="__NEXT_DATA__"[^>]*>(.*?)</script>', raw, re.S)
    parser = Terms()
    if match:
        props = json.loads(match.group(1))["props"]["pageProps"]
        for component in props.get("propValues", []):
            content = component.get("propValues",{}).get("content")
            if isinstance(content,str) and "nc-gl-term" in content:
                parser.feed(content)
    else:
        parser.feed(raw)
    return list({r["title"]:r for r in parser.items}.values())

if __name__ == "__main__":
    import sys
    raw = pathlib.Path(sys.argv[1]).read_text() if len(sys.argv)>1 else read(URL).decode("utf-8")
    terms = extract(raw)
    previous = json.loads(OUTPUT.read_text())["items"] if OUTPUT.exists() else []
    if not terms or (previous and len(terms) < len(previous)*.8):
        raise ValueError("Unexpected glossary size; previous index preserved")
    OUTPUT.parent.mkdir(exist_ok=True)
    tmp=OUTPUT.with_suffix(".tmp")
    tmp.write_text(json.dumps({"source":URL,"items":terms},ensure_ascii=False,separators=(",",":")),encoding="utf-8")
    tmp.replace(OUTPUT)
    print(len(terms),"terms indexed")
