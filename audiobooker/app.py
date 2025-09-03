import sys
from pathlib import Path
# Ensure project root is on sys.path so package imports work when running directly
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from flask import Flask, render_template_string, request, jsonify, send_from_directory
from pathlib import Path
import os
import threading
import time
import traceback

from audiobooker import pdf_reader, tts

app = Flask(__name__)
BASE_DIR = Path(__file__).parent
OUT_DIR = BASE_DIR / 'output'
OUT_DIR.mkdir(exist_ok=True)

# generation statuses: 'idle', 'in_progress', 'done', 'error'
GEN_STATUS = {
    'chapters': [],
    'overall': 'idle',
    'errors': []
}

TEMPLATE = '''
<!doctype html>
<html>
  <head>
    <meta charset="utf-8">
    <title>Audiobooker</title>
    <style>
      #progress { width: 80%; height: 20px; }
      .status-in_progress { color: orange; }
      .status-done { color: green; }
      .status-idle { color: gray; }
    </style>
  </head>
  <body>
    <h1>Audiobooker</h1>
    <div>
      <label>Speed: <span id="speed_val">0</span>%</label>
      <input id="speed" type="range" min="-50" max="50" value="0" oninput="document.getElementById('speed_val').innerText=this.value">
    </div>
    <div>
      <label>Engine: pyttsx3 (local)</label>
    </div>
    <div>
      <button id="gen_all">Generate all</button>
    </div>
    <div>
      <progress id="progress" value="0" max="100"></progress>
      <span id="progress_text">0%</span>
    </div>
    <ul id="chapters"></ul>
    <script>
      let chapters = {{ initial_chapters|tojson }};
      function renderChapters(){
        const ul = document.getElementById('chapters');
        ul.innerHTML='';
        chapters.forEach((c, idx)=>{
          const li = document.createElement('li');
          li.id = 'chap-'+idx;
          li.innerHTML = `<strong>${c[0]}</strong> <button onclick="gen(${idx})">Generate</button> <a href='/output/${idx}.mp3' target='_blank'>Play</a> <span id='status-${idx}' class='status-idle'>idle</span>`;
          ul.appendChild(li);
        });
        pollStatus();
      }
      async function gen(idx){
        const speed = document.getElementById('speed').value;
        const engine = 'pyttsx3';
        // optimistic UI update
        const statusEl = document.getElementById('status-'+idx);
        if(statusEl){ statusEl.innerText = 'in_progress'; statusEl.className='status-in_progress'; }
        await fetch('/synthesize', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({index:idx, speed})});
      }
      async function gen_all(){
        const speed = document.getElementById('speed').value;
        const engine = 'pyttsx3';
        // optimistic UI update for all
        chapters.forEach((c, idx)=>{
          const statusEl = document.getElementById('status-'+idx);
          if(statusEl){ statusEl.innerText = 'in_progress'; statusEl.className='status_in_progress'; }
        });
        await fetch('/synthesize_all', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({speed})});
      }
      document.getElementById('gen_all').onclick = gen_all;

      let polling = false;
      async function pollStatus(){
        if(polling) return;
        polling = true;
        try{
          while(true){
            const res = await fetch('/status');
            const s = await res.json();
            const total = s.chapters.length;
            let done = 0;
            s.chapters.forEach((st, idx)=>{
              const el = document.getElementById('status-'+idx);
              if(!el) return;
              el.innerText = st;
              el.className = 'status-'+st;
              if(st === 'done') done += 1;
            });
            const pct = total ? Math.round((done/total)*100) : 0;
            document.getElementById('progress').value = pct;
            document.getElementById('progress_text').innerText = pct + '%';
            if(s.overall === 'idle' && done === total){
              // finished
              await new Promise(r=>setTimeout(r, 1000));
              // continue polling occasionally
            }
            await new Promise(r=>setTimeout(r, 1000));
          }
        }catch(e){
          console.error(e);
        }finally{ polling = false; }
      }

      renderChapters();
    </script>
  </body>
</html>
'''

def ensure_status_initialized(chapters_count):
    if len(GEN_STATUS['chapters']) != chapters_count:
        GEN_STATUS['chapters'] = ['idle'] * chapters_count
        GEN_STATUS['overall'] = 'idle'

@app.route('/')
def index():
    text = '\n'.join(pdf_reader.read_pdf_text_lines(pdf_reader.DEFAULT_PDF))
    ch = tts.split_into_chapters(text)
    ensure_status_initialized(len(ch))
    return render_template_string(TEMPLATE, initial_chapters=ch)

@app.route('/chapters')
def chapters():
    text = '\n'.join(pdf_reader.read_pdf_text_lines(pdf_reader.DEFAULT_PDF))
    ch = tts.split_into_chapters(text)
    ensure_status_initialized(len(ch))
    # return list of [title, length]
    return jsonify([[title, len(body)] for title, body in ch])

@app.route('/status')
def status():
    total = len(GEN_STATUS['chapters'])
    done = sum(1 for s in GEN_STATUS['chapters'] if s == 'done')
    if total == 0:
        pct = 0
    else:
        pct = round((done/total)*100)
    return jsonify({'chapters': GEN_STATUS['chapters'], 'overall': GEN_STATUS['overall'], 'progress': pct})

def _synthesize_task(index, speed):
    try:
        print(f'SERVER: _synthesize_task starting for index={index} at {time.time()}')
        GEN_STATUS['overall'] = 'in_progress'
        text = '\n'.join(pdf_reader.read_pdf_text_lines(pdf_reader.DEFAULT_PDF))
        ch = tts.split_into_chapters(text)
        title, body = ch[index]
        GEN_STATUS['chapters'][index] = 'in_progress'
        out_path = OUT_DIR / f'{index}.mp3'
        print(f'SERVER: will synthesize chapter {index} -> {out_path}')
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        try:
            tts.synthesize(body, out_path, voice=None, speed=float(speed))
            GEN_STATUS['chapters'][index] = 'done'

            print(f'SERVER: synthesis done for chapter {index} at {time.time()}')
        except Exception as e:
            GEN_STATUS['chapters'][index] = 'error'
            GEN_STATUS['errors'].append(f'chapter {index}: {e}')
            print('Error synthesizing chapter', index, e)
            traceback.print_exc()
    except Exception as e:
        GEN_STATUS['chapters'][index] = 'error'
        GEN_STATUS['errors'].append(f'chapter {index}: {e}')
        print('Error synthesizing:', e)
        traceback.print_exc()
    finally:
        if all(s == 'done' for s in GEN_STATUS['chapters']):
            GEN_STATUS['overall'] = 'idle'

@app.route('/synthesize', methods=['POST'])
def synthesize():
    data = request.get_json()
    idx = int(data.get('index'))
    speed = float(data.get('speed', 0))
    engine = data.get('engine', 'edge') # Default to 'edge' if not provided
    print(f'SERVER: synthesize request for index={idx} speed={speed} engine={engine}')
    # run in background thread to allow polling
    t = threading.Thread(target=_synthesize_task, args=(idx, speed), daemon=True)
    t.start()
    print(f'SERVER: started thread {t.name} for chapter {idx}')
    return ('', 202)

def _synthesize_all_task(speed):
    try:
        GEN_STATUS['overall'] = 'in_progress'
        text = '\n'.join(pdf_reader.read_pdf_text_lines(pdf_reader.DEFAULT_PDF))
        ch = tts.split_into_chapters(text)
        for idx, (title, body) in enumerate(ch):
            GEN_STATUS['chapters'][idx] = 'in_progress'
            out_path = OUT_DIR / f'{idx}.mp3'
            OUT_DIR.mkdir(parents=True, exist_ok=True)
            try:
                tts.synthesize(body, out_path, voice=None, speed=float(speed))
                GEN_STATUS['chapters'][idx] = 'done'
            except Exception as e:
                GEN_STATUS['chapters'][idx] = 'error'
                GEN_STATUS['errors'].append(f'chapter {idx}: {e}')
                print('Error synthesizing chapter', idx, e)
                traceback.print_exc()
    except Exception as e:
        GEN_STATUS['errors'].append(f'all: {e}')
        print('Error synthesizing all:', e)
        traceback.print_exc()
    finally:
        GEN_STATUS['overall'] = 'idle'

@app.route('/synthesize_all', methods=['POST'])
def synthesize_all():
    data = request.get_json()
    speed = float(data.get('speed', 0))
    engine = data.get('engine', 'edge') # Default to 'edge' if not provided
    t = threading.Thread(target=_synthesize_all_task, args=(speed,), daemon=True)
    t.start()
    return ('', 202)


@app.route('/debug_synth')
def debug_synth():
    # Run one synthesis synchronously for debugging
    try:
        text = '\n'.join(pdf_reader.read_pdf_text_lines(pdf_reader.DEFAULT_PDF))
        ch = tts.split_into_chapters(text)
        if not ch:
            return ('no chapters', 400)
        title, body = ch[0]
        out_path = OUT_DIR / 'debug_0.mp3'
        print('DEBUG_SYNTH: starting')
        tts.synthesize(body, out_path)
        print('DEBUG_SYNTH: finished')
        return ('ok', 200)
    except Exception as e:
        print('DEBUG_SYNTH error', e)
        traceback.print_exc()
        return (str(e), 500)

@app.route('/output/<path:filename>')
def output_file(filename):
    return send_from_directory(OUT_DIR, filename)

@app.route('/errors')
def errors():
    return jsonify(GEN_STATUS.get('errors', []))

if __name__ == '__main__':
    # enable threaded server so background threads and polling work well
    app.run(port=5000, threaded=True)
