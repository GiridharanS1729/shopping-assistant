#!/usr/bin/env python3
import argparse
import json
import os
import datetime
import html
import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

try:
    from dotenv import load_dotenv
except ImportError:
    load_dotenv = None

ROOT = Path(__file__).resolve().parent
APPS = {
    'blinkit': ('com.grofers.customerapp', (300, 395), (300, 205)),
    'zepto': ('com.zeptoconsumerapp', (250, 350), (250, 180)),
    'bigbasket': ('com.bigbasket.mobileapp', (310, 370), (250, 195)),
    'instamart': ('in.swiggy.android', (250, 590), (300, 250)),
    'flipkart minutes': ('com.flipkart.android', (300, 500), (300, 180)),
    'amazon now': ('in.amazon.mShop.android.shopping', (365, 260), (300, 460)),
}


def run(*args, check=True, timeout=30):
    return subprocess.run(args, check=check, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, timeout=timeout).stdout


def adb(*args, check=True, timeout=30):
    return run('adb', *args, check=check, timeout=timeout)


def tap(xy):
    adb('shell', 'input', 'tap', str(xy[0]), str(xy[1]))


def screenshot(path):
    path.write_bytes(adb('exec-out', 'screencap', '-p'))


def search(app, query, path):
    package, first, second = APPS[app]
    # Relaunching resets navigation without changing the cart.
    adb('shell', 'am', 'force-stop', package)
    adb('shell', 'monkey', '-p', package, '1')
    time.sleep(18)
    tap(first)
    time.sleep(5 if app == 'amazon now' else 2)
    tap(second)
    time.sleep(2)
    # Reset any search text. Android input supports ASCII search terms.
    adb('shell', 'input', 'keyevent', 'KEYCODE_MOVE_END')
    adb('shell', 'input', 'keyevent', *(['KEYCODE_DEL'] * 80))
    adb('shell', 'input', 'text', query.replace(' ', '%s'))
    adb('shell', 'input', 'keyevent', 'KEYCODE_ENTER')
    time.sleep(8)
    adb('shell', 'uiautomator', 'dump', '/sdcard/shopping_assistant_window.xml', check=False, timeout=45)
    xml = adb('shell', 'cat', '/sdcard/shopping_assistant_window.xml', check=False)
    lines = []
    cards = []
    try:
        for node in ET.fromstring(xml).iter('node'):
            description = node.get('content-desc', '')
            if description.startswith('View details for '):
                bounds = re.fullmatch(r'\[(\d+),(\d+)\]\[(\d+),(\d+)\]', node.get('bounds', ''))
                if bounds:
                    coords = tuple(map(int, bounds.groups()))
                    if coords[2] > coords[0] and coords[3] > coords[1]:
                        cards.append((description, coords))
            for key in ('content-desc', 'text'):
                value = node.get(key, '').strip()
                if value and value not in lines:
                    lines.append(value)
    except ET.ParseError:
        pass
    return lines, cards


def ask_price(app, product, image_path, lines):
    candidates = [line for line in lines if '₹' in line and len(line) < 350]
    if candidates:
        print('\nDetected screen text:')
        for line in candidates[:15]:
            print('  ', line)
    if not image_path.exists():
        screenshot(image_path)
    print(f'\n{app}: {product}\nScreenshot: {image_path}')
    subprocess.run(['open' if sys.platform == 'darwin' else 'xdg-open', str(image_path)], check=False)
    while True:
        value = input('Enter the matching item price in rupees, or press Enter if unavailable/uncertain: ').strip()
        if not value:
            return None
        try:
            number = float(value.replace('₹', '').replace(',', ''))
            if number >= 0:
                return number
        except ValueError:
            pass
        print('Enter a non-negative number or leave blank.')


def normalize_product(text):
    text = text.lower().replace('₹', ' ')
    text = re.sub(r'(?<=\d)\s*(kg|g|ml|ltr|litre|liter|l)\b', r' \1 ', text)
    return re.findall(r'[a-z]+|\d+(?:\.\d+)?', text)


def match_product(query, description):
    wanted = normalize_product(query)
    available = normalize_product(description)
    if not bool(wanted) or not all(token in available for token in wanted):
        return False
    if 'pack' not in wanted and re.search(r'\b(?:pack of|x|×)\s*[2-9]\b', description.lower()):
        return False
    return True


def read_ui_prices(product, lines):
    matches = []
    for line in lines:
        if not match_product(product, line):
            continue
        prices = re.findall(r'₹\s*[\u200a\u2009\s]*([\d,]+(?:\.\d{1,2})?)', line)
        if not prices:
            continue
        if ' is available for ' in line.lower():
            price = prices[0]
        elif 'off' in line.lower() and len(prices) >= 2:
            price = prices[-1]
        else:
            continue
        matches.append((line, float(price.replace(',', ''))))
    return matches


def read_ocr_prices(product, image_path, cards):
    try:
        import pytesseract
        from PIL import Image
    except ImportError:
        print('OCR is unavailable. Install the dependencies listed in README.md.')
        return []
    try:
        with Image.open(image_path) as image:
            matches = []
            for label, bounds in cards:
                if not match_product(' '.join(t for t in normalize_product(product) if not t.isdigit() and t not in ('g', 'kg', 'ml', 'l', 'ltr')), label):
                    continue
                text = pytesseract.image_to_string(image.crop(bounds), config='--psm 6')
                if not match_product(product, label + ' ' + text):
                    continue
                prices = re.findall(r'(?:₹|Rs\.?|INR)\s*([\d,]+(?:\.\d{1,2})?)', text, re.I)
                if len(prices) == 1:
                    matches.append((label + ' | ' + ' '.join(text.split()), float(prices[0].replace(',', ''))))
            if not cards:
                text = pytesseract.image_to_string(image, config='--psm 6')
                for line in text.splitlines():
                    if match_product(product, line):
                        prices = re.findall(r'(?:₹|Rs\.?|INR)\s*([\d,]+(?:\.\d{1,2})?)', line, re.I)
                        if len(prices) == 1:
                            matches.append((line, float(prices[0].replace(',', ''))))
            return matches
    except (OSError, pytesseract.TesseractNotFoundError) as exc:
        print(f'OCR failed: {exc}')
        return []


def automatic_price(product, lines, image_path, cards):
    matches = read_ui_prices(product, lines)
    source = 'UI text'
    if not matches:
        print('No unambiguous price in UI text; trying local OCR.')
        screenshot(image_path)
        matches = read_ocr_prices(product, image_path, cards)
        source = 'local OCR'
    if len(matches) == 1:
        label, price = matches[0]
        print(f'Found via {source}: {label} → ₹{price:g}')
        return price
    if matches:
        print('Multiple matching products found; choose a price after checking the screenshot.')
        if not image_path.exists():
            screenshot(image_path)
    return None


def analyze_food_screen(dish):
    try:
        import io
        import pytesseract
        from PIL import Image
        image = Image.open(io.BytesIO(adb('exec-out', 'screencap', '-p')))
        print(pytesseract.image_to_string(image))
        print('Local OCR output is unverified. Food search:', dish)
    except ImportError:
        sys.exit('Install the OCR dependencies listed in README.md.')
    except (OSError, pytesseract.TesseractNotFoundError) as exc:
        sys.exit(f'OCR failed: {exc}')


def food_comparison(dish=None):
    dish = (dish or input('Food to compare: ')).strip()
    if not dish:
        sys.exit('Enter a food item.')
    reference = input('Your selected option’s payable price after coupons (₹), or Enter to compare all: ').strip()
    try:
        reference = float(reference.replace(',', '').replace('₹', '')) if reference else None
        if reference is not None and (not 0 <= reference < float('inf')):
            raise ValueError
    except ValueError:
        sys.exit('Enter a valid, non-negative price.')
    print('Keep existing cart items. Do not replace another restaurant’s cart.')
    print('Enter only prices verified after an eligible coupon and all checkout fees.')
    results = []
    for app, package in [('Zomato', 'com.application.zomato'), ('Swiggy', 'in.swiggy.android')]:
        print(f'\nOpening {app}; search for {dish} and review nearby restaurants.')
        adb('shell', 'monkey', '-p', package, '1')
        while True:
            name = input('Restaurant name (Enter when done with this app): ').strip()
            if not name:
                break
            try:
                rating = float(input('Restaurant rating: ').strip())
                if not 4.0 < rating <= 5.0:
                    print('Skipped: rating must be above 4.0 and at most 5.')
                    continue
                selected_food = input('Food selected at this restaurant: ').strip()
                if not selected_food:
                    print('Skipped: selected food is required.')
                    continue
                coupon = input('Applied coupon code (Enter if none applies): ').strip() or 'none'
                price = float(input('Verified payable amount after coupon and fees (₹): ').replace(',', '').replace('₹', '').strip())
                if not 0 <= price < float('inf'):
                    raise ValueError
            except ValueError:
                print('Skipped: enter a valid rating and non-negative price.')
                continue
            if reference is not None and price >= reference:
                print('Skipped: payable price is not lower than your selected option.')
                continue
            results.append((price, app, name, rating, coupon, selected_food))
    if results:
        for amount, app, name, rating, coupon, selected_food in sorted(results):
            print(f'{app}: {name}, {selected_food}, {rating:.1f}/5, ₹{amount:.2f} payable, coupon: {coupon}')
        winner = min(results)
        print(f'Lowest entered candidate: {winner[1]} — {winner[2]}, {winner[5]}, ₹{winner[0]:.2f}')
    else:
        print('No qualifying candidate was entered.')
    print('Prices must cover the same items and quantities. The tool did not add items or place an order.')


def main():
    parser = argparse.ArgumentParser(description='Compare grocery app search results without modifying carts or placing orders.')
    parser.add_argument('--analyze-food-screen', metavar='DISH', help='Read the current phone screen using local OCR')
    parser.add_argument('--food', action='store_true', help='Guided Zomato and Swiggy food comparison')
    parser.add_argument('--dish', help='Food to compare in guided food mode')
    parser.add_argument('--apps', nargs='+', choices=APPS, help='App names, in quotes when they contain spaces')
    parser.add_argument('--products', nargs='+', help='Search terms, each in quotes')
    args = parser.parse_args()
    if args.analyze_food_screen:
        analyze_food_screen(args.analyze_food_screen)
        return
    if args.food:
        food_comparison(args.dish)
        return
    apps = args.apps or [x.strip().lower() for x in input('Apps (comma separated): ').split(',') if x.strip()]
    unknown = [x for x in apps if x not in APPS]
    if unknown or not apps:
        parser.error('Choose apps from: ' + ', '.join(APPS))
    products = args.products or [x.strip() for x in input('Products with sizes (comma separated): ').split(',') if x.strip()]
    if not products:
        parser.error('Enter at least one product.')
    if any(not re.fullmatch(r'[A-Za-z0-9 .+_-]+', p) for p in products):
        parser.error('Search terms must contain only English letters, numbers, spaces, and . + _ -')
    devices = adb('devices').decode().splitlines()[1:]
    ready = [x for x in devices if x.endswith('\tdevice')]
    if len(ready) != 1:
        sys.exit('Connect and authorize exactly one device with USB debugging, then try again.')
    out = ROOT / 'results' / datetime.datetime.now().strftime('%Y%m%d-%H%M%S')
    out.mkdir(parents=True, exist_ok=True)
    prices = {}
    for app in apps:
        prices[app] = []
        for idx, product in enumerate(products, 1):
            print(f'\nSearching {app}: {product}...', flush=True)
            path = out / f'{app.replace(" ", "_")}_{idx}.png'
            try:
                lines, cards = search(app, product, path)
                (path.with_suffix('.txt')).write_text('\n'.join(lines), encoding='utf-8')
                price = automatic_price(product, lines, path, cards)
                prices[app].append(price if price is not None else ask_price(app, product, path, lines))
            except (subprocess.SubprocessError, OSError) as exc:
                print(f'Could not complete search: {exc}')
                prices[app].append(None)
    header = ['App', *products, 'Item total']
    rows = []
    for app, values in prices.items():
        total = sum(values) if all(v is not None for v in values) else None
        rows.append([app, *['—' if v is None else f'₹{v:.2f}' for v in values], '—' if total is None else f'₹{total:.2f}'])
    widths = [max(len(str(row[i])) for row in [header, *rows]) for i in range(len(header))]
    print('\n' + ' | '.join(v.ljust(widths[i]) for i, v in enumerate(header)))
    for row in rows:
        print(' | '.join(v.ljust(widths[i]) for i, v in enumerate(row)))
    complete = [(sum(v), a) for a, v in prices.items() if all(x is not None for x in v)]
    if complete:
        lowest = min(x[0] for x in complete)
        print('\nLowest verified item total:', ', '.join(a for total, a in complete if total == lowest), f'₹{lowest:.2f}')
    print('Totals exclude delivery fees, other charges, and checkout discounts. Incomplete apps are not ranked.')
    print('Extracted text and any OCR screenshots:', out)
    table = '<table border="1" cellpadding="8"><tr>' + ''.join('<th>' + html.escape(x) + '</th>' for x in header) + '</tr>'
    table += ''.join('<tr>' + ''.join('<td>' + html.escape(str(x)) + '</td>' for x in row) + '</tr>' for row in rows) + '</table>'
    (out / 'comparison.html').write_text('<meta charset="utf-8"><title>Shopping comparison</title><h1>Shopping comparison</h1>' + table + '<p>Item totals exclude fees and checkout discounts. Blank prices were not verified.</p>', encoding='utf-8')


if __name__ == '__main__':
    if load_dotenv:
        load_dotenv(ROOT / '.env')
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        print('\nStopped. Carts were not changed.')
