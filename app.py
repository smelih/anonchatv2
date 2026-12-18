import json
import logging
import os
import uuid
from datetime import datetime
from flask import (
    Flask,
    jsonify,
    render_template_string,
    request,
    send_from_directory,
    session,
)

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "degistir-bunu-uzun-sifre-5056")
ACCESS_KEY = os.environ.get("ACCESS_KEY", "gizli-anahtar-123")
app.config["MAX_CONTENT_LENGTH"] = 100 * 1024 * 1024  # Maks 100 MB dosya

DATA_FILE = "/data/messages.json"
UPLOAD_DIR = "/data/uploads"
ALLOWED_EXT = {"png", "jpg", "jpeg", "gif", "webp", "mp4", "mov", "webm"}

log = logging.getLogger("werkzeug")
log.setLevel(logging.ERROR)


def load_messages():
    if not os.path.exists(DATA_FILE):
        return []
    try:
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return []


def save_messages(msgs):
    os.makedirs(os.path.dirname(DATA_FILE), exist_ok=True)
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(msgs, f, ensure_ascii=False)


HTML_PAGE = """<!DOCTYPE html>
<html lang="tr">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no" />
  <meta name="apple-mobile-web-app-capable" content="yes" />
  <meta name="apple-mobile-web-app-status-bar-style" content="black-translucent" />
  <meta name="apple-mobile-web-app-title" content="Galeri Not" />
  <title>Galeri Not</title>
  <style>
    * { box-sizing: border-box; margin: 0; padding: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }
    body { background: #0f0f0f; color: #f0f0f0; height: 100dvh; display: flex; flex-direction: column; overflow: hidden; }
    #login { display: flex; flex-direction: column; justify-content: center; align-items: center; height: 100%; gap: 12px; padding: 24px; }
    #login h2 { font-size: 18px; font-weight: 500; color: #aaa; margin-bottom: 4px; }
    #login input { padding: 14px 16px; border-radius: 12px; border: 1px solid #333; background: #1c1c1e; color: #fff; font-size: 16px; width: 100%; max-width: 280px; text-align: center; outline: none; }
    #login button { padding: 14px 24px; border-radius: 12px; border: none; background: #2b6cb0; color: #fff; font-size: 16px; font-weight: 600; cursor: pointer; width: 100%; max-width: 280px; }
    #err { color: #f56565; font-size: 14px; min-height: 20px; }
    #chat { display: none; flex-direction: column; height: 100%; }
    header { display: flex; justify-content: space-between; align-items: center; padding: 12px 16px; background: #1c1c1e; border-bottom: 1px solid #2c2c2e; }
    header .left { display: flex; flex-direction: column; }
    header .title { font-weight: 600; font-size: 15px; }
    header .me { font-size: 11px; color: #888; }
    header .actions { display: flex; gap: 8px; }
    .btn-small { background: #2c2c2e; color: #fff; border: none; padding: 7px 10px; border-radius: 8px; font-size: 12px; cursor: pointer; }
    .btn-danger { background: #c53030; color: #fff; border: none; padding: 7px 10px; border-radius: 8px; font-size: 12px; font-weight: 600; cursor: pointer; }
    #messages { flex: 1; overflow-y: auto; padding: 14px; display: flex; flex-direction: column; gap: 10px; -webkit-overflow-scrolling: touch; }
    .msg { background: #1e1e20; border: 1px solid #2c2c2e; padding: 10px 12px; border-radius: 14px; max-width: 85%; align-self: flex-start; word-break: break-word; line-height: 1.4; font-size: 15px; }
    .msg.mine { background: #1e3a5f; border-color: #2b4f7d; align-self: flex-end; }
    .sender { font-size: 12px; font-weight: 600; color: #63b3ed; margin-bottom: 4px; }
    .msg.mine .sender { color: #90cdf4; }
    .media img, .media video { max-width: 100%; max-height: 360px; border-radius: 10px; margin-top: 6px; display: block; background: #000; }
    .time { font-size: 10px; color: #999; margin-top: 5px; text-align: right; }
    form { display: flex; align-items: center; gap: 8px; padding: 10px 12px 18px 12px; background: #1c1c1e; border-top: 1px solid #2c2c2e; }
    .file-btn { background: #2c2c2e; color: #fff; padding: 10px 12px; border-radius: 22px; font-size: 18px; cursor: pointer; flex-shrink: 0; display: flex; align-items: center; justify-content: center; }
    .file-btn.has-file { background: #2f855a; }
    form input[type="text"] { flex: 1; padding: 12px 14px; border-radius: 22px; border: 1px solid #333; background: #0f0f0f; color: #fff; font-size: 16px; outline: none; min-width: 0; }
    form button[type="submit"] { padding: 12px 16px; border-radius: 22px; border: none; background: #2b6cb0; color: #fff; font-size: 15px; font-weight: 600; cursor: pointer; flex-shrink: 0; }
    #uploadStatus { font-size: 11px; color: #90cdf4; padding: 0 14px 6px 14px; background: #1c1c1e; display: none; }
  </style>
</head>
<body>
  <div id="login">
    <h2>Özel Oda Girişi</h2>
    <input type="text" id="nameInput" placeholder="İsmin (Örn: Melih)" autocomplete="off" />
    <input type="password" id="keyInput" placeholder="Anahtar kelime" autocomplete="off" onkeypress="if(event.key==='Enter') login()" />
    <button onclick="login()">Giriş</button>
    <div id="err"></div>
  </div>

  <div id="chat">
    <header>
      <div class="left">
        <span class="title">Grup Sohbeti</span>
        <span class="me" id="meLabel"></span>
      </div>
      <div class="actions">
        <button class="btn-small" onclick="logout()">Çıkış</button>
        <button class="btn-danger" onclick="clearAll()">Tümünü Sil</button>
      </div>
    </header>
    <div id="messages"></div>
    <div id="uploadStatus"></div>
    <form onsubmit="sendMsg(event)">
      <label class="file-btn" id="fileLabel" title="Fotoğraf veya video ekle">
        📎
        <input type="file" id="fileInput" accept="image/*,video/*" hidden onchange="fileSelected()" />
      </label>
      <input type="text" id="msgInput" placeholder="Bir şeyler yaz..." autocomplete="off" />
      <button type="submit">Gönder</button>
    </form>
  </div>

  <script>
    let currentUser = '';
    let lastCount = -1;
    let pollTimer = null;

    async function checkSession() {
      const res = await fetch('/api/me');
      if (res.ok) {
        const data = await res.json();
        currentUser = data.name;
        showChat();
      }
    }

    function showChat() {
      document.getElementById('login').style.display = 'none';
      document.getElementById('chat').style.display = 'flex';
      document.getElementById('meLabel').textContent = 'Giriş: ' + currentUser;
      loadMsgs();
      if (!pollTimer) pollTimer = setInterval(loadMsgs, 3000);
    }

    async function login() {
      const name = document.getElementById('nameInput').value.trim();
      const key = document.getElementById('keyInput').value;
      const err = document.getElementById('err');
      err.textContent = '';
      if (!name) {
        err.textContent = 'İsim yazmalısın';
        return;
      }
      const res = await fetch('/api/login', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({name, key})
      });
      if (res.ok) {
        currentUser = name;
        showChat();
      } else {
        err.textContent = 'Hatalı anahtar';
      }
    }

    async function logout() {
      await fetch('/api/logout', {method: 'POST'});
      location.reload();
    }

    function fileSelected() {
      const fi = document.getElementById('fileInput');
      const label = document.getElementById('fileLabel');
      const status = document.getElementById('uploadStatus');
      if (fi.files.length > 0) {
        label.classList.add('has-file');
        status.style.display = 'block';
        status.textContent = 'Seçili dosya: ' + fi.files[0].name;
      } else {
        label.classList.remove('has-file');
        status.style.display = 'none';
      }
    }

    async function loadMsgs() {
      const res = await fetch('/api/messages');
      if (res.status === 401) {
        location.reload();
        return;
      }
      if (!res.ok) return;
      const msgs = await res.json();
      if (msgs.length === lastCount) return;
      lastCount = msgs.length;

      const box = document.getElementById('messages');
      const atBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 120;
      box.innerHTML = msgs.map(m => {
        const mine = m.name === currentUser ? ' mine' : '';
        let mediaHtml = '';
        if (m.media) {
          if (m.media_type === 'video') {
            mediaHtml = `<div class="media"><video src="/uploads/${encodeURIComponent(m.media)}" controls playsinline preload="metadata"></video></div>`;
          } else {
            mediaHtml = `<div class="media"><a href="/uploads/${encodeURIComponent(m.media)}" target="_blank"><img src="/uploads/${encodeURIComponent(m.media)}" loading="lazy" /></a></div>`;
          }
        }
        const textHtml = m.text ? `<div>${escapeHtml(m.text)}</div>` : '';
        return `<div class="msg${mine}"><div class="sender">${escapeHtml(m.name)}</div>${textHtml}${mediaHtml}<div class="time">${escapeHtml(m.time)}</div></div>`;
      }).join('');
      if (atBottom || lastCount <= 1) box.scrollTop = box.scrollHeight;
    }

    async function sendMsg(e) {
      e.preventDefault();
      const input = document.getElementById('msgInput');
      const fi = document.getElementById('fileInput');
      const status = document.getElementById('uploadStatus');
      const text = input.value.trim();
      const file = fi.files[0];
      if (!text && !file) return;

      const formData = new FormData();
      if (text) formData.append('text', text);
      if (file) formData.append('file', file);

      input.value = '';
      if (file) {
        status.style.display = 'block';
        status.textContent = 'Yükleniyor...';
      }

      const res = await fetch('/api/messages', {
        method: 'POST',
        body: formData
      });

      fi.value = '';
      document.getElementById('fileLabel').classList.remove('has-file');
      status.style.display = 'none';

      if (res.ok) {
        lastCount = -1;
        loadMsgs();
      } else {
        alert('Gönderim başarısız (dosya boyutu veya türü desteklenmiyor olabilir).');
      }
    }

    async function clearAll() {
      if (!confirm('Tüm mesajlar ve yüklenen foto/videolar silinecek. Emin misin?')) return;
      await fetch('/api/clear', {method: 'POST'});
      lastCount = -1;
      loadMsgs();
    }

    function escapeHtml(str) {
      return String(str).replace(/[&<>"']/g, m => ({
        '&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'
      }[m]));
    }

    checkSession();
  </script>
</body>
</html>
"""


@app.route("/")
def index():
    return render_template_string(HTML_PAGE)


@app.route("/api/me", methods=["GET"])
def me():
    if not session.get("auth") or not session.get("name"):
        return jsonify({"ok": False}), 401
    return jsonify({"name": session["name"]})


@app.route("/api/login", methods=["POST"])
def login():
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()[:30]
    key = data.get("key") or ""
    if name and key == ACCESS_KEY:
        session["auth"] = True
        session["name"] = name
        return jsonify({"ok": True, "name": name})
    return jsonify({"ok": False}), 401


@app.route("/api/logout", methods=["POST"])
def logout():
    session.clear()
    return jsonify({"ok": True})


@app.route("/uploads/<path:filename>")
def uploaded_file(filename):
    if not session.get("auth"):
        return jsonify({"error": "Yetkisiz"}), 401
    return send_from_directory(UPLOAD_DIR, filename)


@app.route("/api/messages", methods=["GET", "POST"])
def messages():
    if not session.get("auth"):
        return jsonify({"error": "Yetkisiz"}), 401
    if request.method == "GET":
        return jsonify(load_messages())

    text = (request.form.get("text") or "").strip()
    file = request.files.get("file")
    media_filename = None
    media_type = None

    if file and file.filename:
        ext = file.filename.rsplit(".", 1)[-1].lower() if "." in file.filename else ""
        if ext not in ALLOWED_EXT:
            return jsonify({"error": "Desteklenmeyen dosya türü"}), 400
        os.makedirs(UPLOAD_DIR, exist_ok=True)
        media_filename = f"{uuid.uuid4().hex}.{ext}"
        file.save(os.path.join(UPLOAD_DIR, media_filename))
        media_type = "video" if ext in {"mp4", "mov", "webm"} else "image"

    if text or media_filename:
        msgs = load_messages()
        msgs.append({
            "name": session.get("name", "Anonim"),
            "text": text,
            "media": media_filename,
            "media_type": media_type,
            "time": datetime.now().strftime("%H:%M"),
        })
        save_messages(msgs)

    return jsonify({"ok": True})


@app.route("/api/clear", methods=["POST"])
def clear():
    if not session.get("auth"):
        return jsonify({"error": "Yetkisiz"}), 401
    save_messages([])
    if os.path.isdir(UPLOAD_DIR):
        for fname in os.listdir(UPLOAD_DIR):
            try:
                os.remove(os.path.join(UPLOAD_DIR, fname))
            except OSError:
                pass
    return jsonify({"ok": True})


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False)