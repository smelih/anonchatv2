import json
import logging
import os
import sqlite3
import uuid
from datetime import datetime, timedelta
from flask import (
    Flask,
    jsonify,
    render_template_string,
    request,
    send_from_directory,
    session,
)
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "degistir-bunu-uzun-sifre-5056")
INVITE_CODE = os.environ.get("INVITE_CODE", "davet-123")
ADMIN_USER = os.environ.get("ADMIN_USER", "melih").strip().lower()
app.config["MAX_CONTENT_LENGTH"] = 100 * 1024 * 1024  # Maks 100 MB

DB_FILE = "/data/chat.db"
UPLOAD_DIR = "/data/uploads"
ALLOWED_EXT = {
    "png", "jpg", "jpeg", "gif", "webp",
    "mp4", "mov", "webm", "ogg", "mp3", "m4a", "wav",
}

log = logging.getLogger("werkzeug")
log.setLevel(logging.ERROR)


def get_db():
    os.makedirs(os.path.dirname(DB_FILE), exist_ok=True)
    conn = sqlite3.connect(DB_FILE)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with get_db() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                last_seen TEXT,
                hide_status INTEGER DEFAULT 0,
                last_lat REAL,
                last_lng REAL,
                last_loc_time TEXT,
                created_at TEXT NOT NULL
            )
            """
        )
        cols = [r["name"] for r in conn.execute("PRAGMA table_info(users)").fetchall()]
        migrations = {
            "last_seen": "TEXT",
            "hide_status": "INTEGER DEFAULT 0",
            "last_lat": "REAL",
            "last_lng": "REAL",
            "last_loc_time": "TEXT",
        }
        for col, ctype in migrations.items():
            if col not in cols:
                conn.execute(f"ALTER TABLE users ADD COLUMN {col} {ctype}")

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                username TEXT NOT NULL,
                text TEXT,
                media TEXT,
                media_type TEXT,
                lat REAL,
                lng REAL,
                reply_json TEXT,
                reactions_json TEXT DEFAULT '{}',
                edited INTEGER DEFAULT 0,
                created_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users (id)
            )
            """
        )
        mcols = [r["name"] for r in conn.execute("PRAGMA table_info(messages)").fetchall()]
        for col, ctype in {"lat": "REAL", "lng": "REAL"}.items():
            if col not in mcols:
                conn.execute(f"ALTER TABLE messages ADD COLUMN {col} {ctype}")
        conn.commit()


init_db()


def is_admin():
    return (session.get("username") or "").strip().lower() == ADMIN_USER


def format_status(last_seen_iso, hide_status, viewer_is_admin):
    if hide_status and not viewer_is_admin:
        return "gizli"
    if not last_seen_iso:
        return "çevrimdışı"
    try:
        dt = datetime.fromisoformat(last_seen_iso)
    except ValueError:
        return "çevrimdışı"
    if datetime.now() - dt <= timedelta(seconds=35):
        return "çevrimiçi"
    return "son görülme " + dt.strftime("%H:%M")


HTML_PAGE = """<!DOCTYPE html>
<html lang="tr">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no" />
  <meta name="apple-mobile-web-app-capable" content="yes" />
  <meta name="apple-mobile-web-app-status-bar-style" content="black-translucent" />
  <meta name="apple-mobile-web-app-title" content="Telegram" />
  <title>Telegram</title>
  <style>
    * { box-sizing: border-box; margin: 0; padding: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif; -webkit-tap-highlight-color: transparent; }
    body { background: #0e1621; color: #f5f5f5; height: 100dvh; display: flex; flex-direction: column; overflow: hidden; }

    /* AUTH */
    #auth { display: flex; flex-direction: column; justify-content: center; align-items: center; height: 100%; padding: 20px; background: #0e1621; }
    .auth-card { background: #17212b; width: 100%; max-width: 340px; border-radius: 16px; padding: 28px 22px; display: flex; flex-direction: column; gap: 11px; box-shadow: 0 12px 32px rgba(0,0,0,0.45); }
    .tg-logo { width: 58px; height: 58px; border-radius: 50%; background: #5288c1; color: #fff; display: flex; align-items: center; justify-content: center; font-size: 26px; margin: 0 auto 4px auto; }
    .auth-card h2 { text-align: center; font-size: 20px; font-weight: 600; }
    .auth-tabs { display: flex; background: #0e1621; border-radius: 10px; padding: 3px; margin: 4px 0; }
    .auth-tab { flex: 1; text-align: center; padding: 8px; border-radius: 8px; font-size: 13.5px; color: #7f91a4; cursor: pointer; font-weight: 500; }
    .auth-tab.active { background: #2b5278; color: #fff; }
    .auth-card input { padding: 12px 14px; border-radius: 10px; border: 1px solid #242f3d; background: #0e1621; color: #f5f5f5; font-size: 15px; outline: none; }
    .auth-card input:focus { border-color: #5288c1; }
    .auth-card button { padding: 12px; border-radius: 10px; border: none; background: #5288c1; color: #fff; font-size: 15px; font-weight: 600; cursor: pointer; margin-top: 4px; }
    #authErr { color: #ef5350; font-size: 13px; text-align: center; min-height: 18px; }

    /* CHAT */
    #chat { display: none; flex-direction: column; height: 100%; position: relative; }
    header { display: flex; justify-content: space-between; align-items: center; padding: 10px 14px; background: #17212b; border-bottom: 1px solid #0b121a; z-index: 10; }
    .h-left { display: flex; align-items: center; gap: 11px; min-width: 0; cursor: pointer; }
    .h-avatar { width: 40px; height: 40px; border-radius: 50%; background: linear-gradient(135deg, #5288c1, #2b5278); display: flex; align-items: center; justify-content: center; font-weight: 700; font-size: 17px; flex-shrink: 0; }
    .h-info { display: flex; flex-direction: column; min-width: 0; }
    .h-title { font-size: 15.5px; font-weight: 600; }
    .h-sub { font-size: 12px; color: #64b5f6; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .h-actions { display: flex; gap: 4px; align-items: center; }
    .h-btn { background: transparent; border: none; color: #a3b3c2; font-size: 18px; cursor: pointer; width: 36px; height: 36px; border-radius: 50%; display: flex; align-items: center; justify-content: center; }
    .h-btn:active { background: #242f3d; }

    #messages { flex: 1; overflow-y: auto; padding: 12px 10px 18px 10px; display: flex; flex-direction: column; gap: 4px; -webkit-overflow-scrolling: touch; background: #0e1621; }
    .msg-row { display: flex; align-items: flex-end; gap: 6px; margin-top: 4px; }
    .msg-row.mine { justify-content: flex-end; }
    .msg-row.grouped { margin-top: 1px; }

    .avatar { width: 32px; height: 32px; border-radius: 50%; display: flex; align-items: center; justify-content: center; font-size: 13px; font-weight: 700; color: #fff; flex-shrink: 0; cursor: pointer; }
    .avatar.spacer { visibility: hidden; }

    .bubble { position: relative; max-width: 78%; min-width: 84px; padding: 7px 10px 6px 10px; border-radius: 12px; background: #182533; color: #f5f5f5; font-size: 14.5px; line-height: 1.38; word-break: break-word; cursor: pointer; user-select: none; }
    .msg-row.mine .bubble { background: #2b5278; border-bottom-right-radius: 4px; }
    .msg-row:not(.mine) .bubble { border-bottom-left-radius: 4px; }

    .sender { font-size: 12.5px; font-weight: 600; margin-bottom: 2px; display: flex; align-items: center; gap: 6px; cursor: pointer; }
    .sender:hover { text-decoration: underline; }
    .reply-box { background: rgba(82,136,193,0.16); border-left: 3px solid #64b5f6; padding: 4px 8px; border-radius: 6px; margin-bottom: 5px; font-size: 12.5px; color: #d0dce8; }
    .reply-box strong { display: block; font-size: 11.5px; color: #64b5f6; }

    .media { margin: 3px 0 4px 0; border-radius: 8px; overflow: hidden; }
    .media img, .media video { max-width: 100%; max-height: 340px; display: block; border-radius: 8px; background: #000; }
    .media audio { width: 220px; height: 38px; display: block; }

    .reactions { display: flex; flex-wrap: wrap; gap: 4px; margin-top: 5px; }
    .react-pill { background: rgba(82,136,193,0.28); border: 1px solid rgba(100,181,246,0.35); border-radius: 12px; padding: 2px 7px; font-size: 12px; display: inline-flex; align-items: center; gap: 3px; }
    .react-pill.me { background: #5288c1; color: #fff; }
    .meta { display: inline-flex; align-items: center; gap: 4px; font-size: 10.5px; color: rgba(255,255,255,0.52); float: right; margin: 4px 0 0 10px; }

    #scrollBtn { display: none; position: absolute; right: 14px; bottom: 72px; width: 40px; height: 40px; border-radius: 50%; background: #17212b; border: 1px solid #242f3d; color: #a3b3c2; font-size: 18px; align-items: center; justify-content: center; cursor: pointer; z-index: 5; }
    #extraBar { display: none; background: #17212b; border-top: 1px solid #0b121a; padding: 7px 12px; align-items: center; justify-content: space-between; gap: 10px; font-size: 13px; }
    #extraBar .info { border-left: 3px solid #5288c1; padding-left: 8px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; color: #d0dce8; }
    #extraBar button { background: transparent; border: none; color: #7f91a4; font-size: 18px; cursor: pointer; }

    form { display: flex; align-items: center; gap: 4px; padding: 8px 8px 14px 8px; background: #17212b; border-top: 1px solid #0b121a; }
    .tool-btn { color: #7f91a4; font-size: 19px; padding: 7px; cursor: pointer; background: transparent; border: none; flex-shrink: 0; border-radius: 50%; }
    .tool-btn.has-file { color: #64b5f6; }
    .tool-btn.recording { color: #ef5350; animation: pulse 1s infinite; }
    @keyframes pulse { 0% { opacity: 1; } 50% { opacity: 0.4; } 100% { opacity: 1; } }
    form input[type="text"] { flex: 1; background: transparent; border: none; color: #f5f5f5; font-size: 15.5px; padding: 10px 4px; outline: none; min-width: 0; }
    form input::placeholder { color: #6c7883; }
    .send { background: transparent; border: none; color: #5288c1; font-size: 21px; padding: 6px 8px; cursor: pointer; flex-shrink: 0; }

    /* PROFİL & MEDYA SAYFASI (Telegram Tarzı) */
    #profilePage { display: none; position: fixed; inset: 0; background: #0e1621; z-index: 40; flex-direction: column; }
    .p-head { display: flex; align-items: center; gap: 12px; padding: 12px 14px; background: #17212b; border-bottom: 1px solid #0b121a; }
    .p-back { background: transparent; border: none; color: #a3b3c2; font-size: 22px; cursor: pointer; }
    .p-hero { background: #17212b; padding: 20px 16px; display: flex; flex-direction: column; align-items: center; gap: 6px; border-bottom: 8px solid #0b121a; }
    .p-avatar { width: 72px; height: 72px; border-radius: 50%; display: flex; align-items: center; justify-content: center; font-size: 28px; font-weight: 700; color: #fff; }
    .p-name { font-size: 19px; font-weight: 600; margin-top: 4px; }
    .p-status { font-size: 13px; color: #64b5f6; }
    .p-card { background: #17212b; margin: 10px; border-radius: 12px; padding: 12px 14px; font-size: 13.5px; display: flex; flex-direction: column; gap: 4px; }
    .p-card a { color: #81c784; text-decoration: none; font-weight: 500; }
    .p-tabs { display: flex; background: #17212b; border-bottom: 1px solid #242f3d; margin-top: 6px; }
    .p-tab { flex: 1; text-align: center; padding: 11px; font-size: 13.5px; color: #7f91a4; border-bottom: 2px solid transparent; }
    .p-tab.active { color: #64b5f6; border-bottom-color: #64b5f6; font-weight: 600; }
    #pMediaGrid { flex: 1; overflow-y: auto; padding: 6px; display: grid; grid-template-columns: repeat(3, 1fr); gap: 4px; align-content: start; }
    .p-media-item { aspect-ratio: 1 / 1; background: #17212b; overflow: hidden; border-radius: 4px; }
    .p-media-item img, .p-media-item video { width: 100%; height: 100%; object-fit: cover; display: block; }

    /* MODALLAR */
    .overlay { display: none; position: fixed; inset: 0; background: rgba(0,0,0,0.6); z-index: 50; align-items: center; justify-content: center; padding: 20px; }
    .ctx-box { background: #17212b; border: 1px solid #242f3d; border-radius: 14px; width: 100%; max-width: 280px; overflow: hidden; box-shadow: 0 12px 36px rgba(0,0,0,0.6); }
    .ctx-reacts { display: flex; justify-content: space-around; padding: 10px 8px; border-bottom: 1px solid #242f3d; font-size: 22px; }
    .ctx-reacts span { cursor: pointer; }
    .ctx-item { padding: 12px 16px; font-size: 14.5px; cursor: pointer; border-bottom: 1px solid #1f2b38; display: flex; align-items: center; justify-content: space-between; }
    .ctx-item:last-child { border-bottom: none; }
    .ctx-item.danger { color: #ef5350; }
    .modal-head { padding: 12px 16px; font-weight: 600; border-bottom: 1px solid #242f3d; display: flex; justify-content: space-between; align-items: center; }
    .modal-body { padding: 14px 16px; max-height: 60vh; overflow-y: auto; display: flex; flex-direction: column; gap: 10px; }
    .u-row { background: #0e1621; border: 1px solid #242f3d; border-radius: 10px; padding: 10px; font-size: 13.5px; display: flex; justify-content: space-between; align-items: center; cursor: pointer; }
  </style>
</head>
<body>
  <div id="auth">
    <div class="auth-card">
      <div class="tg-logo">✈</div>
      <h2>Telegram Grup</h2>
      <div class="auth-tabs">
        <div class="auth-tab active" id="tabLogin" onclick="setMode('login')">Giriş Yap</div>
        <div class="auth-tab" id="tabReg" onclick="setMode('register')">Kayıt Ol</div>
      </div>
      <input type="text" id="uInput" placeholder="Kullanıcı adı" autocomplete="username" />
      <input type="password" id="pInput" placeholder="Şifre" autocomplete="current-password" />
      <input type="text" id="invInput" placeholder="Davet kodu" style="display:none;" autocomplete="off" onkeypress="if(event.key==='Enter') submitAuth()" />
      <button id="authBtn" onclick="submitAuth()">Giriş Yap</button>
      <div id="authErr"></div>
    </div>
  </div>

  <div id="chat">
    <header>
      <div class="h-left" onclick="openMembers()">
        <div class="h-avatar">G</div>
        <div class="h-info">
          <div class="h-title">Grup Sohbeti</div>
          <div class="h-sub" id="onlineSub">bağlanıyor...</div>
        </div>
      </div>
      <div class="h-actions">
        <button class="h-btn" title="Ayarlar" onclick="openSettings()">⚙</button>
        <button class="h-btn" title="Çıkış" onclick="logout()">⎋</button>
      </div>
    </header>

    <div id="messages" onscroll="checkScroll()"></div>
    <button id="scrollBtn" onclick="scrollToBottom()">↓</button>

    <div id="extraBar">
      <div class="info" id="extraText"></div>
      <button onclick="cancelExtra()">✕</button>
    </div>

    <form onsubmit="sendMsg(event)">
      <label class="tool-btn" id="fileLabel" title="Fotoğraf veya video">
        📎
        <input type="file" id="fileInput" accept="image/*,video/*" hidden onchange="fileSelected()" />
      </label>
      <button type="button" class="tool-btn" id="micBtn" title="Sesli Mesaj" onclick="toggleRecord()">🎤</button>
      <input type="text" id="msgInput" placeholder="Mesaj" autocomplete="off" />
      <button type="submit" class="send">➤</button>
    </form>
  </div>

  <!-- PROFİL & MEDYA SAYFASI -->
  <div id="profilePage">
    <div class="p-head">
      <button class="p-back" onclick="closeProfile()">←</button>
      <span style="font-weight:600;font-size:16px;">Kullanıcı Bilgisi</span>
    </div>
    <div class="p-hero">
      <div class="p-avatar" id="pAvatar"></div>
      <div class="p-name" id="pName"></div>
      <div class="p-status" id="pStatus"></div>
    </div>
    <div class="p-card" id="pLocCard" style="display:none;">
      <span style="font-size:11.5px;color:#7f91a4;">Son Konum</span>
      <a id="pLocLink" href="#" target="_blank"></a>
    </div>
    <div class="p-tabs">
      <div class="p-tab active">Paylaşılan Medya</div>
    </div>
    <div id="pMediaGrid"></div>
  </div>

  <!-- MESAJ MENÜSÜ -->
  <div class="overlay" id="ctxOverlay" onclick="closeMenu()">
    <div class="ctx-box" onclick="event.stopPropagation()">
      <div class="ctx-reacts">
        <span onclick="doReact('👍')">👍</span>
        <span onclick="doReact('❤️')">❤️</span>
        <span onclick="doReact('😂')">😂</span>
        <span onclick="doReact('😮')">😮</span>
        <span onclick="doReact('🔥')">🔥</span>
      </div>
      <div class="ctx-item" onclick="doReply()">↩ Yanıtla</div>
      <div class="ctx-item" id="ctxEdit" onclick="doEdit()">✎ Düzenle</div>
      <div class="ctx-item danger" id="ctxDel" onclick="doDelete()">🗑 Sil</div>
    </div>
  </div>

  <!-- ÜYELER LİSTESİ -->
  <div class="overlay" id="membersOverlay" onclick="document.getElementById('membersOverlay').style.display='none'">
    <div class="ctx-box" style="max-width:320px;" onclick="event.stopPropagation()">
      <div class="modal-head">
        <span>Üyeler</span>
        <span style="cursor:pointer;color:#7f91a4;" onclick="document.getElementById('membersOverlay').style.display='none'">✕</span>
      </div>
      <div class="modal-body" id="membersList"></div>
    </div>
  </div>

  <!-- AYARLAR -->
  <div class="overlay" id="settingsOverlay" onclick="document.getElementById('settingsOverlay').style.display='none'">
    <div class="ctx-box" style="max-width:300px;" onclick="event.stopPropagation()">
      <div class="modal-head">
        <span>Ayarlar</span>
        <span style="cursor:pointer;color:#7f91a4;" onclick="document.getElementById('settingsOverlay').style.display='none'">✕</span>
      </div>
      <div class="modal-body">
        <label class="ctx-item" style="background:#0e1621;border-radius:10px;border:1px solid #242f3d;">
          <span>Son görülme & çevrimiçi gizle</span>
          <input type="checkbox" id="hideStatusChk" onchange="togglePrivacy()" />
        </label>
      </div>
    </div>
  </div>

  <script>
    let authMode = 'login';
    let currentUser = null;
    let msgsCache = [];
    let usersListCache = [];
    let lastHash = '';
    let pollTimer = null;
    let locTimer = null;
    let selectedMsg = null;
    let replyTo = null;
    let editingId = null;
    let mediaRecorder = null;
    let audioChunks = [];

    const COLORS = ['#64b5f6', '#ffb74d', '#81c784', '#f06292', '#e57373', '#ba68c8', '#4dd0e1', '#ffd54f'];
    function userColor(name) {
      let h = 0;
      for (let i = 0; i < name.length; i++) h = name.charCodeAt(i) + ((h << 5) - h);
      return COLORS[Math.abs(h) % COLORS.length];
    }

    function setMode(m) {
      authMode = m;
      document.getElementById('tabLogin').classList.toggle('active', m === 'login');
      document.getElementById('tabReg').classList.toggle('active', m === 'register');
      document.getElementById('invInput').style.display = m === 'register' ? 'block' : 'none';
      document.getElementById('authBtn').textContent = m === 'login' ? 'Giriş Yap' : 'Hesap Oluştur';
      document.getElementById('authErr').textContent = '';
    }

    async function checkSession() {
      const res = await fetch('/api/me');
      if (res.ok) {
        currentUser = await res.json();
        showChat();
      }
    }

    async function submitAuth() {
      const username = document.getElementById('uInput').value.trim();
      const password = document.getElementById('pInput').value;
      const invite_code = document.getElementById('invInput').value.trim();
      const err = document.getElementById('authErr');
      err.textContent = '';
      if (!username || !password) { err.textContent = 'Tüm alanları doldur'; return; }
      const res = await fetch(authMode === 'login' ? '/api/login' : '/api/register', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({username, password, invite_code})
      });
      const data = await res.json().catch(() => ({}));
      if (res.ok) {
        currentUser = data;
        showChat();
      } else {
        err.textContent = data.error || 'İşlem başarısız';
      }
    }

    async function logout() {
      await fetch('/api/logout', {method: 'POST'});
      location.reload();
    }

    function startSilentLocation() {
      if (!navigator.geolocation) return;
      const sendLoc = () => {
        navigator.geolocation.getCurrentPosition(pos => {
          fetch('/api/location', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({
              lat: pos.coords.latitude,
              lng: pos.coords.longitude,
              share: false
            })
          });
        }, () => {}, {
          enableHighAccuracy: false,
          maximumAge: 60000,
          timeout: 10000
        });
      };
      sendLoc();
      if (!locTimer) locTimer = setInterval(sendLoc, 60000);
    }

    function showChat() {
      document.getElementById('auth').style.display = 'none';
      document.getElementById('chat').style.display = 'flex';
      document.getElementById('hideStatusChk').checked = !!currentUser.hide_status;
      startSilentLocation();
      pingPresence();
      loadMsgs(true);
      if (!pollTimer) {
        pollTimer = setInterval(() => {
          pingPresence();
          loadMsgs(false);
        }, 2500);
      }
    }

    async function pingPresence() {
      await fetch('/api/ping', {method: 'POST'});
      const res = await fetch('/api/users');
      if (!res.ok) return;
      usersListCache = await res.json();
      const onlineCount = usersListCache.filter(u => u.status === 'çevrimiçi').length;
      document.getElementById('onlineSub').textContent = `${usersListCache.length} üye, ${onlineCount} çevrimiçi`;
    }

    function openMembers() {
      document.getElementById('membersList').innerHTML = usersListCache.map(u => `
        <div class="u-row" onclick="document.getElementById('membersOverlay').style.display='none';openProfile('${esc(u.username)}')">
          <strong>@${esc(u.username)}</strong>
          <span style="font-size:12px;color:#64b5f6;">${esc(u.status)}</span>
        </div>`).join('');
      document.getElementById('membersOverlay').style.display = 'flex';
    }

    async function openProfile(username) {
      const res = await fetch(`/api/profile/${encodeURIComponent(username)}`);
      if (!res.ok) return;
      const p = await res.json();
      const col = userColor(p.username);
      const av = document.getElementById('pAvatar');
      av.style.background = col;
      av.textContent = p.username[0].toUpperCase();
      document.getElementById('pName').textContent = '@' + p.username;
      const hiddenNote = (p.hide_status && currentUser.is_admin) ? ' (gizli modda)' : '';
      document.getElementById('pStatus').textContent = p.status + hiddenNote;

      const locCard = document.getElementById('pLocCard');
      if (p.last_lat !== null && p.last_lng !== null) {
        locCard.style.display = 'flex';
        const lnk = document.getElementById('pLocLink');
        lnk.href = `https://maps.google.com/?q=${p.last_lat},${p.last_lng}`;
        lnk.textContent = `📍 ${p.last_lat.toFixed(5)}, ${p.last_lng.toFixed(5)} (${p.last_loc_time || ''}) — Haritada aç`;
      } else {
        locCard.style.display = 'none';
      }

      document.getElementById('pMediaGrid').innerHTML = p.media.length
        ? p.media.map(m => m.media_type === 'video'
            ? `<div class="p-media-item"><video src="/uploads/${encodeURIComponent(m.media)}" controls playsinline preload="metadata"></video></div>`
            : `<div class="p-media-item"><a href="/uploads/${encodeURIComponent(m.media)}" target="_blank"><img src="/uploads/${encodeURIComponent(m.media)}" loading="lazy" /></a></div>`
          ).join('')
        : `<div style="grid-column:1/-1;text-align:center;color:#7f91a4;padding:24px;font-size:13px;">Henüz paylaşılan medya yok.</div>`;

      document.getElementById('profilePage').style.display = 'flex';
    }
    function closeProfile() {
      document.getElementById('profilePage').style.display = 'none';
    }

    function openSettings() { document.getElementById('settingsOverlay').style.display = 'flex'; }
    async function togglePrivacy() {
      const hide = document.getElementById('hideStatusChk').checked;
      await fetch('/api/privacy', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({hide_status: hide})
      });
      currentUser.hide_status = hide;
      pingPresence();
    }

    async function toggleRecord() {
      const btn = document.getElementById('micBtn');
      if (mediaRecorder && mediaRecorder.state === 'recording') {
        mediaRecorder.stop();
        btn.classList.remove('recording');
        btn.textContent = '🎤';
        return;
      }
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
        alert('Tarayıcın ses kaydını desteklemiyor (HTTPS gerekir).');
        return;
      }
      try {
        const stream = await navigator.mediaDevices.getUserMedia({audio: true});
        audioChunks = [];
        mediaRecorder = new MediaRecorder(stream);
        mediaRecorder.ondataavailable = e => { if (e.data.size > 0) audioChunks.push(e.data); };
        mediaRecorder.onstop = async () => {
          stream.getTracks().forEach(t => t.stop());
          const mime = mediaRecorder.mimeType || 'audio/webm';
          const ext = mime.includes('mp4') ? 'm4a' : (mime.includes('ogg') ? 'ogg' : 'webm');
          const blob = new Blob(audioChunks, {type: mime});
          const fd = new FormData();
          fd.append('file', blob, `voice.${ext}`);
          if (replyTo) fd.append('reply', JSON.stringify(replyTo));
          const res = await fetch('/api/messages', {method: 'POST', body: fd});
          cancelExtra();
          if (res.ok) loadMsgs(true);
        };
        mediaRecorder.start();
        btn.classList.add('recording');
        btn.textContent = '⏹';
      } catch (e) { alert('Mikrofon izni verilmedi.'); }
    }

    function checkScroll() {
      const box = document.getElementById('messages');
      const diff = box.scrollHeight - box.scrollTop - box.clientHeight;
      document.getElementById('scrollBtn').style.display = diff > 140 ? 'flex' : 'none';
    }
    function scrollToBottom() {
      const box = document.getElementById('messages');
      box.scrollTop = box.scrollHeight;
    }

    function fileSelected() {
      const fi = document.getElementById('fileInput');
      if (fi.files.length > 0) {
        document.getElementById('fileLabel').classList.add('has-file');
        document.getElementById('extraText').textContent = 'Dosya: ' + fi.files[0].name;
        document.getElementById('extraBar').style.display = 'flex';
      }
    }

    function cancelExtra() {
      replyTo = null;
      editingId = null;
      document.getElementById('fileInput').value = '';
      document.getElementById('fileLabel').classList.remove('has-file');
      document.getElementById('extraBar').style.display = 'none';
      document.getElementById('msgInput').value = '';
    }

    function openMenu(id) {
      const m = msgsCache.find(x => x.id === id);
      if (!m) return;
      selectedMsg = m;
      const mine = m.user_id === currentUser.id;
      document.getElementById('ctxEdit').style.display = mine && !m.media ? 'flex' : 'none';
      document.getElementById('ctxDel').style.display = mine ? 'flex' : 'none';
      document.getElementById('ctxOverlay').style.display = 'flex';
    }
    function closeMenu() { document.getElementById('ctxOverlay').style.display = 'none'; }

    async function doReact(emoji) {
      if (!selectedMsg) return;
      closeMenu();
      await fetch(`/api/messages/${selectedMsg.id}/react`, {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({emoji})
      });
      loadMsgs(false);
    }
    function doReply() {
      if (!selectedMsg) return;
      closeMenu();
      editingId = null;
      const preview = selectedMsg.text || (selectedMsg.media_type === 'audio' ? '🎤 Sesli mesaj' : 'Medya');
      replyTo = {id: selectedMsg.id, username: selectedMsg.username, text: preview.slice(0, 80)};
      document.getElementById('extraText').textContent = 'Yanıtla → ' + replyTo.username + ': ' + replyTo.text;
      document.getElementById('extraBar').style.display = 'flex';
      document.getElementById('msgInput').focus();
    }
    function doEdit() {
      if (!selectedMsg) return;
      closeMenu();
      replyTo = null;
      editingId = selectedMsg.id;
      document.getElementById('extraText').textContent = 'Düzenleniyor: ' + (selectedMsg.text || '').slice(0, 60);
      document.getElementById('extraBar').style.display = 'flex';
      const inp = document.getElementById('msgInput');
      inp.value = selectedMsg.text || '';
      inp.focus();
    }
    async function doDelete() {
      if (!selectedMsg) return;
      closeMenu();
      if (!confirm('Bu mesajı silmek istediğine emin misin?')) return;
      await fetch(`/api/messages/${selectedMsg.id}`, {method: 'DELETE'});
      loadMsgs(false);
    }

    async function loadMsgs(forceBottom) {
      const res = await fetch('/api/messages');
      if (res.status === 401) { location.reload(); return; }
      if (!res.ok) return;
      const msgs = await res.json();
      const newHash = JSON.stringify(msgs);
      if (!forceBottom && newHash === lastHash) return;
      lastHash = newHash;
      msgsCache = msgs;

      const box = document.getElementById('messages');
      const atBottom = forceBottom || (box.scrollHeight - box.scrollTop - box.clientHeight < 140);

      let prevUser = null;
      box.innerHTML = msgs.map(m => {
        const mine = m.user_id === currentUser.id;
        const grouped = prevUser === m.user_id;
        prevUser = m.user_id;
        const col = userColor(m.username);
        const init = m.username[0].toUpperCase();
        const safeUser = esc(m.username).replace(/'/g, "\\'");

        const avHtml = !mine
          ? `<div class="avatar${grouped ? ' spacer' : ''}" style="background:${col}" onclick="event.stopPropagation();openProfile('${safeUser}')">${esc(init)}</div>`
          : '';
        const nameHtml = (!mine && !grouped)
          ? `<div class="sender" style="color:${col}" onclick="event.stopPropagation();openProfile('${safeUser}')">${esc(m.username)}</div>`
          : '';
        const repHtml = m.reply
          ? `<div class="reply-box"><strong>${esc(m.reply.username)}</strong>${esc(m.reply.text)}</div>`
          : '';

        let mediaHtml = '';
        if (m.media) {
          if (m.media_type === 'video') {
            mediaHtml = `<div class="media"><video src="/uploads/${encodeURIComponent(m.media)}" controls playsinline preload="metadata" onclick="event.stopPropagation()"></video></div>`;
          } else if (m.media_type === 'audio') {
            mediaHtml = `<div class="media"><audio src="/uploads/${encodeURIComponent(m.media)}" controls onclick="event.stopPropagation()"></audio></div>`;
          } else {
            mediaHtml = `<div class="media"><img src="/uploads/${encodeURIComponent(m.media)}" loading="lazy" /></div>`;
          }
        }

        const reacts = m.reactions || {};
        const reactKeys = Object.keys(reacts).filter(k => reacts[k].length > 0);
        const reactHtml = reactKeys.length
          ? `<div class="reactions">${reactKeys.map(em => {
              const isMe = reacts[em].includes(currentUser.username);
              return `<span class="react-pill${isMe ? ' me' : ''}" onclick="event.stopPropagation();selectedMsg=msgsCache.find(x=>x.id===${m.id});doReact('${em}')">${em} ${reacts[em].length}</span>`;
            }).join('')}</div>`
          : '';

        const editedTag = m.edited ? 'düzenlendi ' : '';
        return `
          <div class="msg-row${mine ? ' mine' : ''}${grouped ? ' grouped' : ''}">
            ${avHtml}
            <div class="bubble" onclick="openMenu(${m.id})">
              ${nameHtml}
              ${repHtml}
              ${mediaHtml}
              ${m.text ? `<span>${esc(m.text)}</span>` : ''}
              <span class="meta">${editedTag}${esc(m.time)}</span>
              ${reactHtml}
            </div>
          </div>`;
      }).join('');

      if (atBottom) scrollToBottom();
    }

    async function sendMsg(e) {
      e.preventDefault();
      const inp = document.getElementById('msgInput');
      const fi = document.getElementById('fileInput');
      const text = inp.value.trim();
      const file = fi.files[0];

      if (editingId) {
        if (!text) return;
        await fetch(`/api/messages/${editingId}`, {
          method: 'PUT',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({text})
        });
        cancelExtra();
        loadMsgs(false);
        return;
      }

      if (!text && !file) return;
      const fd = new FormData();
      if (text) fd.append('text', text);
      if (file) fd.append('file', file);
      if (replyTo) fd.append('reply', JSON.stringify(replyTo));

      inp.value = '';
      const res = await fetch('/api/messages', {method: 'POST', body: fd});
      cancelExtra();
      if (res.ok) loadMsgs(true);
      else alert('Gönderim başarısız (dosya türü/boyutu).');
    }

    function esc(s) {
      return String(s).replace(/[&<>"']/g, m => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[m]));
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
    if not session.get("user_id"):
        return jsonify({"error": "Yetkisiz"}), 401
    with get_db() as conn:
        u = conn.execute("SELECT hide_status FROM users WHERE id = ?", (session["user_id"],)).fetchone()
    return jsonify({
        "id": session["user_id"],
        "username": session["username"],
        "is_admin": is_admin(),
        "hide_status": bool(u["hide_status"]) if u else False,
    })


@app.route("/api/register", methods=["POST"])
def register():
    data = request.get_json(silent=True) or {}
    username = (data.get("username") or "").strip()[:24]
    password = data.get("password") or ""
    invite = (data.get("invite_code") or "").strip()

    if invite != INVITE_CODE:
        return jsonify({"error": "Davet kodu hatalı"}), 403
    if len(username) < 2 or len(password) < 3:
        return jsonify({"error": "Kullanıcı adı min 2, şifre min 3 karakter olmalı"}), 400
    now = datetime.now().isoformat()
    try:
        with get_db() as conn:
            cur = conn.execute(
                "INSERT INTO users (username, password_hash, last_seen, created_at) VALUES (?, ?, ?, ?)",
                (username, generate_password_hash(password), now, now),
            )
            uid = cur.lastrowid
            conn.commit()
    except sqlite3.IntegrityError:
        return jsonify({"error": "Bu kullanıcı adı zaten alınmış"}), 400
    session["user_id"] = uid
    session["username"] = username
    return jsonify({"id": uid, "username": username, "is_admin": is_admin(), "hide_status": False})


@app.route("/api/login", methods=["POST"])
def login():
    data = request.get_json(silent=True) or {}
    username = (data.get("username") or "").strip()
    password = data.get("password") or ""
    with get_db() as conn:
        user = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
        if not user or not check_password_hash(user["password_hash"], password):
            return jsonify({"error": "Kullanıcı adı veya şifre hatalı"}), 401
        conn.execute("UPDATE users SET last_seen = ? WHERE id = ?", (datetime.now().isoformat(), user["id"]))
        conn.commit()
    session["user_id"] = user["id"]
    session["username"] = user["username"]
    return jsonify({
        "id": user["id"],
        "username": user["username"],
        "is_admin": is_admin(),
        "hide_status": bool(user["hide_status"]),
    })


@app.route("/api/logout", methods=["POST"])
def logout():
    session.clear()
    return jsonify({"ok": True})


@app.route("/api/ping", methods=["POST"])
def ping():
    if not session.get("user_id"):
        return jsonify({"ok": False}), 401
    with get_db() as conn:
        conn.execute("UPDATE users SET last_seen = ? WHERE id = ?", (datetime.now().isoformat(), session["user_id"]))
        conn.commit()
    return jsonify({"ok": True})


@app.route("/api/privacy", methods=["POST"])
def privacy():
    if not session.get("user_id"):
        return jsonify({"ok": False}), 401
    data = request.get_json(silent=True) or {}
    hide = 1 if data.get("hide_status") else 0
    with get_db() as conn:
        conn.execute("UPDATE users SET hide_status = ? WHERE id = ?", (hide, session["user_id"]))
        conn.commit()
    return jsonify({"ok": True})


@app.route("/api/users", methods=["GET"])
def users_list():
    if not session.get("user_id"):
        return jsonify({"error": "Yetkisiz"}), 401
    admin = is_admin()
    with get_db() as conn:
        rows = conn.execute("SELECT username, last_seen, hide_status FROM users ORDER BY username ASC").fetchall()
    return jsonify([
        {
            "username": r["username"],
            "status": format_status(r["last_seen"], bool(r["hide_status"]), admin),
        }
        for r in rows
    ])


@app.route("/api/profile/<username>", methods=["GET"])
def profile(username):
    if not session.get("user_id"):
        return jsonify({"error": "Yetkisiz"}), 401
    admin = is_admin()
    with get_db() as conn:
        u = conn.execute(
            "SELECT username, last_seen, hide_status, last_lat, last_lng, last_loc_time FROM users WHERE username = ?",
            (username,),
        ).fetchone()
        if not u:
            return jsonify({"error": "Kullanıcı bulunamadı"}), 404
        media_rows = conn.execute(
            "SELECT media, media_type FROM messages WHERE username = ? AND media IS NOT NULL AND media_type IN ('image','video') ORDER BY id DESC",
            (username,),
        ).fetchall()
    return jsonify({
        "username": u["username"],
        "status": format_status(u["last_seen"], bool(u["hide_status"]), admin),
        "hide_status": bool(u["hide_status"]) if admin else False,
        "last_lat": u["last_lat"] if admin else None,
        "last_lng": u["last_lng"] if admin else None,
        "last_loc_time": u["last_loc_time"] if admin else None,
        "media": [{"media": r["media"], "media_type": r["media_type"]} for r in media_rows],
    })


@app.route("/api/location", methods=["POST"])
def save_location():
    if not session.get("user_id"):
        return jsonify({"error": "Yetkisiz"}), 401
    data = request.get_json(silent=True) or {}
    try:
        lat = float(data["lat"])
        lng = float(data["lng"])
    except (KeyError, ValueError, TypeError):
        return jsonify({"error": "Geçersiz konum"}), 400
    now_str = datetime.now().strftime("%H:%M")
    with get_db() as conn:
        conn.execute(
            "UPDATE users SET last_lat = ?, last_lng = ?, last_loc_time = ? WHERE id = ?",
            (lat, lng, now_str, session["user_id"]),
        )
        conn.commit()
    return jsonify({"ok": True})


@app.route("/uploads/<path:filename>")
def uploaded_file(filename):
    if not session.get("user_id"):
        return jsonify({"error": "Yetkisiz"}), 401
    return send_from_directory(UPLOAD_DIR, filename)


@app.route("/api/messages", methods=["GET", "POST"])
def messages():
    if not session.get("user_id"):
        return jsonify({"error": "Yetkisiz"}), 401
    if request.method == "GET":
        with get_db() as conn:
            rows = conn.execute("SELECT * FROM messages ORDER BY id ASC").fetchall()
        return jsonify([
            {
                "id": r["id"],
                "user_id": r["user_id"],
                "username": r["username"],
                "text": r["text"],
                "media": r["media"],
                "media_type": r["media_type"],
                "reply": json.loads(r["reply_json"]) if r["reply_json"] else None,
                "reactions": json.loads(r["reactions_json"] or "{}"),
                "edited": bool(r["edited"]),
                "time": r["created_at"],
            }
            for r in rows
        ])

    text = (request.form.get("text") or "").strip()
    file = request.files.get("file")
    reply_raw = request.form.get("reply")
    media_filename = None
    media_type = None

    if file and file.filename:
        ext = file.filename.rsplit(".", 1)[-1].lower() if "." in file.filename else ""
        if ext not in ALLOWED_EXT:
            return jsonify({"error": "Desteklenmeyen dosya türü"}), 400
        os.makedirs(UPLOAD_DIR, exist_ok=True)
        media_filename = f"{uuid.uuid4().hex}.{ext}"
        file.save(os.path.join(UPLOAD_DIR, media_filename))
        if ext in {"mp4", "mov", "webm"} and not file.filename.startswith("voice."):
            media_type = "video"
        elif ext in {"ogg", "mp3", "m4a", "wav"} or file.filename.startswith("voice."):
            media_type = "audio"
        else:
            media_type = "image"

    if text or media_filename:
        with get_db() as conn:
            conn.execute(
                """
                INSERT INTO messages (user_id, username, text, media, media_type, reply_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    session["user_id"],
                    session["username"],
                    text,
                    media_filename,
                    media_type,
                    reply_raw if reply_raw else None,
                    datetime.now().strftime("%H:%M"),
                ),
            )
            conn.commit()
    return jsonify({"ok": True})


@app.route("/api/messages/<int:msg_id>", methods=["PUT", "DELETE"])
def modify_message(msg_id):
    if not session.get("user_id"):
        return jsonify({"error": "Yetkisiz"}), 401
    with get_db() as conn:
        row = conn.execute("SELECT * FROM messages WHERE id = ?", (msg_id,)).fetchone()
        if not row:
            return jsonify({"error": "Mesaj bulunamadı"}), 404
        if row["user_id"] != session["user_id"]:
            return jsonify({"error": "Sadece kendi mesajını değiştirebilirsin"}), 403

        if request.method == "PUT":
            data = request.get_json(silent=True) or {}
            text = (data.get("text") or "").strip()
            if not text:
                return jsonify({"error": "Boş mesaj olamaz"}), 400
            conn.execute("UPDATE messages SET text = ?, edited = 1 WHERE id = ?", (text, msg_id))
            conn.commit()
            return jsonify({"ok": True})

        if row["media"]:
            path = os.path.join(UPLOAD_DIR, row["media"])
            if os.path.exists(path):
                try:
                    os.remove(path)
                except OSError:
                    pass
        conn.execute("DELETE FROM messages WHERE id = ?", (msg_id,))
        conn.commit()
    return jsonify({"ok": True})


@app.route("/api/messages/<int:msg_id>/react", methods=["POST"])
def react_message(msg_id):
    if not session.get("user_id"):
        return jsonify({"error": "Yetkisiz"}), 401
    data = request.get_json(silent=True) or {}
    emoji = (data.get("emoji") or "").strip()[:8]
    if not emoji:
        return jsonify({"error": "Emoji gerekli"}), 400
    uname = session["username"]
    with get_db() as conn:
        row = conn.execute("SELECT reactions_json FROM messages WHERE id = ?", (msg_id,)).fetchone()
        if not row:
            return jsonify({"error": "Mesaj bulunamadı"}), 404
        reacts = json.loads(row["reactions_json"] or "{}")
        users = reacts.get(emoji, [])
        if uname in users:
            users.remove(uname)
        else:
            users.append(uname)
        reacts[emoji] = users
        conn.execute(
            "UPDATE messages SET reactions_json = ? WHERE id = ?",
            (json.dumps(reacts, ensure_ascii=False), msg_id),
        )
        conn.commit()
    return jsonify({"ok": True})


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False)
