# URL Shortener (TinyURL-like):

## Overview
Scalable URL shortener built with Flask, PostgreSQL, and Redis. Features include:
- Base62 short key generation using DB auto-increment ID
- Redirect with 302 and low-latency Redis cache
- Optional expiry (TTL)
- Click analytics (click count, last clicked)
- Docker & docker-compose for local development

## Quickstart (local)
1. Copy `.env.example` to `.env` and adjust if needed.
2. Run `docker-compose up --build`
3. Create DB tables:
   - Enter web container: `docker-compose exec web bash`
   - In container: run a Python shell and create tables:
     ```python
     from app import db
     db.create_all()
     ```
4. Use API:
   - Shorten: `curl -X POST -H "Content-Type: application/json" -d '{"url":"https://example.com"}' http://localhost:5000/api/shorten`
   - Visit short URL: `http://localhost:5000/<short_key>`
   - Info: `GET /api/info/<short_key>`

## Deploy to AWS (notes)
- Use RDS for Postgres and ElastiCache for Redis.
- Run multiple web instances behind a load balancer (ELB/ALB).
- Use SQS for analytics aggregation in high-traffic setups.

## Tech stack:
- Flask, SQLAlchemy, PostgreSQL, Redis, Docker, Gunicorn
