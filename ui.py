#!/usr/bin/env python3
import json
import datetime
import os
import re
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
state = {'process': None, 'output': '', 'collecting': False, 'run': None, 'lock': threading.Lock()}
history_cache = {'stamp': None, 'runs': []}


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


def collect(proc, run):
    while True:
        chunk = os.read(proc.stdout.fileno(), 4096)
        if not chunk:
            break
        with state['lock']:
            state['output'] += chunk.decode('utf-8', 'replace')
    proc.wait()
    with state['lock']:
        state['output'] += f'\nProcess exited with code {proc.returncode}.\n'
        run['output'] = state['output']
    with state['lock']:
        state['collecting'] = False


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
                self.reply({'output': state['output'], 'running': state['collecting'], 'can_save': bool(state['run'] and not state['collecting'] and state['output'])})
        elif self.path == '/history' and self.headers.get('X-Local-Token') == TOKEN:
            history = ROOT / 'results' / 'history'
            stamp = history.stat().st_mtime_ns if history.exists() else None
            with state['lock']:
                if stamp != history_cache['stamp']:
                    runs = []
                    for path in sorted(history.glob('*.json'), reverse=True):
                        try:
                            run = json.loads(path.read_text(encoding='utf-8'))
                            runs.append({key: run[key] for key in ('id', 'time', 'title')})
                        except (OSError, ValueError, KeyError, TypeError):
                            continue
                    history_cache.update(stamp=stamp, runs=runs)
                self.reply({'runs': history_cache['runs']})
        elif self.path.startswith('/history/') and self.headers.get('X-Local-Token') == TOKEN:
            run_id = self.path[len('/history/'):]
            if not re.fullmatch(r'[0-9]{20}[0-9a-f]{8}', run_id):
                self.send_error(404)
                return
            try:
                run = json.loads((ROOT / 'results' / 'history' / (run_id + '.json')).read_text(encoding='utf-8'))
                self.reply(run)
            except (OSError, ValueError):
                self.send_error(404)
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
                    if state['collecting']:
                        raise ValueError('A task is already running.')
                    proc = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, bufsize=0)
                    state['process'] = proc
                    state['output'] = ''
                    state['collecting'] = True
                run = {'id': datetime.datetime.now().strftime('%Y%m%d%H%M%S%f') + secrets.token_hex(4),
                       'time': datetime.datetime.now().isoformat(timespec='seconds'),
                       'title': (data.get('products') or data.get('food_dish') or data.get('dish') or 'Task').splitlines()[0]}
                with state['lock']:
                    state['run'] = run
                threading.Thread(target=collect, args=(proc, run), daemon=True).start()
                self.reply({'command': shlex.join(args)})
            elif self.path == '/save':
                with state['lock']:
                    if state['collecting'] or not state['run'] or not state['output']:
                        raise ValueError('There is no completed run to save.')
                    run = dict(state['run'], output=state['output'])
                    history = ROOT / 'results' / 'history'
                    history.mkdir(parents=True, exist_ok=True)
                    temp = history / (run['id'] + '.tmp')
                    temp.write_text(json.dumps(run, ensure_ascii=False), encoding='utf-8')
                    temp.replace(history / (run['id'] + '.json'))
                    state['run'] = None
                    state['output'] = ''
                    state['process'] = None
                self.reply({'ok': True})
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


PAGE = r'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Shopping assistant</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f4f7f5;color:#172720;font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}main{max-width:900px;margin:48px auto;padding:0 22px 48px}.layout{display:flex;align-items:flex-start;max-width:1250px;margin:auto}aside{width:240px;flex:none;position:sticky;top:24px;margin:48px 0 0 22px;padding:18px;background:#fff;border:1px solid #dce7df;border-radius:16px}#history-list{max-height:65vh;overflow-y:auto}#history-list button{display:block;width:100%;text-align:left;overflow-wrap:anywhere}#history-list small{display:block;font-weight:400}h1{font-size:30px;letter-spacing:-.7px;margin:0 0 4px}h2{font-size:19px;margin:0}p{margin:12px 0}section{background:#fff;border:1px solid #dce7df;border-radius:16px;padding:24px;margin-top:20px;box-shadow:0 6px 24px #1d533308}.note,.help{color:#53675b}.help{font-size:14px;margin-top:5px}label{font-weight:600}select,textarea,input[type=text]{display:block;width:100%;font:inherit;color:inherit;background:#fff;border:1px solid #bdcec2;border-radius:9px;padding:11px 12px;margin-top:7px}textarea{min-height:110px;resize:vertical}select:focus,textarea:focus,input:focus{outline:2px solid #9cd5ae;outline-offset:1px}#apps{display:flex;flex-wrap:wrap;gap:8px}#apps label{display:flex;align-items:center;gap:7px;font-weight:500;padding:8px 12px;border:1px solid #dce7df;border-radius:9px;background:#fafcfb}input[type=checkbox]{accent-color:#287e4b}button{font:inherit;font-weight:600;border:0;border-radius:9px;padding:10px 15px;margin:6px 7px 0 0;cursor:pointer;background:#287e4b;color:white}button:hover{background:#20673c}button.secondary,#generate{background:#eaf2ec;color:#255b38}button.secondary:hover,#generate:hover{background:#dcebe0}pre{white-space:pre-wrap;overflow-wrap:anywhere;border-radius:10px;padding:14px;margin:12px 0;font:13px/1.55 ui-monospace,SFMono-Regular,Menlo,monospace}#command{background:#f1f5f2;color:#34483a}#output{background:#14231b;color:#e2f3e7;min-height:110px;max-height:360px;overflow:auto}#app-output pre{background:#f1f5f2;color:#34483a;max-height:300px;overflow:auto}#final-output{overflow-x:auto}#final-table{border-collapse:collapse;width:100%;margin:12px 0}#final-table th,#final-table td{border:1px solid #dce7df;padding:9px 12px;text-align:left}#final-table th{background:#eaf4ed}.output-heading{display:flex;justify-content:space-between;align-items:center;gap:12px}#status{font-size:12px;font-weight:600;color:#3f7150;background:#eaf4ed;border-radius:20px;padding:4px 10px}.error{color:#b02c2c;min-height:1px}#answer{margin-bottom:4px}@media(max-width:600px){.layout{display:block}aside{position:static;width:auto;margin:14px}main{margin:24px auto;padding:0 14px 30px}section{padding:18px}h1{font-size:25px}button{margin-top:8px}}
</style></head><body><div class="layout"><aside><h2>History</h2><button id="live" class="secondary">Current task</button><div id="history-list"></div></aside><main><h1>Shopping assistant</h1><p class="note">Connect and unlock your Android device with USB debugging enabled.</p><section><label for="mode">Task</label><select id="mode"><option value="grocery">Grocery price search</option><option value="food">Food comparison — guided</option><option value="screen">Read current food screen with local OCR</option></select><div id="grocery"><p>Choose grocery apps</p><div id="apps"><label><input type="checkbox" value="blinkit"> Blinkit</label><label><input type="checkbox" value="zepto"> Zepto</label><label><input type="checkbox" value="bigbasket"> BigBasket</label><label><input type="checkbox" value="instamart"> Instamart</label><label><input type="checkbox" value="flipkart minutes"> Flipkart Minutes</label><label><input type="checkbox" value="amazon now"> Amazon Now</label></div><p><label for="products">Products and sizes, one per line</label></p><textarea id="products" placeholder="Volini Maxx 25 g&#10;Quaker oats 1 kg"></textarea></div><div id="screen" hidden><p><label for="dish">Food to look for on the current screen</label></p><input type="text" id="dish" placeholder="Biryani"><p class="note">This reads the current screen locally using OCR.</p></div><div id="food" hidden><p><label for="food_dish">Food to compare</label></p><input type="text" id="food_dish" placeholder="Biryani"><p>Zomato and Swiggy; restaurant rating must be above 4.0. This mode still requires you to find restaurants, apply coupons and enter verified prices.</p></div><p class="note">Grocery mode reads UI text first, may send product text to your configured AI provider, then tries local OCR. Unverifiable prices are marked unknown. Automatic food selection, coupon application and cart handling are not implemented. No mode places orders.</p><button id="generate">Generate command</button><button id="run">Run</button><button id="stop" class="secondary">Stop</button><p id="error" class="error"></p><pre id="command">Command will appear here.</pre></section><section><div class="output-heading"><h2>Task output</h2><span id="status">Idle</span></div><button id="save-run" class="secondary" disabled>Save run and start new</button><div id="final-output" hidden><h3>Final output</h3><table id="final-table"></table><p id="final-notes"></p><button id="copy-final" class="secondary">Copy as Markdown</button><button id="copy-image" class="secondary">Copy image</button><button id="download-image" class="secondary">Download image</button></div><details><summary>Log</summary><pre id="output">No task running.</pre><button id="copy-all" class="secondary">Copy whole output</button><label for="answer">Reply to the current prompt</label><input type="text" id="answer" placeholder="Enter a response or leave blank"><button id="send" class="secondary">Send reply</button></details></section></main></div><script>
const token='__TOKEN__', byId=x=>document.getElementById(x);const api=async(path,data)=>{const r=await fetch(path,{method:data?'POST':'GET',headers:{'X-Local-Token':token,...(data?{'Content-Type':'application/json'}:{})},body:data?JSON.stringify(data):undefined});const j=await r.json();if(!r.ok)throw Error(j.error||'Request failed');return j};function params(){return {mode:byId('mode').value,apps:[...document.querySelectorAll('#apps input:checked')].map(x=>x.value),products:byId('products').value,dish:byId('dish').value,food_dish:byId('food_dish').value}}function change(){for(const x of ['grocery','food','screen'])byId(x).hidden=byId('mode').value!==x}byId('mode').onchange=change;async function act(path){try{byId('error').textContent='';let r=await api(path,params());byId('command').textContent=r.command;if(path==='/run'){viewingHistory=false;lastOutput=null}}catch(e){byId('error').textContent=e.message}}byId('generate').onclick=()=>act('/command');byId('run').onclick=()=>act('/run');byId('stop').onclick=()=>api('/stop',{}).catch(e=>byId('error').textContent=e.message);byId('send').onclick=async()=>{try{await api('/input',{value:byId('answer').value});byId('answer').value=''}catch(e){byId('error').textContent=e.message}};byId('answer').onkeydown=e=>{if(e.key==='Enter')byId('send').click()};let fullOutput='',finalOutput='',lastOutput=null,finalRows=[],finalNotes=[],viewingHistory=false,historySignature='';async function copyOutput(value){try{if(!value)throw Error('No output to copy yet.');await navigator.clipboard.writeText(value);byId('error').textContent=''}catch(e){byId('error').textContent=e.message||'Could not copy output.'}}byId('copy-final').onclick=()=>copyOutput(finalOutput);byId('copy-all').onclick=()=>copyOutput(fullOutput);function renderOutput(output){fullOutput=output;byId('output').textContent=output||'No task output yet.';const summary=output.match(/^App\s*\|.*Item total.*$/m);const result=summary?output.slice(summary.index).trim():'';const resultLines=result.split('\n');finalRows=[];for(const line of resultLines){if(!line.includes('|'))break;finalRows.push(line.split('|').map(cell=>cell.trim()))}finalNotes=resultLines.slice(finalRows.length).map(line=>line.trim()).filter(line=>line.startsWith('Checkout totals'));finalOutput=finalRows.length?finalRows.map((row,i)=>'| '+row.map(cell=>cell.replace(/\|/g,'\\|')).join(' | ')+' |'+(i===0?'\n| '+row.map(()=>'---').join(' | ')+' |':'')).join('\n')+(finalNotes.length?'\n\n'+finalNotes.join('\n\n'):''):'';byId('final-output').hidden=!finalRows.length;const table=byId('final-table');table.replaceChildren();finalRows.forEach((row,i)=>{const tr=document.createElement('tr');row.forEach(value=>{const cell=document.createElement(i?'td':'th');cell.textContent=value;tr.append(cell)});table.append(tr)});byId('final-notes').textContent=finalNotes.join(' ');}function resultImage(){if(!finalRows.length)throw Error('No final output to save yet.');const canvas=document.createElement('canvas'),ctx=canvas.getContext('2d');ctx.font='16px sans-serif';const widths=finalRows[0].map((_,i)=>Math.max(...finalRows.map(row=>ctx.measureText(row[i]||'').width),100)+32);const width=Math.ceil(widths.reduce((a,b)=>a+b,0)+48);canvas.width=width*2;canvas.height=(finalRows.length*44+finalNotes.length*50+80)*2;ctx.scale(2,2);ctx.fillStyle='#fff';ctx.fillRect(0,0,width,canvas.height/2);ctx.font='bold 20px sans-serif';ctx.fillStyle='#172720';ctx.fillText('Shopping comparison',24,30);ctx.font='16px sans-serif';finalRows.forEach((row,i)=>{let x=24,y=48+i*44;row.forEach((cell,j)=>{ctx.fillStyle=i?'#fff':'#eaf4ed';ctx.fillRect(x,y,widths[j],44);ctx.strokeStyle='#dce7df';ctx.strokeRect(x,y,widths[j],44);ctx.fillStyle='#172720';ctx.font=(i?'':'bold ')+'16px sans-serif';ctx.fillText(cell,x+12,y+27);x+=widths[j]})});ctx.font='14px sans-serif';finalNotes.forEach((note,i)=>{ctx.fillStyle='#34483a';ctx.fillText(note,24,48+finalRows.length*44+26+i*50,width-48)});return new Promise((resolve,reject)=>canvas.toBlob(blob=>blob?resolve(blob):reject(Error('Could not create image.')),'image/png'))}byId('copy-image').onclick=async()=>{try{if(!window.ClipboardItem||!navigator.clipboard.write)throw Error('Image copying is not supported by this browser.');await navigator.clipboard.write([new ClipboardItem({'image/png':resultImage()})]);byId('error').textContent=''}catch(e){byId('error').textContent=e.message||'Could not copy image.'}};byId('download-image').onclick=async()=>{try{const blob=await resultImage(),url=URL.createObjectURL(blob),link=document.createElement('a');link.href=url;link.download='shopping-comparison.png';link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);byId('error').textContent=''}catch(e){byId('error').textContent=e.message||'Could not download image.'}};byId('save-run').onclick=async()=>{try{byId('save-run').disabled=true;await api('/save',{});viewingHistory=false;lastOutput='';renderOutput('');for(const id of ['products','dish','food_dish','answer'])byId(id).value='';document.querySelectorAll('#apps input:checked').forEach(input=>input.checked=false);byId('mode').value='grocery';change();byId('command').textContent='Command will appear here.';byId('error').textContent='';byId('status').textContent='Idle';await refreshHistory()}catch(e){byId('error').textContent=e.message}};byId('live').onclick=()=>{viewingHistory=false;lastOutput=null};async function refreshHistory(){const data=await api('/history'),signature=data.runs.map(run=>run.id).join(',');if(signature===historySignature)return;historySignature=signature;const list=byId('history-list');list.replaceChildren();data.runs.forEach(run=>{const button=document.createElement('button'),time=document.createElement('small');button.className='secondary';button.textContent=run.title;time.textContent=new Date(run.time).toLocaleString();button.append(time);button.onclick=async()=>{try{const saved=await api('/history/'+run.id);viewingHistory=true;byId('save-run').disabled=true;renderOutput(saved.output);byId('status').textContent='Saved run'}catch(e){byId('error').textContent='Could not load saved run.'}};list.append(button)})}setInterval(async()=>{try{let r=await api('/status');if(!viewingHistory){if(r.output!==lastOutput){renderOutput(r.output);lastOutput=r.output}byId('status').textContent=r.running?'Running':'Idle';byId('save-run').disabled=!r.can_save}await refreshHistory()}catch(e){}},1200);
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
