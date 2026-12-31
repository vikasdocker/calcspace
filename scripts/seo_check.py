#!/usr/bin/env python3
"""Live-site technical SEO / crawl-health checks (stdlib only).

Usage: python3 scripts/seo_check.py https://example.com

Fails (exit 1) on critical regressions:
  * sitemap.xml missing, unparsable, empty, or listing non-200 / redirecting URLs
  * duplicate or wrong-host URLs in the sitemap, /api/ URLs in the sitemap
  * sitemap pages missing <title>, meta description, canonical, Open Graph
    title/image (raw HTML), canonical not matching the served URL, or noindex
  * broken internal links (same-host hrefs on sitemap pages returning >=400)
  * Cloudflare email-obfuscation leftovers (/cdn-cgi/l/email-protection)
  * unknown paths not returning a real 404 (soft-404)

Warnings (exit unaffected): www host serving duplicate 200, missing JSON-LD.
"""
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from xml.etree import ElementTree

UA = {"User-Agent": "blueflutex-seo-check/1.0"}
CACHE = {}


def fetch(url):
    if url in CACHE:
        return CACHE[url]
    try:
        req = urllib.request.Request(url, headers=UA)
        with urllib.request.urlopen(req, timeout=20) as r:
            result = (r.status, r.geturl(), r.read().decode("utf-8", "ignore"))
    except urllib.error.HTTPError as e:
        result = (e.code, url, e.read().decode("utf-8", "ignore"))
    except Exception as e:  # DNS, timeout, TLS...
        result = (0, url, str(e))
    CACHE[url] = result
    return result


def meta(body, pat):
    m = re.search(pat, body, re.I | re.S)
    return m.group(1).strip() if m and m.lastindex else None


def norm(url):
    p = urllib.parse.urlparse(url)
    path = p.path.rstrip("/") or "/"
    return urllib.parse.urlunparse((p.scheme, p.netloc, path, "", p.query, ""))


def sitemap_urls(base):
    status, _, body = fetch(base + "/sitemap.xml")
    if status != 200:
        return None, f"sitemap.xml returned HTTP {status}"
    try:
        root = ElementTree.fromstring(body)
    except Exception as e:
        return None, f"sitemap.xml is not valid XML: {e}"
    urls = [(el.text or "").strip() for el in root.iter() if el.tag.endswith("loc")]
    if "<sitemapindex" in body:
        urls = []
        for idx in [(el.text or "").strip() for el in root.iter() if el.tag.endswith("loc")]:
            status, _, sub = fetch(idx)
            if status != 200:
                return None, f"sitemap index {idx} returned HTTP {status}"
            urls += [(el.text or "").strip() for el in ElementTree.fromstring(sub).iter() if el.tag.endswith("loc")]
    return urls, None


def main():
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    base = sys.argv[1].rstrip("/")
    host = urllib.parse.urlparse(base).netloc
    errors, warnings = [], []

    status, _, robots = fetch(base + "/robots.txt")
    if status != 200:
        errors.append(f"robots.txt returned HTTP {status}")
    elif base + "/sitemap.xml" not in robots:
        errors.append("robots.txt does not reference sitemap.xml on this host")

    urls, err = sitemap_urls(base)
    if err:
        errors.append(err)
        urls = []
    if not urls:
        errors.append("sitemap contains no URLs")

    seen = set()
    for url in urls:
        if url in seen:
            errors.append(f"duplicate sitemap URL: {url}")
        seen.add(url)
        if urllib.parse.urlparse(url).netloc != host:
            errors.append(f"sitemap URL off-host: {url}")
        if "/api/" in urllib.parse.urlparse(url).path:
            errors.append(f"API URL listed in sitemap: {url}")

    for url in urls:
        status, final, body = fetch(url)
        if status != 200:
            errors.append(f"sitemap URL {url} returned HTTP {status}")
            continue
        if norm(final) != norm(url):
            errors.append(f"sitemap URL {url} redirects to {final}")
        if "/cdn-cgi/l/email-protection" in body:
            errors.append(f"{url}: page contains /cdn-cgi/l/email-protection (Email Obfuscation rewriting a mailto link)")
        if not meta(body, r"<title>(.*?)</title>"):
            errors.append(f"{url}: missing <title>")
        if not meta(body, r'<meta[^>]+name=["\']description["\'][^>]+content=["\']([^"\']+)'):
            errors.append(f"{url}: missing meta description")
        robots_meta = meta(body, r'<meta[^>]+name=["\']robots["\'][^>]+content=["\']([^"\']+)')
        if robots_meta and "noindex" in robots_meta.lower():
            errors.append(f"{url}: sitemap page is noindex ({robots_meta})")
        canonical = meta(body, r'<link[^>]+rel=["\']canonical["\'][^>]+href=["\']([^"\']+)')
        if not canonical:
            errors.append(f"{url}: missing canonical link")
        elif norm(canonical) != norm(final):
            errors.append(f"{url}: canonical {canonical} does not match served URL {final}")
        if not meta(body, r'property=["\']og:title["\'][^>]*content=["\']([^"\']+)'):
            errors.append(f"{url}: missing og:title in raw HTML")
        if not meta(body, r'property=["\']og:image["\'][^>]*content=["\']([^"\']+)'):
            errors.append(f"{url}: missing og:image in raw HTML")
        if "application/ld+json" not in body:
            warnings.append(f"{url}: no JSON-LD structured data in raw HTML")

        for href in set(re.findall(r'href=["\']([^"\']+)["\']', body)):
            if href.startswith(("mailto:", "tel:", "#", "javascript:", "data:")):
                continue
            link = urllib.parse.urljoin(final, href).split("#")[0]
            if urllib.parse.urlparse(link).netloc != host:
                continue
            if link in seen or CACHE.get(link, (None,))[0] == 200:
                continue
            lstatus, lfinal, _ = fetch(link)
            if lstatus >= 400 or lstatus == 0:
                errors.append(f"{url}: broken internal link {link} -> HTTP {lstatus}")
            elif norm(lfinal) != norm(link):
                errors.append(f"{url}: internal link {link} redirects to {lfinal}")

    probe = base + "/seo-check-probe-path-that-must-not-exist-9f3a"
    status, _, _ = fetch(probe)
    if status != 404:
        errors.append(f"unknown path returns HTTP {status} instead of 404 (soft-404 risk): {probe}")

    www = "https://www." + host
    if urllib.parse.urlparse(base).scheme == "https":
        wstatus, wfinal, _ = fetch(www + "/")
        if wstatus == 200 and norm(wfinal) == norm(www + "/"):
            warnings.append(f"{www} serves a duplicate 200 homepage instead of redirecting to {base}")

    for w in warnings:
        print(f"WARN: {w}")
    for e in errors:
        print(f"ERROR: {e}")
    print(f"\n{base}: {len(urls)} sitemap URLs checked, {len(errors)} errors, {len(warnings)} warnings")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
