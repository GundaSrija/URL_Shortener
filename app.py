\
# app.py
import os
import string
import time
from datetime import datetime, timedelta

from flask import Flask, request, jsonify, redirect, abort
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy.exc import IntegrityError
import redis
from dotenv import load_dotenv

load_dotenv()

# Config
DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://postgres:postgres@db:5432/urlshortener")
REDIS_URL = os.getenv("REDIS_URL", "redis://redis:6379/0")
BASE_HOST = os.getenv("BASE_HOST", "http://localhost:5000")  # used in responses
SHORT_KEY_TTL_SECONDS = int(os.getenv("SHORT_KEY_TTL_SECONDS", "0"))  # 0 means no TTL in cache

app = Flask(__name__)
app.config['SQLALCHEMY_DATABASE_URI'] = DATABASE_URL
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

db = SQLAlchemy(app)
r = redis.Redis.from_url(REDIS_URL, decode_responses=True)

# Base62 encoding
ALPHABET = string.digits + string.ascii_letters  # 0-9a-zA-Z

def base62_encode(num):
    if num == 0:
        return ALPHABET[0]
    arr = []
    base = len(ALPHABET)
    while num:
        rem = num % base
        num = num // base
        arr.append(ALPHABET[rem])
    arr.reverse()
    return ''.join(arr)

# Models
class URL(db.Model):
    __tablename__ = 'urls'
    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    original_url = db.Column(db.Text, nullable=False)
    short_key = db.Column(db.String(32), index=True, unique=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    expires_at = db.Column(db.DateTime, nullable=True)
    clicks = db.Column(db.Integer, default=0)
    last_clicked_at = db.Column(db.DateTime, nullable=True)

    def to_dict(self):
        return {
            "id": self.id,
            "original_url": self.original_url,
            "short_key": self.short_key,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "expires_at": self.expires_at.isoformat() if self.expires_at else None,
            "clicks": self.clicks,
            "last_clicked_at": self.last_clicked_at.isoformat() if self.last_clicked_at else None
        }

# Helpers
def cache_set(short_key, original_url, ttl=0):
    key = f"url:{short_key}"
    if ttl and ttl > 0:
        r.setex(key, ttl, original_url)
    else:
        r.set(key, original_url)

def cache_get(short_key):
    key = f"url:{short_key}"
    return r.get(key)

# Routes
@app.route("/api/shorten", methods=["POST"])
def create_short_url():
    """
    POST /api/shorten
    JSON: { "url": "<original_url>", "expiry_seconds": <optional int> }
    """
    data = request.get_json() or {}
    original_url = data.get("url")
    expiry_seconds = data.get("expiry_seconds")  # optional

    if not original_url:
        return jsonify({"error": "url is required"}), 400

    # Calculate expires_at if provided
    expires_at = None
    ttl_seconds = 0
    if expiry_seconds:
        try:
            expiry_seconds = int(expiry_seconds)
            expires_at = datetime.utcnow() + timedelta(seconds=expiry_seconds)
            ttl_seconds = expiry_seconds
        except Exception:
            return jsonify({"error": "expiry_seconds must be integer"}), 400

    # Step 1: create DB record without short_key to get auto-increment id
    new_url = URL(original_url=original_url, expires_at=expires_at)
    db.session.add(new_url)
    db.session.commit()  # new_url.id becomes available

    # Step 2: generate short_key from id and update
    short_key = base62_encode(new_url.id)
    new_url.short_key = short_key
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        # Very rare collision (shouldn't happen with base62 of id) -> append timestamp
        short_key = base62_encode(new_url.id) + "-" + str(int(time.time()))
        new_url.short_key = short_key
        db.session.commit()

    # Step 3: write to cache
    cache_set(short_key, original_url, ttl=ttl_seconds or SHORT_KEY_TTL_SECONDS)

    short_url = f"{BASE_HOST}/{short_key}"
    return jsonify({"short_url": short_url, "short_key": short_key, "expires_at": new_url.expires_at.isoformat() if new_url.expires_at else None}), 201

@app.route("/<short_key>", methods=["GET"])
def redirect_short(short_key):
    # Try cache first
    cached = cache_get(short_key)
    if cached:
        original = cached
    else:
        url_obj = URL.query.filter_by(short_key=short_key).first()
        if not url_obj:
            abort(404)
        # Check expiry
        if url_obj.expires_at and url_obj.expires_at < datetime.utcnow():
            abort(410)  # Gone
        original = url_obj.original_url
        # Write to cache (set TTL if expiry exists)
        ttl = None
        if url_obj.expires_at:
            ttl = int((url_obj.expires_at - datetime.utcnow()).total_seconds())
            if ttl < 0:
                abort(410)
        cache_set(short_key, original, ttl=ttl)

    # Update analytics asynchronously (simple: update DB; for high-scale use background worker)
    try:
        url_obj = URL.query.filter_by(short_key=short_key).first()
        if url_obj:
            url_obj.clicks = url_obj.clicks + 1
            url_obj.last_clicked_at = datetime.utcnow()
            db.session.commit()
    except Exception:
        db.session.rollback()

    return redirect(original, code=302)

@app.route("/api/info/<short_key>", methods=["GET"])
def get_info(short_key):
    url_obj = URL.query.filter_by(short_key=short_key).first_or_404()
    return jsonify(url_obj.to_dict())

@app.route("/api/health", methods=["GET"])
def health():
    return jsonify({"status": "ok", "time": datetime.utcnow().isoformat()})

if __name__ == "__main__":
    # For local dev only
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", 5000)), debug=True)
