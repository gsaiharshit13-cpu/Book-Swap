#!/usr/bin/env python3
"""
BookSwap App - Second-hand Book Exchange (web app)  [v2 - redesigned UI]
Python Hackathon A.Y. 2026-27

Run:   python bookswap_app.py
Open:  http://127.0.0.1:8000   (it opens automatically)

Pure standard library: http.server backend + a single-page colorful frontend.
Data is stored in bookswap_data.json next to this file.

Demo accounts
    seller / seller123   (senior - lists and sells books)
    buyer  / buyer123    (junior - searches and buys books)
"""

import hashlib
import json
import os
import re
import secrets
import threading
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

HOST, PORT = "127.0.0.1", 8000
DATA_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bookswap_data.json")
SALT = "bookswap-2026"
LOCK = threading.Lock()
SESSIONS = {}  # token -> username


# --------------------------------------------------------------------------- #
#  Storage (JSON)
# --------------------------------------------------------------------------- #
def hash_pw(pw):
    return hashlib.sha256((SALT + pw).encode()).hexdigest()


def default_data():
    now = datetime.now().isoformat(timespec="seconds")
    seeds = [
        ("Introduction to Algorithms", "Data Structures", 3, 450, 900),
        ("Engineering Mathematics", "Mathematics", 1, 250, 600),
        ("Database System Concepts", "DBMS", 5, 400, 850),
        ("Operating System Concepts", "Operating Systems", 4, 380, 800),
        ("Computer Networks", "Networks", 5, 350, 700),
        ("Python Crash Course", "Python", 2, 300, 650),
    ]
    books = [{
        "id": i, "title": t, "subject": s, "semester": sem, "price": p,
        "original_price": o, "seller": "seller", "status": "available",
        "reserved_by": None, "listed_on": now, "info": None,
        "contact": "College library, after 4 PM",
    } for i, (t, s, sem, p, o) in enumerate(seeds, start=1)]
    return {
        "users": {
            "seller": {"password": hash_pw("seller123"), "role": "seller",
                       "name": "Sam Senior", "karma": 0},
            "buyer": {"password": hash_pw("buyer123"), "role": "buyer",
                      "name": "Jia Junior", "karma": 0},
        },
        "books": books,
        "demand": {"Data Structures": 4, "DBMS": 3, "Python": 2, "Mathematics": 5,
                   "Physics": 6, "Chemistry": 3},
        "transactions": [],
    }


def load():
    if not os.path.exists(DATA_FILE):
        d = default_data()
        save(d)
        return d
    with open(DATA_FILE, "r", encoding="utf-8") as f:
        d = json.load(f)
    if "transactions" not in d:          # older data file: rebuild from current book states
        d["transactions"] = []
        for b in d["books"]:
            if b["status"] in ("reserved", "sold") and b.get("reserved_by"):
                log_tx(d, b, b["reserved_by"], "reserved", b["reserved_by"], b.get("listed_on"))
            if b["status"] == "sold":
                log_tx(d, b, b.get("reserved_by"), "sold", b["seller"], b.get("listed_on"))
        save(d)
    return d


def save(d):
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=2, ensure_ascii=False)


def log_tx(d, book, buyer, event, by, when=None):
    """Record one step of a buyer <-> seller transaction."""
    d.setdefault("transactions", []).append({
        "id": len(d["transactions"]) + 1, "book_id": book["id"], "title": book["title"],
        "seller": book["seller"], "buyer": buyer, "price": book["price"],
        "event": event, "by": by,
        "time": when or datetime.now().isoformat(timespec="seconds"),
    })


def bump_demand(d, subject, amount=1):
    key = next((k for k in d["demand"] if k.lower() == subject.lower()), subject)
    d["demand"][key] = d["demand"].get(key, 0) + amount


def clean_info(info):
    """Keep only the Open Library fields we expect, as plain strings/ints."""
    if not isinstance(info, dict):
        return None
    out = {}
    for k in ("authors", "publisher", "cover_url", "link"):
        v = info.get(k)
        out[k] = v[:300] if isinstance(v, str) else None
    for k in ("year", "pages"):
        v = info.get(k)
        out[k] = v if isinstance(v, int) else None
    return out


def public_user(name, u):
    return {"username": name, "name": u["name"], "role": u["role"], "karma": u["karma"]}


# --------------------------------------------------------------------------- #
#  HTTP handler
# --------------------------------------------------------------------------- #
class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    # helpers
    def send_json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def err(self, msg, code=400):
        self.send_json({"error": msg}, code)

    def body(self):
        try:
            n = int(self.headers.get("Content-Length", 0))
            return json.loads(self.rfile.read(n) or b"{}")
        except Exception:
            return {}

    def user(self):
        return SESSIONS.get(self.headers.get("X-Token", ""))

    # routes
    def do_GET(self):
        url = urlparse(self.path)
        if url.path == "/":
            page = PAGE.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(page)))
            self.end_headers()
            self.wfile.write(page)
            return
        self.route("GET", url.path, parse_qs(url.query))

    def do_POST(self):
        self.route("POST", urlparse(self.path).path, {})

    def route(self, method, path, q):
        with LOCK:
            try:
                self.handle_api(method, path, q)
            except Exception as e:  # never crash the server
                self.err(f"Server error: {e}", 500)

    def handle_api(self, method, path, q):
        d = load()

        if method == "POST" and path == "/api/login":
            b = self.body()
            u = d["users"].get(str(b.get("username", "")).strip())
            if not u or u["password"] != hash_pw(str(b.get("password", ""))):
                return self.err("Wrong username or password", 401)
            token = secrets.token_hex(16)
            SESSIONS[token] = b["username"].strip()
            return self.send_json({"token": token, "user": public_user(SESSIONS[token], u)})

        if method == "POST" and path == "/api/register":
            b = self.body()
            name = str(b.get("name", "")).strip()[:40]
            username = str(b.get("username", "")).strip()
            password, role = str(b.get("password", "")), b.get("role")
            if not name:
                return self.err("Please enter your name")
            if not re.fullmatch(r"[A-Za-z0-9_]{3,20}", username):
                return self.err("Username: 3-20 letters, numbers or _ only")
            if len(password) < 6:
                return self.err("Password must be at least 6 characters")
            if role not in ("buyer", "seller"):
                return self.err("Choose buyer or seller")
            if any(k.lower() == username.lower() for k in d["users"]):
                return self.err("That username is already taken")
            d["users"][username] = {"password": hash_pw(password), "role": role,
                                    "name": name, "karma": 0}
            save(d)
            token = secrets.token_hex(16)
            SESSIONS[token] = username
            return self.send_json({"token": token, "user": public_user(username, d["users"][username])})

        if method == "GET" and path == "/api/stats":
            books = d["books"]
            sold = [b for b in books if b["status"] == "sold"]
            avail = [b for b in books if b["status"] == "available"]
            saved = sum(max(0, (b.get("original_price") or 0) - b["price"]) for b in sold)
            potential = sum(max(0, (b.get("original_price") or 0) - b["price"]) for b in avail)
            reused = len(sold) + sum(1 for b in books if b["status"] == "reserved")
            return self.send_json({
                "listed": len(books), "available": len(avail), "sold": len(sold),
                "saved": saved, "potential": potential, "users": len(d["users"]),
                "reused": reused,
                # rough estimates: one textbook ~ 1.1 kg paper, ~2.5 kg CO2, 1 tree ~ 40 textbooks
                "paper_kg": round(reused * 1.1, 1), "co2_kg": round(reused * 2.5, 1),
                "trees": round(reused / 40, 2),
                "subjects": len({b["subject"].lower() for b in books}),
            })

        me = self.user()
        if not me or me not in d["users"]:
            return self.err("Please log in", 401)
        role = d["users"][me]["role"]

        if method == "GET" and path == "/api/me":
            return self.send_json(public_user(me, d["users"][me]))

        if method == "GET" and path == "/api/books":
            books = d["books"]
            subject = (q.get("subject", [""])[0]).strip().lower()
            sem = q.get("semester", [""])[0]
            if subject:
                books = [b for b in books if subject in b["subject"].lower()
                         or subject in b["title"].lower()]
                if q.get("track", [""])[0] == "1":
                    hit = next((b["subject"] for b in books), subject.title())
                    bump_demand(d, hit)
                    save(d)
            if sem.isdigit():
                books = [b for b in books if b["semester"] == int(sem)]
            books = sorted(books, key=lambda b: (b["status"] != "available", b["price"]))
            out = []
            for b in books:
                c = dict(b)
                if me not in (b["seller"], b.get("reserved_by")):
                    c.pop("contact", None)       # only seller + purchasing buyer may see it
                out.append(c)
            return self.send_json(out)

        if method == "GET" and path == "/api/report":
            supply = {}
            for b in d["books"]:
                if b["status"] == "available":
                    k = b["subject"].lower()
                    supply[k] = supply.get(k, 0) + 1
            rows = [{"subject": s, "demand": n, "supply": supply.get(s.lower(), 0)}
                    for s, n in sorted(d["demand"].items(), key=lambda kv: -kv[1])]
            return self.send_json(rows[:10])

        if method == "GET" and path == "/api/transactions":
            def nm(u):
                return d["users"][u]["name"] if u in d["users"] else (u or "-")
            mine = [t for t in d["transactions"] if me in (t["seller"], t["buyer"])]
            items = [dict(t, seller_name=nm(t["seller"]), buyer_name=nm(t["buyer"]), by_name=nm(t["by"]))
                     for t in reversed(mine)]
            sold = [t for t in mine if t["event"] == "sold"]
            pending = sum(1 for b in d["books"] if b["status"] == "reserved"
                          and me in (b["seller"], b["reserved_by"]))
            return self.send_json({"items": items, "completed": len(sold),
                                   "value": sum(t["price"] for t in sold), "pending": pending})

        if path == "/api/wishlist":
            wl = d["users"][me].setdefault("wishlist", [])
            if method == "POST":
                b = self.body()
                subj = str(b.get("subject", "")).strip()[:60]
                if not subj:
                    return self.err("Type a subject first")
                if b.get("remove"):
                    wl[:] = [w for w in wl if w.lower() != subj.lower()]
                elif not any(w.lower() == subj.lower() for w in wl):
                    if len(wl) >= 12:
                        return self.err("Wishlist is full (12 subjects max)")
                    wl.append(subj)
                    bump_demand(d, subj, 2)
                save(d)
            matches = []
            for w in wl:
                n = sum(1 for bk in d["books"] if bk["status"] == "available"
                        and (w.lower() in bk["subject"].lower() or w.lower() in bk["title"].lower()))
                matches.append({"subject": w, "count": n})
            return self.send_json({"items": matches})

        if method == "GET" and path == "/api/leaderboard":
            users = sorted((public_user(n, u) for n, u in d["users"].items()),
                           key=lambda x: -x["karma"])
            for u in users:
                u["listed"] = sum(1 for b in d["books"] if b["seller"] == u["username"])
                u["sold"] = sum(1 for b in d["books"] if b["seller"] == u["username"] and b["status"] == "sold")
                u["bought"] = sum(1 for b in d["books"] if b.get("reserved_by") == u["username"])
            saved = sum(max(0, (b.get("original_price") or 0) - b["price"])
                        for b in d["books"] if b["status"] == "sold")
            return self.send_json({"users": users, "saved": saved,
                                   "sold": sum(1 for b in d["books"] if b["status"] == "sold")})

        if method == "POST" and path == "/api/books":
            if role != "seller":
                return self.err("Only sellers can list books", 403)
            b = self.body()
            title, subject = str(b.get("title", "")).strip(), str(b.get("subject", "")).strip()
            contact = str(b.get("contact", "")).strip()[:120]
            if not contact:
                return self.err("Please add a contact / meeting place for the buyer")
            try:
                sem, price = int(b.get("semester")), int(b.get("price"))
                orig = int(b.get("original_price") or 0)
            except (TypeError, ValueError):
                return self.err("Semester and price must be numbers")
            if not title or not subject or not 1 <= sem <= 8 or price < 0 or orig < 0:
                return self.err("Please fill title, subject, semester (1-8) and a valid price")
            new_id = max([x["id"] for x in d["books"]], default=0) + 1
            d["books"].append({
                "id": new_id, "title": title[:120], "subject": subject[:60], "semester": sem,
                "price": price, "original_price": orig, "seller": me, "status": "available",
                "reserved_by": None, "listed_on": datetime.now().isoformat(timespec="seconds"),
                "info": clean_info(b.get("info")), "contact": contact})
            d["users"][me]["karma"] += 10
            save(d)
            return self.send_json({"id": new_id, "karma": d["users"][me]["karma"]})

        # /api/books/<id>/<action>
        parts = path.strip("/").split("/")
        if method == "POST" and len(parts) == 4 and parts[:2] == ["api", "books"] and parts[2].isdigit():
            book = next((x for x in d["books"] if x["id"] == int(parts[2])), None)
            action = parts[3]
            if not book:
                return self.err("No such book", 404)

            if action == "info":
                book["info"] = clean_info(self.body())
                save(d)
                return self.send_json({"ok": True})

            if action == "reserve":
                if role != "buyer":
                    return self.err("Only buyers can buy books", 403)
                if book["status"] != "available":
                    return self.err("Sorry, that book is already " + ("purchased" if book["status"] == "reserved" else book["status"]))
                book["status"], book["reserved_by"] = "reserved", me
                log_tx(d, book, me, "reserved", me)
                bump_demand(d, book["subject"], 3)
                save(d)
                return self.send_json({"ok": True})

            if action == "cancel":
                if book["status"] != "reserved" or me not in (book["reserved_by"], book["seller"]):
                    return self.err("You can't cancel that purchase")
                log_tx(d, book, book["reserved_by"], "cancelled", me)
                book["status"], book["reserved_by"] = "available", None
                save(d)
                return self.send_json({"ok": True})

            if action == "sold":
                if book["seller"] != me:
                    return self.err("You can only mark your own books", 403)
                if book["status"] == "sold":
                    return self.err("Already sold")
                if book["status"] != "reserved":
                    return self.err("A buyer must click Buy before you can confirm the handover")
                book["status"] = "sold"
                d["users"][me]["karma"] += 25
                buyer = book["reserved_by"]
                log_tx(d, book, buyer, "sold", me)
                if buyer in d["users"]:
                    d["users"][buyer]["karma"] += 5
                save(d)
                return self.send_json({"ok": True})

        self.err("Not found", 404)


# --------------------------------------------------------------------------- #
#  Frontend (single page)
# --------------------------------------------------------------------------- #
PAGE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>BookSwap - Pass your textbooks forward</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Fraunces:opsz,wght@9..144,600;9..144,800&family=Inter:wght@400;500;600;700;800&display=swap" rel="stylesheet">
<style>
:root{
  --bg:#0a0f24;--ink:#f6f1e7;--mut:rgba(246,241,231,.66);
  --card:rgba(255,255,255,.055);--card2:rgba(255,255,255,.10);--line:rgba(255,255,255,.11);
  --gold:#f4b860;--amber:#ff8a4c;--teal:#4fd1c5;--violet:#9b8cff;--rose:#ff6b8b;
  --green:#5ee6a0;--red:#ff6b7a;--yellow:#f4b860;--cyan:#4fd1c5;
  --grad:linear-gradient(135deg,#f4b860,#ff8a4c);
  --shadow:0 24px 60px -24px rgba(0,0,0,.7);--field:rgba(255,255,255,.06);
  --serif:"Fraunces",Georgia,serif;--sans:"Inter","Segoe UI",system-ui,sans-serif;
}
body.light{
  --bg:#f6efe3;--ink:#1e1a2c;--mut:rgba(30,26,44,.6);
  --card:rgba(255,255,255,.6);--card2:rgba(255,255,255,.9);--line:rgba(30,26,44,.10);
  --shadow:0 24px 50px -28px rgba(90,60,20,.45);--field:rgba(255,255,255,.75);
}
*{box-sizing:border-box}
html{scroll-behavior:smooth}
body{margin:0;min-height:100vh;color:var(--ink);font-family:var(--sans);background:var(--bg);transition:background .6s,color .4s;overflow-x:hidden}
body::before{content:"";position:fixed;inset:0;z-index:0;pointer-events:none;
  background:radial-gradient(1100px 650px at 8% -10%,rgba(155,140,255,.30),transparent 60%),
             radial-gradient(900px 600px at 105% 105%,rgba(255,138,76,.26),transparent 60%),
             radial-gradient(700px 420px at 65% 35%,rgba(79,209,197,.10),transparent 65%),
             linear-gradient(170deg,#0a0f24 0%,#121837 55%,#1d1534 100%);transition:opacity .6s}
body.light::before{background:radial-gradient(1100px 650px at 8% -10%,rgba(155,140,255,.22),transparent 60%),
             radial-gradient(900px 600px at 105% 105%,rgba(255,138,76,.22),transparent 60%),
             linear-gradient(170deg,#fbf6ec,#f3e9d8)}
.grain{position:fixed;inset:0;z-index:0;pointer-events:none;opacity:.06;
  background-image:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='160' height='160'%3E%3Cfilter id='n'%3E%3CfeTurbulence baseFrequency='.9' numOctaves='3'/%3E%3C/filter%3E%3Crect width='100%25' height='100%25' filter='url(%23n)'/%3E%3C/svg%3E")}
canvas#bg{position:fixed;inset:0;z-index:0;pointer-events:none}
.blob{position:fixed;border-radius:50%;filter:blur(90px);opacity:.28;z-index:0;animation:float 22s ease-in-out infinite;pointer-events:none}
.b1{width:420px;height:420px;background:#9b8cff;top:-120px;left:-100px}
.b2{width:380px;height:380px;background:#ff8a4c;bottom:-120px;right:-80px;animation-delay:-7s}
.b3{width:300px;height:300px;background:#4fd1c5;top:45%;left:50%;animation-delay:-13s;opacity:.16}
@keyframes float{33%{transform:translate(60px,-40px) scale(1.12)}66%{transform:translate(-40px,30px) scale(.95)}}
#app{position:relative;z-index:1}
h1,h2,h3{margin:0;font-family:var(--serif);font-weight:800;letter-spacing:-.02em}
h2{font-size:1.7rem}
.logo{font-family:var(--serif);font-size:1.6rem;font-weight:800;display:flex;align-items:center;gap:10px}
.logo i{font-style:normal;width:40px;height:40px;border-radius:12px;display:grid;place-items:center;background:var(--grad);box-shadow:0 8px 24px -6px rgba(255,138,76,.6);font-size:1.2rem}
.logo span{background:linear-gradient(90deg,var(--gold),var(--amber));-webkit-background-clip:text;background-clip:text;color:transparent}
.glass{background:var(--card);border:1px solid var(--line);border-radius:22px;backdrop-filter:blur(18px) saturate(1.3);-webkit-backdrop-filter:blur(18px) saturate(1.3);box-shadow:var(--shadow)}
/* shell */
.shell{display:grid;grid-template-columns:260px 1fr;min-height:100vh}
.side{position:sticky;top:0;height:100vh;padding:24px 16px;display:flex;flex-direction:column;gap:18px;border-right:1px solid var(--line);background:color-mix(in srgb,var(--bg) 55%,transparent);backdrop-filter:blur(20px)}
.side nav{display:flex;flex-direction:column;gap:4px}
.side nav button{all:unset;cursor:pointer;display:flex;align-items:center;gap:12px;padding:11px 14px;border-radius:14px;font-weight:600;color:var(--mut);transition:.25s;position:relative}
.side nav button:hover{background:var(--card2);color:var(--ink);transform:translateX(3px)}
.side nav button.on{background:var(--card2);color:var(--ink);box-shadow:inset 3px 0 0 var(--gold)}
.side nav button b{margin-left:auto;font-size:.7rem;background:var(--grad);color:#2a1406;padding:2px 8px;border-radius:99px}
.side .ico{width:22px;text-align:center}
.me{display:flex;align-items:center;gap:10px;padding:12px}
.side-foot{margin-top:auto;display:grid;gap:10px}
main.content{padding:32px 36px 80px;max-width:1240px;width:100%;animation:fadeUp .5s both}
@keyframes fadeUp{from{opacity:0;transform:translateY(14px)}}
.avatar{width:40px;height:40px;border-radius:50%;display:grid;place-items:center;font-weight:800;background:var(--grad);color:#2a1406;flex:0 0 auto}
.pill{padding:3px 10px;border-radius:99px;font-size:.68rem;font-weight:800;letter-spacing:.6px}
.pill.seller{background:rgba(94,230,160,.18);color:var(--green);border:1px solid rgba(94,230,160,.35)}
.pill.buyer{background:rgba(79,209,197,.16);color:var(--teal);border:1px solid rgba(79,209,197,.35)}
.karma{background:var(--card2);padding:4px 10px;border-radius:99px;font-weight:700;font-size:.8rem;border:1px solid var(--line)}
/* buttons */
.btn{border:0;border-radius:14px;padding:11px 18px;font-weight:700;cursor:pointer;color:#22120a;transition:transform .2s,box-shadow .2s,filter .2s;font-size:.9rem;font-family:var(--sans);text-decoration:none;display:inline-flex;align-items:center;gap:6px;justify-content:center}
.btn:hover{transform:translateY(-2px);filter:brightness(1.07);box-shadow:0 12px 26px -10px rgba(0,0,0,.5)}
.btn:disabled{opacity:.5;cursor:not-allowed;transform:none}
.b-gold,.b-pink{background:var(--grad)}
.b-green{background:linear-gradient(135deg,#5ee6a0,#4fd1c5)}
.btn.b-cyan{background:linear-gradient(135deg,#9b8cff,#4fd1c5);color:#0d0b25}
.btn.b-ghost{background:var(--card2);color:var(--ink);border:1px solid var(--line)}
input,select{width:100%;padding:12px 14px;border-radius:14px;border:1px solid var(--line);background:var(--field);color:var(--ink);font-size:.95rem;outline:none;font-family:var(--sans);transition:.2s}
input::placeholder{color:var(--mut)}
select option{color:#222}
input:focus,select:focus{border-color:var(--gold);box-shadow:0 0 0 4px rgba(244,184,96,.15)}
label{font-size:.75rem;font-weight:700;color:var(--mut);display:block;margin:0 0 6px 3px;letter-spacing:.4px;text-transform:uppercase}
.head{display:flex;justify-content:space-between;align-items:flex-end;gap:16px;margin-bottom:22px;flex-wrap:wrap}
.eyebrow{font-size:.75rem;font-weight:800;letter-spacing:2px;text-transform:uppercase;color:var(--gold);margin-bottom:6px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(330px,1fr));gap:18px}
.filters{display:grid;grid-template-columns:2fr 1fr auto;gap:12px;padding:16px;margin-bottom:18px;align-items:end}
/* book card */
.book{display:flex;gap:16px;padding:16px;position:relative;overflow:hidden;transition:transform .35s cubic-bezier(.2,.9,.3,1),background .3s;animation:pop .5s both}
.book:hover{transform:translateY(-6px);background:var(--card2)}
.book:hover .cover{transform:rotateY(-14deg) translateX(4px)}
@keyframes pop{from{opacity:0;transform:translateY(18px) scale(.97)}}
.cover{flex:0 0 96px;height:140px;border-radius:4px 12px 12px 4px;display:grid;place-items:center;text-align:center;transition:transform .5s;transform-origin:left;
  font-family:var(--serif);font-weight:800;font-size:.8rem;padding:8px;color:#fff;box-shadow:-6px 8px 18px rgba(0,0,0,.45),inset 6px 0 0 rgba(0,0,0,.25);overflow:hidden;line-height:1.15;position:relative}
.cover img{width:100%;height:100%;object-fit:cover;position:absolute;inset:0}
.cover.has{padding:0}
.bk-info{flex:1;min-width:0;display:flex;flex-direction:column;gap:6px}
.bk-title{font-family:var(--serif);font-weight:800;font-size:1.08rem;line-height:1.2}
.meta{font-size:.8rem;color:var(--mut)}
.chip{display:inline-block;padding:3px 9px;border-radius:99px;font-size:.66rem;font-weight:800;margin-right:6px;letter-spacing:.5px}
.st-available{background:rgba(94,230,160,.18);color:var(--green)}.st-reserved{background:rgba(244,184,96,.2);color:var(--gold)}.st-sold{background:rgba(255,107,122,.18);color:var(--red)}
.wish-chip{background:rgba(155,140,255,.2);color:var(--violet)}
.price{font-family:var(--serif);font-size:1.45rem;font-weight:800}
.old{text-decoration:line-through;color:var(--mut);font-size:.85rem;margin-left:8px}
.savebar{height:6px;border-radius:99px;background:var(--card2);overflow:hidden}
.savebar i{display:block;height:100%;background:var(--grad);border-radius:99px;animation:grow 1.2s cubic-bezier(.2,.9,.3,1) both}
@keyframes grow{from{width:0!important}}
.save-txt{font-size:.72rem;font-weight:700;color:var(--gold)}
.steps{display:flex;gap:4px;font-size:.62rem;font-weight:700;color:var(--mut);margin-top:2px}
.steps span{flex:1;padding-top:6px;border-top:3px solid var(--line);text-align:center}
.steps span.done{border-color:var(--teal);color:var(--ink)}
.actions{margin-top:auto;display:flex;gap:8px;flex-wrap:wrap;padding-top:6px}
.actions .btn{padding:8px 14px;font-size:.82rem}
.sold-ribbon{position:absolute;top:18px;right:-36px;transform:rotate(38deg);background:var(--red);color:#fff;font-weight:900;padding:3px 42px;font-size:.7rem;letter-spacing:2px}
.panel{padding:24px;margin-bottom:18px}
.form{display:grid;grid-template-columns:repeat(2,1fr);gap:14px;margin-top:16px}.form .full{grid-column:1/-1}
.preview{display:flex;gap:14px;align-items:center;margin-top:14px;padding:14px;border-radius:16px;background:var(--card2);border:1px solid var(--line)}
/* report */
.bar-row{display:grid;grid-template-columns:160px 1fr 130px;gap:14px;align-items:center;margin:14px 0}
.bar-track{height:28px;background:var(--card2);border-radius:99px;overflow:hidden}
.bar{height:100%;width:0;border-radius:99px;transition:width 1.3s cubic-bezier(.2,.9,.3,1);display:flex;align-items:center;justify-content:flex-end;padding-right:12px;font-weight:800;font-size:.8rem;color:#1a0f2e}
.sig{font-size:.68rem;font-weight:800;padding:5px 8px;border-radius:12px;text-align:center}
.sig.hot{background:rgba(255,107,122,.2);color:var(--red)}.sig.high{background:rgba(244,184,96,.2);color:var(--gold)}.sig.ok{background:rgba(94,230,160,.18);color:var(--green)}
.lb{display:flex;align-items:center;gap:14px;padding:14px 18px;margin-bottom:10px;transition:.25s}
.lb:hover{transform:translateX(4px)}
.medal{font-size:1.6rem;min-width:34px;text-align:center}
/* stats */
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:14px;margin-bottom:18px}
.stat{padding:20px;position:relative;overflow:hidden}
.stat b{display:block;font-family:var(--serif);font-size:2.2rem;line-height:1.1;margin:6px 0 2px}
.stat .lbl{font-size:.78rem;color:var(--mut);font-weight:600}
.stat .ic{position:absolute;right:14px;top:12px;font-size:1.6rem;opacity:.85}
.stat::after{content:"";position:absolute;inset:auto -30% -60% auto;width:140px;height:140px;border-radius:50%;background:var(--grad);opacity:.12;filter:blur(10px)}
/* home hero */
.hero{padding:40px;margin-bottom:20px;position:relative;overflow:hidden;display:grid;grid-template-columns:1.4fr 1fr;gap:24px;align-items:center}
.hero h1{font-size:clamp(2rem,4vw,3.3rem);line-height:1.05}
.hero h1 em{font-style:italic;background:var(--grad);-webkit-background-clip:text;background-clip:text;color:transparent}
.hero p{color:var(--mut);font-size:1.05rem;max-width:520px;line-height:1.6}
.stack{position:relative;height:220px}
.stack div{position:absolute;width:120px;height:170px;border-radius:4px 14px 14px 4px;box-shadow:-8px 14px 30px rgba(0,0,0,.45),inset 8px 0 0 rgba(0,0,0,.25);display:grid;place-items:center;font-family:var(--serif);font-weight:800;color:#fff;text-align:center;padding:10px;font-size:.85rem;animation:bob 6s ease-in-out infinite}
@keyframes bob{50%{transform:translateY(-12px) rotate(var(--r))}}
.how{display:grid;grid-template-columns:repeat(4,1fr);gap:14px;margin-bottom:20px}
.how .glass{padding:20px;position:relative}
.how .n{font-family:var(--serif);font-size:2.4rem;font-weight:800;color:var(--gold);opacity:.35;position:absolute;right:16px;top:8px}
.how h3{font-size:1.1rem;margin:10px 0 4px}
.eco{padding:24px;display:grid;grid-template-columns:auto 1fr;gap:22px;align-items:center;margin-bottom:20px;background:linear-gradient(135deg,rgba(94,230,160,.12),rgba(79,209,197,.06));border-color:rgba(94,230,160,.25)}
.eco .tree{font-size:3.4rem;animation:bob 5s ease-in-out infinite;--r:3deg}
.eco-nums{display:flex;gap:28px;flex-wrap:wrap;margin-top:10px}
.eco-nums b{font-family:var(--serif);font-size:1.7rem;color:var(--green);display:block}
/* podium */
.podium{display:grid;grid-template-columns:1fr 1fr 1fr;gap:14px;align-items:end;margin-bottom:20px}
.pod{padding:20px 14px;text-align:center;display:flex;flex-direction:column;align-items:center;gap:6px}
.pod .avatar{width:58px;height:58px;font-size:1.4rem}
.pod .base{width:100%;border-radius:14px 14px 4px 4px;margin-top:10px;display:grid;place-items:center;font-family:var(--serif);font-size:2rem;font-weight:800;color:#22120a}
.p1 .base{height:120px;background:var(--grad)}.p2 .base{height:84px;background:linear-gradient(135deg,#d9dce8,#9aa3c0)}.p3 .base{height:62px;background:linear-gradient(135deg,#e3a877,#a8653a)}
.badge{font-size:.66rem;font-weight:800;padding:3px 8px;border-radius:99px;background:rgba(155,140,255,.18);color:var(--violet);margin:2px}
.wish{padding:16px 18px;margin-bottom:18px;display:flex;gap:12px;align-items:center;flex-wrap:wrap}
.wish form{display:flex;gap:8px;flex:1;min-width:260px}
.wtag{display:inline-flex;align-items:center;gap:6px;padding:6px 10px;border-radius:99px;background:var(--card2);border:1px solid var(--line);font-size:.8rem;font-weight:600}
.wtag b{background:var(--grad);color:#22120a;border-radius:99px;padding:0 7px;font-size:.7rem}
.wtag button{all:unset;cursor:pointer;opacity:.6}.wtag button:hover{opacity:1}
/* login */
.auth{min-height:100vh;display:grid;grid-template-columns:1.2fr 1fr;gap:40px;align-items:center;max-width:1180px;margin:0 auto;padding:40px 28px}
.auth h1{font-size:clamp(2.4rem,5vw,4.2rem);line-height:1.02;margin:22px 0 16px}
.auth h1 em{font-style:italic;background:var(--grad);-webkit-background-clip:text;background-clip:text;color:transparent}
.auth .lead{color:var(--mut);font-size:1.1rem;line-height:1.6;max-width:520px}
.feat{display:flex;gap:10px;flex-wrap:wrap;margin-top:24px}
.feat span{padding:8px 14px;border-radius:99px;background:var(--card);border:1px solid var(--line);font-size:.85rem;font-weight:600;backdrop-filter:blur(10px)}
.mini-stats{display:flex;gap:30px;margin-top:30px}
.mini-stats b{font-family:var(--serif);font-size:2rem;display:block;color:var(--gold)}
.login{padding:32px}
.quick{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin:18px 0}
.quick button{padding:14px 8px;flex-direction:column}
.divider{display:flex;align-items:center;gap:10px;color:var(--mut);font-size:.75rem;margin:6px 0 14px}.divider::before,.divider::after{content:"";flex:1;height:1px;background:var(--line)}
#toast{position:fixed;left:50%;bottom:28px;transform:translate(-50%,140px);background:var(--ink);color:var(--bg);padding:13px 24px;border-radius:16px;font-weight:700;z-index:50;transition:.4s cubic-bezier(.2,.9,.3,1.3);box-shadow:0 14px 40px rgba(0,0,0,.4)}
#toast.show{transform:translate(-50%,0)}#toast.bad{background:var(--red);color:#fff}
canvas#fx{position:fixed;inset:0;pointer-events:none;z-index:60}
.empty{text-align:center;padding:48px;color:var(--mut);font-size:1.05rem}
.empty .big{font-size:3rem;display:block;margin-bottom:8px}
@media(max-width:980px){.hero,.auth{grid-template-columns:1fr}.stack{display:none}.how{grid-template-columns:1fr 1fr}}
@media(max-width:800px){.shell{grid-template-columns:1fr}.side{position:sticky;height:auto;flex-direction:row;flex-wrap:wrap;align-items:center;padding:12px;z-index:5;border-right:0;border-bottom:1px solid var(--line)}
  .side nav{flex-direction:row;overflow-x:auto;width:100%;order:3}.side nav button{white-space:nowrap}.side nav button:hover{transform:none}
  .side-foot{margin:0 0 0 auto;display:flex}.side-foot .me{display:none}main.content{padding:20px 14px 70px}
  .filters,.form,.podium{grid-template-columns:1fr}.how{grid-template-columns:1fr}.bar-row{grid-template-columns:100px 1fr}.bar-row .sig{grid-column:1/-1}.hero{padding:26px}}

</style>
</head>
<body>
<div class="blob b1"></div><div class="blob b2"></div><div class="blob b3"></div>
<canvas id="bg"></canvas>
<div class="grain"></div>
<canvas id="fx"></canvas>
<div id="app"></div>
<div id="toast"></div>

<script>
const $ = (s, r=document) => r.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const S = { token: localStorage.getItem("bs_token"), user: null, tab: "home", books: [], stats: null, wish: [], theme: localStorage.getItem("bs_theme") || "dark", filters: {q:"", sem:""}, formInfo: null, signup: false };
const infoCache = {};   // title -> info|null (Open Library)

/* ---------- API ---------- */
async function api(path, method="GET", body) {
  const r = await fetch(path, { method, headers: { "Content-Type":"application/json", "X-Token": S.token || "" },
    body: body ? JSON.stringify(body) : undefined });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) { if (r.status === 401 && S.token) logout(true); throw new Error(data.error || "Something went wrong"); }
  return data;
}
function toast(msg, bad=false) {
  const t = $("#toast"); t.textContent = msg; t.className = "show" + (bad ? " bad" : "");
  clearTimeout(toast.t); toast.t = setTimeout(() => t.className = "", 2600);
}

/* ---------- Colors + covers ---------- */
function hue(str){ let h=0; for (const c of str) h=(h*31+c.charCodeAt(0))%360; return h; }
function spine(b){ const h=hue(b.subject); return `linear-gradient(145deg,hsl(${h} 85% 58%),hsl(${(h+50)%360} 80% 42%))`; }
function coverHTML(b){
  const i = b.info;
  if (i && i.cover_url) return `<div class="cover has" style="background:${spine(b)}"><img loading="lazy" src="${esc(i.cover_url)}" alt="" onerror="this.remove();this.parentNode.classList.remove('has')"></div>`;
  return `<div class="cover" style="background:${spine(b)}">${esc(b.title)}</div>`;
}

/* ---------- Open Library (level-up) ---------- */
async function openLibrary(title) {
  const key = title.trim().toLowerCase();
  if (key in infoCache) return infoCache[key];
  try {
    const u = "https://openlibrary.org/search.json?limit=1&fields=title,author_name,first_publish_year,cover_i,number_of_pages_median,publisher,key&title=" + encodeURIComponent(title);
    const ctl = new AbortController(); setTimeout(() => ctl.abort(), 7000);
    const r = await fetch(u, { signal: ctl.signal }); const d = (await r.json()).docs?.[0];
    if (!d) return infoCache[key] = null;
    return infoCache[key] = {
      authors: (d.author_name || []).slice(0,3).join(", ") || "Unknown",
      year: d.first_publish_year || null, pages: d.number_of_pages_median || null,
      publisher: (d.publisher || [null])[0],
      cover_url: d.cover_i ? `https://covers.openlibrary.org/b/id/${d.cover_i}-M.jpg` : null,
      link: d.key ? "https://openlibrary.org" + d.key : null };
  } catch { return null; }   // offline: don't cache, try again later
}
async function enrichMissing() {   // lazily fetch + save covers for books without details
  for (const b of S.books.filter(b => !b.info).slice(0, 8)) {
    const info = await openLibrary(b.title);
    if (info) { b.info = info; api(`/api/books/${b.id}/info`, "POST", info).catch(()=>{}); if (S.tab==="browse"||S.tab==="mine") render(true); }
  }
}

/* ---------- Confetti ---------- */
function confetti(n=140){
  const cv=$("#fx"), x=cv.getContext("2d"); cv.width=innerWidth; cv.height=innerHeight;
  const cols=["#ffd23f","#3ee08f","#4cd7ff","#ff9ae1","#ff5d6c","#fff"];
  const ps=Array.from({length:n},()=>({x:innerWidth/2,y:innerHeight*0.6,vx:(Math.random()-.5)*16,vy:-Math.random()*16-4,s:5+Math.random()*7,c:cols[Math.random()*cols.length|0],r:Math.random()*6,vr:(Math.random()-.5)*.4}));
  let f=0;(function tick(){x.clearRect(0,0,cv.width,cv.height);
    ps.forEach(p=>{p.vy+=.45;p.x+=p.vx;p.y+=p.vy;p.r+=p.vr;x.save();x.translate(p.x,p.y);x.rotate(p.r);x.fillStyle=p.c;x.fillRect(-p.s/2,-p.s/2,p.s,p.s*.6);x.restore();});
    if(++f<110)requestAnimationFrame(tick);else x.clearRect(0,0,cv.width,cv.height);})();
}

/* ---------- Auth ---------- */
async function login(u, p) {
  try {
    const r = await api("/api/login", "POST", { username: u, password: p });
    S.token = r.token; S.user = r.user; localStorage.setItem("bs_token", r.token);
    S.tab = "home"; toast(`Welcome, ${r.user.name}!`); confetti(80); await boot();
  } catch (e) { toast(e.message, true); }
}
async function register(f) {
  const r = await api("/api/register", "POST", f);
  S.token = r.token; S.user = r.user; localStorage.setItem("bs_token", r.token);
  S.tab = "home"; S.signup = false; toast(`Welcome, ${r.user.name}!`); confetti(80); await boot();
}
function logout(silent) {
  S.token = null; S.user = null; localStorage.removeItem("bs_token"); render();
  if (!silent) toast("Logged out. Keep passing books forward!");
}

/* ---------- Data ---------- */
async function loadBooks(track=false) {
  const p = new URLSearchParams({ subject: S.filters.q, semester: S.filters.sem });
  if (track && S.filters.q) p.set("track", "1");
  S.books = await api("/api/books?" + p);
}
async function loadStats() { try { S.stats = await api("/api/stats"); } catch { } }
async function loadWish() { if (S.user && S.user.role === "buyer") { try { S.wish = (await api("/api/wishlist")).items; } catch { } } else S.wish = []; }
async function boot() {
  applyTheme(); await loadStats();
  try { S.user = await api("/api/me"); await Promise.all([loadBooks(), loadWish()]); } catch { S.user = null; }
  render(); if (S.user) enrichMissing();
}
function applyTheme() { document.body.classList.toggle("light", S.theme === "light"); localStorage.setItem("bs_theme", S.theme); }

/* ---------- Views ---------- */
function savePct(b){ return b.original_price > b.price ? Math.round(100 * (b.original_price - b.price) / b.original_price) : 0; }
function onWish(b){ return S.wish.some(w => b.subject.toLowerCase().includes(w.subject.toLowerCase()) || b.title.toLowerCase().includes(w.subject.toLowerCase())); }
function bookCard(b, mode) {
  const i = b.info, isBuyer = S.user.role === "buyer", pct = savePct(b);
  const step = { available: 0, reserved: 1, sold: 2 }[b.status];
  let acts = "";
  if (mode === "browse" && isBuyer && b.status === "available") acts += `<button class="btn b-gold" data-act="reserve" data-id="${b.id}">Buy now</button>`;
  if (mode === "mine") {
    if (S.user.role === "seller" && b.status === "reserved") acts += `<button class="btn b-green" data-act="sold" data-id="${b.id}">Confirm handover</button>`;
    if (b.status === "reserved") acts += `<button class="btn b-ghost" data-act="cancel" data-id="${b.id}">${isBuyer ? "Cancel" : "Release"}</button>`;
  }
  return `<div class="glass book" style="animation-delay:${(bookCard.n = (bookCard.n || 0) + 1) % 12 * 45}ms">
    ${b.status === "sold" ? '<div class="sold-ribbon">SOLD</div>' : ""}
    ${coverHTML(b)}
    <div class="bk-info">
      <div><span class="chip st-${b.status}">${b.status === "reserved" ? "PURCHASED" : b.status.toUpperCase()}</span>${isBuyer && b.status === "available" && onWish(b) ? '<span class="chip wish-chip">★ ON YOUR WISHLIST</span>' : ""}</div>
      <div class="bk-title">${esc(b.title)}</div>
      <div class="meta">${i?.authors ? esc(i.authors) + (i.year ? " · " + i.year : "") : esc(b.subject)} · Sem ${b.semester}</div>
      <div><span class="price">₹${b.price}</span>${b.original_price > b.price ? `<span class="old">₹${b.original_price}</span>` : ""}</div>
      ${pct ? `<div class="save-txt">You save ₹${b.original_price - b.price} · ${pct}% off new</div><div class="savebar"><i style="width:${pct}%"></i></div>` : ""}
      <div class="steps">${["Listed", "Purchased", "Handed over"].map((s, k) => `<span class="${k <= step ? "done" : ""}">${s}</span>`).join("")}</div>
      <div class="meta">by @${esc(b.seller)}${b.reserved_by ? " → @" + esc(b.reserved_by) : ""}${i?.pages ? " · " + i.pages + " pages" : ""}</div>
      ${b.contact ? `<div class="meta">📍 ${esc(b.contact)}</div>` : ""}
      <div class="actions">${acts}${i?.link ? `<a class="btn b-ghost" target="_blank" rel="noopener" href="${esc(i.link)}">Details ↗</a>` : ""}</div>
    </div></div>`;
}

function statCard(ic, val, lbl, pre = "") { return `<div class="glass stat"><span class="ic">${ic}</span><div class="lbl">${lbl}</div><b class="count" data-to="${val}" data-pre="${pre}">${pre}0</b></div>`; }

function viewHome() {
  const s = S.stats || {}, isSeller = S.user.role === "seller", first = esc(S.user.name.split(" ")[0]);
  const hour = new Date().getHours(), greet = hour < 12 ? "Good morning" : hour < 17 ? "Good afternoon" : "Good evening";
  const picks = S.books.filter(b => b.status === "available").slice(0, 3);
  const pal = ["#9b8cff", "#ff8a4c", "#4fd1c5"];
  return `<section class="glass hero">
      <div><div class="eyebrow">${greet}, ${first}</div>
        <h1>Give every textbook a <em>second life.</em></h1>
        <p>${isSeller ? "Your old books are someone's next semester. List them in seconds, earn points and help juniors save money." : "Find the books you need from seniors on campus, at a fraction of the price, and help save paper too."}</p>
        <div style="display:flex;gap:10px;margin-top:22px;flex-wrap:wrap">
          <button class="btn b-gold" data-tab="${isSeller ? "sell" : "browse"}">${isSeller ? "➕ List a book" : "🔍 Find books"}</button>
          <button class="btn b-ghost" data-tab="report">🔥 See what's in demand</button></div></div>
      <div class="stack">${(picks.length ? picks : [{ title: "Algorithms" }, { title: "DBMS" }, { title: "Networks" }]).map((b, k) =>
        `<div style="background:linear-gradient(145deg,${pal[k]},#1d1534);left:${20 + k * 70}px;top:${k * 18}px;--r:${(k - 1) * 4}deg;transform:rotate(${(k - 1) * 4}deg);animation-delay:${-k * 1.5}s;z-index:${3 - k}">${esc(b.title)}</div>`).join("")}</div>
    </section>
    <div class="stats">
      ${statCard("📚", s.listed || 0, "Books listed")}
      ${statCard("✅", s.available || 0, "Available right now")}
      ${statCard("💰", s.saved || 0, "Saved by juniors", "₹")}
      ${statCard("🎁", s.potential || 0, "Savings waiting to be grabbed", "₹")}
    </div>
    <div class="how">
      ${[["📝", "List", "Seniors add a book with price & meeting spot. Cover is fetched automatically."], ["🔍", "Discover", "Juniors search by subject or semester and add subjects to a wishlist."], ["🔖", "Reserve", "One click buys it. Only then does the seller's contact appear."], ["🤝", "Swap", "Meet on campus, hand it over and both earn points."]]
        .map(([ic, t, d], k) => `<div class="glass"><span class="n">0${k + 1}</span><div style="font-size:1.6rem">${ic}</div><h3>${t}</h3><div class="meta">${d}</div></div>`).join("")}
    </div>
    <section class="glass eco"><div class="tree">🌳</div>
      <div><div class="eyebrow" style="color:var(--green)">Campus eco impact</div><h3 style="font-size:1.4rem">Every reused book keeps paper out of the printer.</h3>
      <div class="eco-nums"><div><b class="count" data-to="${s.reused || 0}">0</b><span class="meta">books reused</span></div>
        <div><b class="count" data-to="${s.paper_kg || 0}" data-dec="1">0</b><span class="meta">kg paper saved</span></div>
        <div><b class="count" data-to="${s.co2_kg || 0}" data-dec="1">0</b><span class="meta">kg CO₂ avoided</span></div>
        <div><b class="count" data-to="${s.trees || 0}" data-dec="2">0</b><span class="meta">trees spared</span></div></div>
      <div class="meta" style="margin-top:8px">Estimates: ~1.1 kg paper and ~2.5 kg CO₂ per textbook, ~40 textbooks per tree.</div></div></section>
    ${picks.length ? `<div class="head"><div><div class="eyebrow">Fresh on the shelf</div><h2>Just listed</h2></div><button class="btn b-ghost" data-tab="browse">View all →</button></div><div class="grid">${picks.map(b => bookCard(b, "browse")).join("")}</div>` : ""}`;
}

function viewBrowse() {
  const sems = [1,2,3,4,5,6,7,8].map(n => `<option value="${n}" ${S.filters.sem==n?"selected":""}>Semester ${n}</option>`).join("");
  const list = S.books.length ? `<div class="grid">${S.books.map(b => bookCard(b, "browse")).join("")}</div>`
    : `<div class="glass empty"><span class="big">🔎</span>No books match yet. Add it to your wishlist and sellers will see the demand!</div>`;
  const wish = S.user.role === "buyer" ? `<div class="glass wish"><b>★ My wishlist</b>
      ${S.wish.map(w => `<span class="wtag">${esc(w.subject)}${w.count ? `<b>${w.count} available</b>` : ""}<button data-wish="${esc(w.subject)}" title="Remove">✕</button></span>`).join("") || '<span class="meta">Add subjects you need. Matching books get a ★ badge.</span>'}
      <form id="wishForm"><input id="wq" maxlength="60" placeholder="e.g. Physics" required><button class="btn b-cyan" type="submit">Add</button></form></div>` : "";
  return `<div class="head"><div><div class="eyebrow">The campus shelf</div><h2>Browse books</h2></div><span class="meta">${S.books.length} result${S.books.length === 1 ? "" : "s"}</span></div>
    <form id="search" class="glass filters">
      <div><label>Search subject or title</label><input id="q" value="${esc(S.filters.q)}" placeholder="e.g. DBMS, Physics, Python..."></div>
      <div><label>Semester</label><select id="sem"><option value="">All semesters</option>${sems}</select></div>
      <button class="btn b-gold" type="submit">Search</button></form>${wish}${list}`;
}
function viewSell() {
  const i = S.formInfo;
  return `<div class="glass panel"><h2>List a book</h2><p class="meta">Seniors: pass your books forward. +10 points for every listing!</p>
    <form id="sellForm" class="form">
      <div class="full"><label>Title</label><input name="title" id="f_title" placeholder="e.g. Database System Concepts" required></div>
      <div><label>Subject</label><input name="subject" placeholder="e.g. DBMS" required></div>
      <div><label>Semester (1-8)</label><input name="semester" type="number" min="1" max="8" required></div>
      <div><label>Your price (₹)</label><input name="price" type="number" min="0" required></div>
      <div><label>Original price (₹, optional)</label><input name="original_price" type="number" min="0"></div>
      <div class="full"><label>Contact / meeting place (shown only to the buyer after purchase)</label><input name="contact" maxlength="120" placeholder="e.g. Hostel B room 12, phone 98xxxxxx" required></div>
      <div class="full" style="display:flex;gap:10px;flex-wrap:wrap">
        <button type="button" class="btn b-cyan" id="fetchInfo">Fetch cover &amp; details (Open Library)</button>
        <button class="btn b-green" type="submit">List my book</button></div>
    </form>
    <div id="preview">${i ? `<div class="preview">${i.cover_url ? `<img src="${esc(i.cover_url)}" style="height:110px;border-radius:6px" alt="">` : ""}<div><b>${esc(i.authors)}</b><div class="meta">${i.year || "?"} · ${i.pages || "?"} pages · ${esc(i.publisher || "-")}</div></div></div>` : ""}</div></div>`;
}

function viewMine() {
  const mine = S.books.filter(b => S.user.role === "seller" ? b.seller === S.user.username : b.reserved_by === S.user.username);
  const title = S.user.role === "seller" ? "My listings" : "My purchases";
  return `<h2 style="margin-bottom:14px">${title}</h2>` + (mine.length
    ? `<div class="grid">${mine.map(b => bookCard(b, "mine")).join("")}</div>`
    : `<div class="glass empty">${S.user.role === "seller" ? "You haven't listed anything yet." : "Nothing purchased yet. Head to Browse and grab a bargain!"}</div>`);
}

let reportData = [], lbData = null, txData = null;
function viewTx() {
  if (!txData) return "";
  const isSeller = S.user.role === "seller";
  const kind = { reserved: ["st-reserved", "PURCHASED", "🔖"], sold: ["st-sold", "SOLD", "🤝"], cancelled: ["st-available", "CANCELLED", "↩️"] };
  const stats = `<div class="stats"><div class="glass stat"><b>${txData.completed}</b>${isSeller ? "books sold" : "books bought"}</div>
    <div class="glass stat"><b>₹${txData.value}</b>${isSeller ? "earned" : "spent"}</div>
    <div class="glass stat"><b>${txData.pending}</b>pending handovers</div></div>`;
  const rows = txData.items.map(t => {
    const k = kind[t.event] || kind.reserved;
    const what = t.event === "reserved" ? `${esc(t.buyer_name)} bought this book from ${esc(t.seller_name)}`
      : t.event === "sold" ? `${esc(t.seller_name)} sold this book to ${esc(t.buyer_name)}`
      : `Purchase cancelled by ${esc(t.by_name)}`;
    return `<div class="glass lb"><div class="medal">${k[2]}</div>
      <div style="flex:1"><b>${esc(t.title)}</b>
        <div class="meta">${what}</div>
        <div class="meta">Seller: @${esc(t.seller)} &rarr; Buyer: @${esc(t.buyer || "-")} · ${esc(new Date(t.time).toLocaleString())}</div></div>
      <span class="chip ${k[0]}">${k[1]}</span>${t.event === "sold" ? `<span class="price">₹${t.price}</span>` : ""}</div>`;
  }).join("");
  return `<h2 style="margin-bottom:14px">Buyer &harr; Seller transactions</h2>${stats}` +
    (rows || `<div class="glass empty">No transactions yet. Buy a book (buyer) or confirm a handover (seller) to see it here.</div>`);
}
function viewReport() {
  const top = Math.max(1, ...reportData.map(r => r.demand));
  const rows = reportData.map(r => {
    const h = hue(r.subject), w = Math.max(8, Math.round(100 * r.demand / top));
    const sig = r.supply === 0 ? ["hot", "HOT · nobody selling!"] : r.demand > r.supply * 2 ? ["high", "High demand"] : ["ok", "Well stocked"];
    return `<div class="bar-row"><b>${esc(r.subject)}</b>
      <div class="bar-track"><div class="bar" data-w="${w}" style="background:linear-gradient(90deg,hsl(${h} 90% 60%),hsl(${(h+60)%360} 90% 65%))">${r.demand}</div></div>
      <div class="sig ${sig[0]}">${sig[1]}<br><small>${r.supply} available</small></div></div>`;
  }).join("");
  const tip = S.user.role === "seller" ? (() => { const hot = reportData.filter(r => r.supply === 0).slice(0,3).map(r => r.subject);
    return hot.length ? `<div class="preview" style="margin-top:14px"><b>Seller tip:</b>&nbsp;list books on ${esc(hot.join(", "))}, buyers are waiting!</div>` : ""; })() : "";
  return `<div class="glass panel"><h2>Most-wanted subjects</h2>
    <p class="meta">Demand = searches (+1) and purchases (+3). Supply = books currently available.</p>${rows || '<div class="empty">No data yet.</div>'}${tip}</div>`;
}


function badges(u) {
  const out = [];
  if (u.karma >= 100) out.push("🌳 Eco Hero"); else if (u.karma >= 40) out.push("🌿 Green Reader");
  if (u.sold >= 3) out.push("🏅 Top Donor"); else if (u.listed >= 1) out.push("📦 Contributor");
  if (u.bought >= 3) out.push("🧠 Smart Saver"); else if (u.bought >= 1) out.push("🛒 First Swap");
  if (!out.length) out.push("🌱 Newcomer");
  return out.map(b => `<span class="badge">${b}</span>`).join("");
}
function viewBoard() {
  if (!lbData) return "";
  const top = lbData.users.slice(0, 3), order = [1, 0, 2].filter(i => top[i]);
  const pod = `<div class="podium">${order.map(i => { const u = top[i]; return `<div class="glass pod p${i + 1}">
      <div style="font-size:1.6rem">${["🥇","🥈","🥉"][i]}</div><div class="avatar">${esc(u.name[0])}</div><b>${esc(u.name)}</b>
      <span class="karma">⭐ ${u.karma} pts</span><div>${badges(u)}</div><div class="base">${i + 1}</div></div>`; }).join("")}</div>`;
  return `<div class="head"><div><div class="eyebrow">Hall of fame</div><h2>Points board</h2></div></div>
    <div class="stats">${statCard("💰", lbData.saved, "Saved by juniors", "₹")}${statCard("🔁", lbData.sold, "Books passed forward")}${statCard("👥", lbData.users.length, "Members")}</div>
    ${pod}` + lbData.users.slice(3).map((u, i) => `<div class="glass lb"><div class="medal">${i + 4}</div><div class="avatar">${esc(u.name[0])}</div>
      <div style="flex:1"><b>${esc(u.name)}</b><div class="meta">@${esc(u.username)}</div><div>${badges(u)}</div></div><span class="pill ${u.role}">${u.role.toUpperCase()}</span><span class="karma">⭐ ${u.karma}</span></div>`).join("") +
    `<p class="meta">Points: +10 for listing, +25 for a completed sale, +5 for the buyer.</p>`;
}

function authShell(card) {
  const s = S.stats || {};
  return `<div class="auth"><div>
      <div class="logo"><i>📚</i><span>BookSwap</span></div>
      <h1>Seniors give.<br>Juniors <em>save.</em></h1>
      <p class="lead">The campus marketplace for second-hand textbooks. Pass your books forward, save money and cut paper waste, one semester at a time.</p>
      <div class="feat"><span>📖 Auto book covers</span><span>🔥 Live demand map</span><span>★ Smart wishlist</span><span>🌳 Eco impact tracker</span><span>🏆 Points & badges</span></div>
      <div class="mini-stats"><div><b class="count" data-to="${s.listed || 0}">0</b><span class="meta">books listed</span></div>
        <div><b class="count" data-to="${s.subjects || 0}">0</b><span class="meta">subjects</span></div>
        <div><b class="count" data-to="${s.users || 0}">0</b><span class="meta">students</span></div></div>
    </div>${card}</div>`;
}
function viewSignup() {
  return authShell(`<div class="glass login"><h2>Create your account</h2><p class="meta">Join in under a minute.</p>
    <form id="signupForm" style="display:grid;gap:12px;margin-top:16px">
      <div><label>Full name</label><input id="sn" required placeholder="e.g. Ravi Kumar"></div>
      <div><label>Username</label><input id="su" autocomplete="username" required placeholder="3-20 letters, numbers or _"></div>
      <div><label>Password</label><input id="sp" type="password" autocomplete="new-password" required placeholder="At least 6 characters"></div>
      <div><label>I want to</label><select id="sr"><option value="buyer">Buy books (junior)</option><option value="seller">Sell books (senior)</option></select></div>
      <button class="btn b-gold" type="submit">Create account</button></form>
    <p style="margin:16px 0 0;text-align:center"><button class="btn b-ghost" id="toLogin" type="button">Already a member? Log in</button></p></div>`);
}
function viewLogin() {
  if (S.signup) return viewSignup();
  return authShell(`<div class="glass login"><h2>Welcome back</h2><p class="meta">Try a demo account in one click:</p>
    <div class="quick">
      <button class="btn b-green" data-quick="seller"><span style="font-size:1.4rem">🎓</span>Senior · Seller</button>
      <button class="btn b-cyan" data-quick="buyer"><span style="font-size:1.4rem">🛒</span>Junior · Buyer</button></div>
    <div class="divider">or log in</div>
    <form id="loginForm" style="display:grid;gap:12px">
      <div><label>Username</label><input id="lu" autocomplete="username" placeholder="seller or buyer"></div>
      <div><label>Password</label><input id="lp" type="password" autocomplete="current-password" placeholder="seller123 or buyer123"></div>
      <button class="btn b-gold" type="submit">Log in</button></form>
    <p style="margin:16px 0 0;text-align:center"><button class="btn b-ghost" id="toSignup" type="button">New here? Create an account</button></p></div>`);
}

function render(keepScroll) {
  const y = scrollY, app = $("#app"); bookCard.n = 0;
  if (!S.user) { app.innerHTML = viewLogin(); countUp(); return; }
  const isSeller = S.user.role === "seller";
  const wishHits = S.wish.reduce((a, w) => a + w.count, 0);
  const tabs = [["home","🏠","Home"],["browse","🔍","Browse", !isSeller && wishHits ? wishHits : ""], ...(isSeller ? [["sell","➕","Sell a book"]] : []), ["mine", isSeller ? "📦" : "🔖", isSeller ? "My listings" : "My purchases"], ["tx","🤝","Transactions"], ["report","🔥","Most wanted"], ["board","🏆","Points board"]];
  const views = { home: viewHome, browse: viewBrowse, sell: viewSell, mine: viewMine, tx: viewTx, report: viewReport, board: viewBoard };
  app.innerHTML = `<div class="shell"><aside class="side">
      <div class="logo"><i>📚</i><span>BookSwap</span></div>
      <nav>${tabs.map(([k, ic, l, n]) => `<button data-tab="${k}" class="${S.tab===k?"on":""}"><span class="ico">${ic}</span>${l}${n ? `<b>${n}★</b>` : ""}</button>`).join("")}</nav>
      <div class="side-foot">
        <div class="glass me"><div class="avatar">${esc(S.user.name[0])}</div><div style="min-width:0"><b>${esc(S.user.name)}</b><div style="display:flex;gap:6px;margin-top:4px"><span class="pill ${S.user.role}">${S.user.role.toUpperCase()}</span><span class="karma">⭐ ${S.user.karma}</span></div></div></div>
        <div style="display:flex;gap:8px"><button class="btn b-ghost" id="theme" title="Switch theme" style="flex:1">${S.theme === "light" ? "🌙 Dark" : "☀️ Light"}</button><button class="btn b-ghost" id="logout" style="flex:1">Logout</button></div>
      </div></aside>
    <main class="content" key="${S.tab}">${views[S.tab]()}</main></div>`;
  if (S.tab === "report") requestAnimationFrame(() => setTimeout(() => document.querySelectorAll(".bar").forEach(b => b.style.width = b.dataset.w + "%"), 40));
  countUp();
  if (keepScroll) scrollTo(0, y);
}
/* ---------- Events ---------- */
document.addEventListener("click", async e => {
  const t = e.target.closest("[data-tab],[data-act],[data-quick],[data-wish],#logout,#fetchInfo,#toSignup,#toLogin,#theme"); if (!t) return;
  try {
    if (t.id === "theme") { S.theme = S.theme === "light" ? "dark" : "light"; applyTheme(); return render(true); }
    if (t.dataset.wish) { S.wish = (await api("/api/wishlist", "POST", { subject: t.dataset.wish, remove: true })).items; toast("Removed from wishlist"); return render(true); }
    if (t.dataset.quick) return login(t.dataset.quick, t.dataset.quick + "123");
    if (t.id === "logout") return logout();
    if (t.id === "toSignup") { S.signup = true; return render(); }
    if (t.id === "toLogin") { S.signup = false; return render(); }
    if (t.dataset.tab) {
      S.tab = t.dataset.tab;
      if (S.tab === "tx") txData = await api("/api/transactions");
      if (S.tab === "report") reportData = await api("/api/report");
      if (S.tab === "board") lbData = await api("/api/leaderboard");
      if (S.tab === "home") await loadStats();
      if (["browse","mine","home"].includes(S.tab)) { await loadBooks(); await loadWish(); }
      scrollTo({ top: 0, behavior: "smooth" });
      render(); if (["browse","mine"].includes(S.tab)) enrichMissing(); return;
    }
    if (t.id === "fetchInfo") {
      const title = $("#f_title").value.trim(); if (!title) return toast("Enter a title first", true);
      t.disabled = true; t.textContent = "Searching Open Library...";
      const info = await openLibrary(title); t.disabled = false; t.textContent = "Fetch cover & details (Open Library)";
      S.formInfo = info; const keep = new FormData($("#sellForm"));
      if (!info) toast("No match found (or you're offline). You can still list it.", true);
      else { toast("Found details!"); }
      render(true); for (const [k,v] of keep) { const el = $(`[name=${k}]`); if (el) el.value = v; }
      return;
    }
    const id = t.dataset.id, act = t.dataset.act;
    await api(`/api/books/${id}/${act}`, "POST");
    if (act === "reserve") { toast("Purchased! See the seller's contact in My purchases."); confetti(); }
    if (act === "sold") { toast("Sold! +25 points"); confetti(200); }
    if (act === "cancel") toast("Purchase cancelled.");
    S.user = await api("/api/me"); await loadBooks(); await loadStats(); await loadWish(); render(true);
  } catch (err) { toast(err.message, true); }
});

document.addEventListener("submit", async e => {
  e.preventDefault();
  try {
    if (e.target.id === "signupForm") return register({ name: $("#sn").value.trim(), username: $("#su").value.trim(), password: $("#sp").value, role: $("#sr").value });
    if (e.target.id === "wishForm") { const v = $("#wq").value.trim(); S.wish = (await api("/api/wishlist", "POST", { subject: v })).items; toast("Added! We'll flag matching books for you"); return render(true); }
    if (e.target.id === "loginForm") return login($("#lu").value.trim(), $("#lp").value);
    if (e.target.id === "search") { S.filters.q = $("#q").value.trim(); S.filters.sem = $("#sem").value; await loadBooks(true); render(); enrichMissing(); return; }
    if (e.target.id === "sellForm") {
      const f = Object.fromEntries(new FormData(e.target));
      if (!S.formInfo && f.title) S.formInfo = await openLibrary(f.title);   // auto-fetch if user skipped the button
      await api("/api/books", "POST", { ...f, info: S.formInfo });
      S.formInfo = null; S.user = await api("/api/me"); await loadBooks();
      S.tab = "mine"; await loadStats(); render(); confetti(); toast("Listed! +10 points"); enrichMissing();
    }
  } catch (err) { toast(err.message, true); }
});


/* ---------- Animated counters ---------- */
function countUp() {
  document.querySelectorAll(".count").forEach(el => {
    const to = parseFloat(el.dataset.to) || 0, dec = +(el.dataset.dec || 0), pre = el.dataset.pre || "", t0 = performance.now();
    (function f(t) { const p = Math.min(1, (t - t0) / 1100), v = to * (1 - Math.pow(1 - p, 3));
      el.textContent = pre + v.toLocaleString("en-IN", { minimumFractionDigits: dec, maximumFractionDigits: dec }); if (p < 1) requestAnimationFrame(f); })(t0);
  });
}
/* ---------- Living background: drifting books + sparkles ---------- */
(function bgFx() {
  const cv = $("#bg"), x = cv.getContext("2d"); let W, H;
  const fit = () => { W = cv.width = innerWidth; H = cv.height = innerHeight; }; fit(); addEventListener("resize", fit);
  const cols = ["#f4b860", "#ff8a4c", "#9b8cff", "#4fd1c5"];
  const books = Array.from({ length: 14 }, () => ({ x: Math.random() * innerWidth, y: Math.random() * innerHeight, w: 14 + Math.random() * 18, r: Math.random() * 6, vr: (Math.random() - .5) * .004, vy: .12 + Math.random() * .25, c: cols[Math.random() * 4 | 0] }));
  const dots = Array.from({ length: 70 }, () => ({ x: Math.random() * innerWidth, y: Math.random() * innerHeight, s: Math.random() * 1.6 + .3, p: Math.random() * 6 }));
  const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
  (function tick(t) {
    x.clearRect(0, 0, W, H); const light = document.body.classList.contains("light");
    dots.forEach(d => { x.globalAlpha = (light ? .25 : .55) * (.5 + .5 * Math.sin(t / 900 + d.p)); x.fillStyle = light ? "#8a6a3a" : "#fff"; x.beginPath(); x.arc(d.x, d.y, d.s, 0, 7); x.fill(); });
    books.forEach(b => {
      if (!still) { b.y -= b.vy; b.r += b.vr; if (b.y < -60) { b.y = H + 60; b.x = Math.random() * W; } }
      x.save(); x.translate(b.x, b.y); x.rotate(b.r); x.globalAlpha = light ? .14 : .12; x.fillStyle = b.c;
      const h = b.w * 1.4; x.fillRect(-b.w, -h / 2, b.w, h); x.fillRect(0, -h / 2, b.w, h);
      x.globalAlpha = light ? .25 : .22; x.fillRect(-1, -h / 2, 2, h); x.restore();
    });
    x.globalAlpha = 1; requestAnimationFrame(tick);
  })(0);
})();

boot();
</script>
</body>
</html>
"""


def main():
    load()  # create data file on first run
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    url = f"http://{HOST}:{PORT}"
    print(f"BookSwap is running at {url}  (Ctrl+C to stop)")
    print("Demo logins:  seller / seller123    buyer / buyer123")
    threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nBye! Happy reading.")


if __name__ == "__main__":
    main()
