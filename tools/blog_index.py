import argparse
import datetime
import json
import pathlib
import re
import time
import urllib.request
import urllib.error
import urllib.parse
import xml.etree.ElementTree as ET
from html.parser import HTMLParser

BASE = "https://newcoffee.com.tr"
ROOT = pathlib.Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "data/blogs.json"
# Existing editorial pages, reviewed from the archive's page inventory.
EDITORIAL = set("""cekirdek-kahve-mi-ogutulmus-kahve-mi enerjik-sabah-kahve-tarifleri-odaklanma-verimlilik espresso-ogutum-ayari-nasil-yapilir french-press-ile-sert-kahve french-press-vs-v60-karsilastirma kahve-cekirdegi-nasil-saklanir kahve-cekirdegi-nasil-secilir kahve-su-orani-nasil-ayarlanir kahvenin-bayatladigi-nasil-anlasilir kavrum-seviyeleri-ve-etkileri portafiltreli-makinede-espresso-ayari single-origin-kahve-gunluk-icime-uygun-mu tam-otomatik-kahve-makinesi-ayarlar-dengeli-kahve tam-otomatik-kahve-makinesi-dengeli-kahve""".split())

class Content(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.meta = {}
        self.image = ""
        self.skip = 0
        self.title = []
        self.in_title = False
    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("script", "style", "noscript", "nav", "footer", "header"):
            self.skip += 1
        if tag == "title":
            self.in_title = True
        if tag == "meta":
            self.meta[a.get("property", a.get("name", ""))] = a.get("content", "")
        if tag == "img" and not self.image and not self.skip:
            self.image = a.get("src", "")
    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript", "nav", "footer", "header"):
            self.skip = max(0, self.skip - 1)
        if tag == "title":
            self.in_title = False
    def handle_data(self, data):
        if self.in_title:
            self.title.append(data)
        elif not self.skip:
            self.parts.append(data)
    @property
    def text(self):
        return " ".join(" ".join(self.parts).split())

def category(title):
    s = title.lower()
    for label, pattern in [
        ("Tarifler", r"tarifi|tarifleri|latte|mocha|kokteyl"),
        ("Makineler ve ekipman", r"makine|değirmen|ekipman|portafiltre"),
        ("Demleme teknikleri", r"demleme|espresso|öğütüm|french press|v60"),
        ("Çekirdek ve kavurma", r"çekirdek|kavrum|kavurma|arabica|robusta"),
        ("Saklama ve tazelik", r"sakla|tazelik|bayat"),
    ]:
        if re.search(pattern, s):
            return label
    return "Kahve bilgisi"

def record(url, title, description, parsed, date=""):
    title = title.strip()
    image = urllib.parse.urljoin(BASE, parsed.meta.get("og:image") or parsed.image)
    return dict(url=url, title=title, description=description.strip() or parsed.text[:180],
                category=category(title), date=date, image=image if image.startswith("https://") and image != BASE else "",
                text=parsed.text)

def archive(root):
    entries = json.loads((root / "manifest.json").read_text())["entries"]
    groups = {}
    for item in entries:
        groups.setdefault(item["url"], {})[item["file"]] = item["type"]
    rows = []
    for url, files in groups.items():
        blog = [p for p,t in files.items() if t == "blog_content"]
        slug = urllib.parse.urlsplit(url).path.rstrip("/").split("/")[-1]
        if not blog and slug not in EDITORIAL:
            continue
        seo = next((p for p,t in files.items() if t == "seo"), None)
        if not seo:
            continue
        meta = json.loads((root / seo).read_text())
        if meta.get("disableIndex"):
            continue
        parsed = Content()
        for p in blog or [p for p,t in files.items() if t == "theme_html"]:
            parsed.feed((root / p).read_text())
        if parsed.text and meta.get("pageTitle"):
            rows.append(record(url, meta["pageTitle"], meta.get("pageDescription") or "", parsed))
    return rows

def read(url):
    p = urllib.parse.urlsplit(url)
    if p.scheme != "https" or p.netloc != "newcoffee.com.tr":
        raise ValueError("Invalid storefront URL")
    time.sleep(.5)
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent":"NewCoffeeSearchIndex/1.0"}), timeout=30) as response:
        if urllib.parse.urlsplit(response.geturl()).netloc != p.netloc:
            raise ValueError("Unexpected redirect")
        data = response.read(20_000_001)
        if len(data) > 20_000_000:
            raise ValueError("Response too large")
        return data

def live():
    rows = []
    for sitemap in ("blogs.xml", "pages.xml"):
        xml = ET.fromstring(read(BASE + "/" + sitemap))
        if xml.tag.rsplit("}",1)[-1] != "urlset":
            raise ValueError("Expected urlset")
        items = xml.findall("{*}url")
        if not items:
            raise ValueError("Empty sitemap")
        for item in items:
            url = item.findtext("{*}loc", "").strip()
            path = urllib.parse.urlsplit(url).path
            if not path.startswith(("/blog/", "/blogs/", "/pages/")):
                continue
            try:
                raw = read(url).decode("utf-8", errors="replace")
            except urllib.error.HTTPError as error:
                if error.code == 404:
                    continue
                raise
            parsed = Content()
            parsed.feed(raw)
            slug = path.rstrip("/").split("/")[-1]
            if sitemap == "pages.xml" and slug not in EDITORIAL and parsed.meta.get("og:type") != "article" and not re.search(r'"@type"\s*:\s*"(?:BlogPosting|Article)"', raw):
                continue
            if sitemap == "blogs.xml" and len(parsed.text) < 200:
                continue
            if "noindex" in parsed.meta.get("robots", "").lower():
                continue
            title = parsed.meta.get("og:title") or "".join(parsed.title)
            if title.strip():
                rows.append(record(url, title, parsed.meta.get("description", ""), parsed, item.findtext("{*}lastmod", "")))
    return rows

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--archive", type=pathlib.Path)
    args = parser.parse_args()
    rows = archive(args.archive) if args.archive else live()
    unique = {r["url"]:r for r in rows}
    if not unique:
        raise ValueError("Empty index")
    if not args.archive and OUTPUT.exists():
        old = json.loads(OUTPUT.read_text())["items"]
        if len(unique) < len(old) * .8:
            raise ValueError("Unexpected loss of indexed articles")
    payload = {"updated":datetime.datetime.now(datetime.timezone.utc).isoformat(), "items":sorted(unique.values(), key=lambda r:r["url"])}
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    temp = OUTPUT.with_suffix(".tmp")
    temp.write_text(json.dumps(payload, ensure_ascii=False, separators=(",",":")), encoding="utf-8")
    temp.replace(OUTPUT)
    print(f"{len(unique)} articles indexed")

if __name__ == "__main__":
    main()
