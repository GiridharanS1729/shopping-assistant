#!/usr/bin/env python3
import json
import os
import secrets
import shlex
import subprocess
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TOKEN = secrets.token_urlsafe(24)
APPS = {'blinkit', 'zepto', 'bigbasket', 'instamart', 'flipkart minutes', 'amazon now'}
state = {'process': None, 'output': '', 'lock': threading.Lock()}


def command(data):
    mode = data.get('mode')
    venv_python = ROOT / '.venv' / 'bin' / 'python'
    args = [str(venv_python) if venv_python.exists() else sys.executable, '-u', str(ROOT / 'shop.py')]
    if mode == 'grocery':
        apps = data.get('apps', [])
        products = [x.strip() for x in data.get('products', '').splitlines() if x.strip()]
        if not isinstance(apps, list) or not apps or any(a not in APPS for a in apps) or not products:
            raise ValueError('Select at least one app and enter at least one product.')
        args += ['--apps', *apps, '--products', *products]
    elif mode == 'food':
        dish = data.get('food_dish', '').strip()
        if not dish:
            raise ValueError('Enter a food to compare.')
        args += ['--food', '--dish', dish]
    elif mode == 'screen':
        dish = data.get('dish', '').strip()
        if not dish:
            raise ValueError('Enter a food to analyze.')
        args += ['--analyze-food-screen', dish]
    else:
        raise ValueError('Choose a valid mode.')
    return args


def collect(proc):
    while True:
        chunk = os.read(proc.stdout.fileno(), 4096)
        if not chunk:
            break
        with state['lock']:
            state['output'] += chunk.decode('utf-8', 'replace')
    proc.wait()
    with state['lock']:
        state['output'] += f'\nProcess exited with code {proc.returncode}.\n'


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def reply(self, data, status=200):
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == '/':
            content = PAGE.replace('__TOKEN__', TOKEN).encode()
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(content)
        elif self.path == '/status' and self.headers.get('X-Local-Token') == TOKEN:
            with state['lock']:
                proc = state['process']
                self.reply({'output': state['output'], 'running': proc is not None and proc.poll() is None})
        else:
            self.send_error(404)

    def do_POST(self):
        if self.headers.get('X-Local-Token') != TOKEN:
            self.send_error(403)
            return
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if size > 100000:
                raise ValueError('Request too large.')
            data = json.loads(self.rfile.read(size) or b'{}')
            if self.path in ('/command', '/run'):
                args = command(data)
                if self.path == '/command':
                    self.reply({'command': shlex.join(args)})
                    return
                with state['lock']:
                    if state['process'] and state['process'].poll() is None:
                        raise ValueError('A task is already running.')
                    proc = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, bufsize=0)
                    state['process'] = proc
                    state['output'] = ''
                threading.Thread(target=collect, args=(proc,), daemon=True).start()
                self.reply({'command': shlex.join(args)})
            elif self.path == '/input':
                value = data.get('value', '')
                if not isinstance(value, str) or '\n' in value or '\r' in value:
                    raise ValueError('Enter one line at a time.')
                with state['lock']:
                    proc = state['process']
                    if not proc or proc.poll() is not None:
                        raise ValueError('No task is running.')
                    proc.stdin.write((value + '\n').encode())
                    proc.stdin.flush()
                self.reply({'ok': True})
            elif self.path == '/stop':
                with state['lock']:
                    proc = state['process']
                    if proc and proc.poll() is None:
                        proc.terminate()
                self.reply({'ok': True})
            else:
                self.send_error(404)
        except (ValueError, OSError, BrokenPipeError, json.JSONDecodeError) as exc:
            self.reply({'error': str(exc)}, 400)


PAGE = '''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Shopping assistant</title>
</head><body><main><h1>Shopping assistant</h1><p class="note">Connect and unlock your Android device with USB debugging enabled.</p><section><label for="mode">Task</label><select id="mode"><option value="grocery">Grocery price search</option><option value="food">Food comparison — guided</option><option value="screen">Read current food screen with local OCR</option></select><div id="grocery"><p>Choose grocery apps</p><div id="apps"><label><input type="checkbox" value="blinkit"> Blinkit</label><label><input type="checkbox" value="zepto"> Zepto</label><label><input type="checkbox" value="bigbasket"> BigBasket</label><label><input type="checkbox" value="instamart"> Instamart</label><label><input type="checkbox" value="flipkart minutes"> Flipkart Minutes</label><label><input type="checkbox" value="amazon now"> Amazon Now</label></div><p><label for="products">Products and sizes, one per line</label></p><textarea id="products" placeholder="Volini Maxx 25 g&#10;Quaker oats 1 kg"></textarea></div><div id="screen" hidden><p><label for="dish">Food to look for on the current screen</label></p><input type="text" id="dish" placeholder="Biryani"><p class="note">This reads the current screen locally using Tesseract OCR.</p></div><div id="food" hidden><p><label for="food_dish">Food to compare</label></p><input type="text" id="food_dish" placeholder="Biryani"><p>Zomato and Swiggy; restaurant rating must be above 4.0. This mode still requires you to find restaurants, apply coupons and enter verified prices.</p></div><p class="note">Grocery mode matches visible UI text first, then tries local OCR. Ambiguous prices require review. Automatic food selection, coupon application and cart handling are not implemented. No mode places orders.</p><button id="generate">Generate command</button><button id="run">Run</button><button id="stop" class="secondary">Stop</button><p id="error" class="error"></p><pre id="command">Command will appear here.</pre></section><section><h2>Task output</h2><pre id="output">No task running.</pre><label for="answer">Reply to the current prompt</label><input type="text" id="answer" placeholder="Enter a response or leave blank"><button id="send" class="secondary">Send reply</button></section></main><script>
const token='__TOKEN__', byId=x=>document.getElementById(x);const api=async(path,data)=>{const r=await fetch(path,{method:data?'POST':'GET',headers:{'X-Local-Token':token,...(data?{'Content-Type':'application/json'}:{})},body:data?JSON.stringify(data):undefined});const j=await r.json();if(!r.ok)throw Error(j.error||'Request failed');return j};function params(){return {mode:byId('mode').value,apps:[...document.querySelectorAll('#apps input:checked')].map(x=>x.value),products:byId('products').value,dish:byId('dish').value,food_dish:byId('food_dish').value}}function change(){for(const x of ['grocery','food','screen'])byId(x).hidden=byId('mode').value!==x}byId('mode').onchange=change;async function act(path){try{byId('error').textContent='';let r=await api(path,params());byId('command').textContent=r.command}catch(e){byId('error').textContent=e.message}}byId('generate').onclick=()=>act('/command');byId('run').onclick=()=>act('/run');byId('stop').onclick=()=>api('/stop',{}).catch(e=>byId('error').textContent=e.message);byId('send').onclick=async()=>{try{await api('/input',{value:byId('answer').value});byId('answer').value=''}catch(e){byId('error').textContent=e.message}};byId('answer').onkeydown=e=>{if(e.key==='Enter')byId('send').click()};setInterval(async()=>{try{let r=await api('/status');byId('output').textContent=r.output||'No task output yet.'}catch(e){}},1200);
</script></body></html>'''


if __name__ == '__main__':
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    url = f'http://127.0.0.1:{server.server_port}/'
    print('Shopping assistant:', url, flush=True)
    webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.server_close()
