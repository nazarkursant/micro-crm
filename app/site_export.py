"""Build one product with the website exporter and prepare its link handoff."""

import json
import subprocess
import sys

from .catalog import CatalogError


def build_site_listing(library, site, exporter, listing_id):
    if site is None:
        raise CatalogError("Choose the website source folder in Site preview settings first.")
    site = site.resolve()
    required = ("scripts/catalog.json", "scripts/shop-page.html", "scripts/build.mjs")
    if not all((site / file).is_file() for file in required):
        raise CatalogError("Choose the Propagenza source folder containing the scripts folder in Site preview settings.")
    if not exporter.is_file():
        raise CatalogError("The Propagenza catalog exporter is missing from the website checkout next to local-crm.", 404)

    try:
        process = subprocess.run(
            [sys.executable, str(exporter), "--library", str(library), "--site", str(site), "--listing", listing_id],
            check=True, text=True, capture_output=True, timeout=60,
        )
    except subprocess.CalledProcessError as error:
        raise CatalogError(error.stderr.strip() or "Could not build the website page.", 502) from error
    except (OSError, subprocess.TimeoutExpired) as error:
        raise CatalogError("Could not finish the website page build. Try again.", 502) from error
    try:
        page = json.loads(process.stdout)
        return {"text": link_prompt(site, page), "file": page["file"], "preview_url": "/site-preview" + page["url"]}
    except (ValueError, KeyError, TypeError, IndexError) as error:
        raise CatalogError("The website exporter did not return the page and its collection paths.", 502) from error


def link_prompt(site, page):
    sections = page["sections"]
    lines = [
        "Connect this already generated Propagenza product page to the local storefront.",
        f"Website checkout: {site}",
        f"Product file: {page['file']}",
        f"Product URL: {page['url']}",
        f"Canonical URL: {page['canonical']}",
        f"Listing: {page['title']} ({page['sku']})",
        "",
        "Shop path, from format to destination:",
        *[f"- {section['name']}: {section['url']} → {section['file']}" for section in sections],
        "",
        f"1. Add or update the product card in {sections[-1]['file']}. Use the prepared card below. "
        "Keep one card for this product in its current location. Move an old card only if it is clearly for this same listing.",
        "2. Follow that path from shop/index.html. Add any missing parent-to-child links. "
        "If a collection page is missing, create its navigation using a sibling collection page as a template and link it from its parent.",
        f"3. Add {page['canonical']} once to {site / 'shop' / 'sitemap.xml'} and include any new collection URLs.",
    ]
    if peer := page["counterpart"]:
        lines.append(f"4. Add or update the matching counterpart link in {peer['file']} ({peer['url']}).")
    lines += [
        "",
        "Use the generated product content as-is. Limit changes to the links, storefront cards, and sitemap entries needed for this listing. "
        "Run node scripts/build.mjs from the website checkout and verify the route from the shop to the product. "
        "Keep the changes local. Report the files changed and the collection path you verified.",
        "",
        "Prepared product card:",
        page["card"],
    ]
    return "\n".join(lines)
