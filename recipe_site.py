"""
Enhanced single-file Flask app for a high-conversion recipe website (production-ready prototype).

Major additions compared with prior prototype:
- AdSense / Google Ad Manager placeholders and example integration patterns.
- Admin dashboard with authentication (Flask-Login), role checks, and CSV bulk import for 1000 recipes.
- Support for managed DB via environment variable (Postgres recommended) with Flask-Migrate hooks.
- Image upload support with optional S3 (boto3) integration + CDN-ready image URL field.
- Redis caching via Flask-Caching for listings and recipe pages.
- SendGrid / Mailchimp newsletter integration hooks (SendGrid example using HTTP API).
- Simple A/B testing framework for headlines & thumbnails (cookie-based, logs variant impressions and clicks).
- Sponsored recipe template and sponsor metadata fields; explicit "Sponsored" label in UI.
- Sitemap, RSS, JSON API endpoints for headless frontend consumption (React-ready API endpoints).
- Deployment-ready configuration via environment variables and a deployment notes section.

Notes:
- This is still a prototype single-file app for clarity; for a real production app split into modules.
- Replace placeholders (ADSENSE_CLIENT_ID, SENDGRID_API_KEY, S3 credentials, DATABASE_URL) with real values.
- Secure admin endpoints behind HTTPS and strong admin accounts. Consider two-factor authentication.

Requirements (pip):
flask flask_sqlalchemy flask_migrate flask_login flask_wtf flask_mail flask_caching boto3 pandas python-dotenv sendgrid

Run locally:
- Set env vars (see bottom of file for example). Then `python enhanced_recipe_site.py`

"""

import os
import io
import csv
import json
import random
from datetime import datetime, timedelta
from functools import wraps

from flask import Flask, request, redirect, url_for, render_template_string, jsonify, abort, flash, send_file, make_response
from flask_sqlalchemy import SQLAlchemy
from flask_migrate import Migrate
from flask_login import LoginManager, UserMixin, login_user, login_required, logout_user, current_user
from flask_wtf import FlaskForm
from wtforms import StringField, PasswordField, BooleanField, SubmitField, FileField
from wtforms.validators import DataRequired, Email
from flask_caching import Cache

# Optional libraries (import only if configured)
try:
    import boto3
except Exception:
    boto3 = None

# --- App & config ---
app = Flask(__name__)
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'dev-secret')
app.config['SQLALCHEMY_DATABASE_URI'] = os.environ.get('DATABASE_URL', 'sqlite:///recipes.db')
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['CACHE_TYPE'] = 'RedisCache' if os.environ.get('REDIS_URL') else 'SimpleCache'
app.config['CACHE_DEFAULT_TIMEOUT'] = 60 * 5
# AdSense client id placeholder (replace with real client id in production)
app.config['ADSENSE_CLIENT_ID'] = os.environ.get('ADSENSE_CLIENT_ID', 'ca-pub-XXXXXXXXXXXXXXXX')
# SendGrid API key
app.config['SENDGRID_API_KEY'] = os.environ.get('SENDGRID_API_KEY')
# S3 (optional)
app.config['S3_BUCKET'] = os.environ.get('S3_BUCKET')
app.config['S3_REGION'] = os.environ.get('S3_REGION')
app.config['S3_ACCESS_KEY'] = os.environ.get('S3_ACCESS_KEY')
app.config['S3_SECRET_KEY'] = os.environ.get('S3_SECRET_KEY')

# initialize extensions
db = SQLAlchemy(app)
migrate = Migrate(app, db)
login = LoginManager(app)
login.login_view = 'admin_login'
cache = Cache(app)

# --- Models ---
class User(db.Model, UserMixin):
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(255), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)  # store hashed password
    is_admin = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

class Recipe(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(255), nullable=False)
    alt_title = db.Column(db.String(255), nullable=True)  # used for A/B tests
    category = db.Column(db.String(50), nullable=False)
    cuisine = db.Column(db.String(100), nullable=True)
    short_description = db.Column(db.String(500), nullable=True)
    description = db.Column(db.Text, nullable=True)
    ingredients = db.Column(db.Text, nullable=False)  # JSON list
    steps = db.Column(db.Text, nullable=False)  # JSON list
    prep_time = db.Column(db.Integer, default=0)
    cook_time = db.Column(db.Integer, default=0)
    servings = db.Column(db.Integer, default=1)
    vegan = db.Column(db.Boolean, default=False)
    vegetarian = db.Column(db.Boolean, default=False)
    gluten_free = db.Column(db.Boolean, default=False)
    dairy_free = db.Column(db.Boolean, default=False)
    diet_tags = db.Column(db.String(200), nullable=True)
    calories = db.Column(db.Integer, nullable=True)
    image_url = db.Column(db.String(1000), nullable=True)
    sponsored = db.Column(db.Boolean, default=False)
    sponsor_label = db.Column(db.String(200), nullable=True)
    affiliate_url = db.Column(db.String(1000), nullable=True)
    views = db.Column(db.Integer, default=0)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

class Subscriber(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(255), unique=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

class ABTestEvent(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    recipe_id = db.Column(db.Integer, nullable=False)
    variant = db.Column(db.String(50), nullable=False)
    event = db.Column(db.String(50), nullable=False)  # impression or click
    ip = db.Column(db.String(100))
    user_agent = db.Column(db.String(500))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

# --- Authentication (very basic password hashing) ---
from werkzeug.security import generate_password_hash, check_password_hash

@login.user_loader
def load_user(id):
    return User.query.get(int(id))

# Admin login form
class LoginForm(FlaskForm):
    email = StringField('Email', validators=[DataRequired(), Email()])
    password = PasswordField('Password', validators=[DataRequired()])
    remember = BooleanField('Remember me')
    submit = SubmitField('Sign In')

# --- Utilities ---
ADJECTIVES = ['decadent','silky','zesty','crispy','fluffy','savory','mouthwatering','heavenly','sizzling','refreshing']
CATCHPHRASES = ['perfect for weeknights','your new favorite dessert','ready in under 30 minutes','comfort food at its best','restaurant-quality at home','a guilt-free treat']

def generate_appetizing_description(title, cuisine, category):
    adj = random.choice(ADJECTIVES)
    catch = random.choice(CATCHPHRASES)
    parts = [f"{title} — a {adj} {category}"]
    if cuisine:
        parts.append(f"inspired by {cuisine} cuisine")
    parts.append(catch)
    return ' · '.join(parts) + '.'

def save_image_to_s3(file_storage, filename):
    # requires boto3 config in env
    if not boto3:
        raise RuntimeError('boto3 not installed')
    s3 = boto3.client('s3', region_name=app.config.get('S3_REGION'), aws_access_key_id=app.config.get('S3_ACCESS_KEY'), aws_secret_access_key=app.config.get('S3_SECRET_KEY'))
    bucket = app.config.get('S3_BUCKET')
    s3.upload_fileobj(file_storage, bucket, filename, ExtraArgs={'ACL':'public-read', 'ContentType': file_storage.content_type})
    url = f"https://{bucket}.s3.{app.config.get('S3_REGION')}.amazonaws.com/{filename}"
    return url

# Simple decorator for admin-only routes
def admin_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not current_user.is_authenticated or not current_user.is_admin:
            return redirect(url_for('admin_login', next=request.url))
        return f(*args, **kwargs)
    return decorated

# --- Caching helpers ---
def cache_key_for_listing():
    key = 'listing:' + request.full_path
    return key

# --- A/B testing helpers ---
def choose_ab_variant(recipe):
    # Choose between title and alt_title; store variant in cookie
    cookie_name = f'ab_recipe_{recipe.id}'
    existing = request.cookies.get(cookie_name)
    if existing:
        return existing
    # Randomly pick 'A' or 'B' if alternate exists
    if recipe.alt_title:
        variant = random.choice(['A','B'])
    else:
        variant = 'A'
    # Log impression
    evt = ABTestEvent(recipe_id=recipe.id, variant=variant, event='impression', ip=request.remote_addr, user_agent=request.headers.get('User-Agent'))
    db.session.add(evt)
    db.session.commit()
    return variant

# --- Templating (single-file style) ---
BASE_HTML = """
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>{{ title }}</title>
  <meta name="description" content="{{ meta_description }}">
  <link rel="canonical" href="{{ canonical }}">
  <meta property="og:title" content="{{ title }}">
  <meta property="og:description" content="{{ meta_description }}">
  {% if image_url %}<meta property="og:image" content="{{ image_url }}">{% endif %}
  <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.0/dist/css/bootstrap.min.css" rel="stylesheet">
  <style> .recipe-card { transition: transform .15s; } .recipe-card:hover { transform: translateY(-6px);} .ad-slot{ background:#f8f9fa;border:1px dashed #ddd; padding:14px; text-align:center; margin-bottom:12px;} </style>
  <!-- Example AdSense script: replace data-ad-client with your publisher id -->
  <script async src="https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client={{ adsense_client }}" crossorigin="anonymous"></script>
</head>
<body>
<nav class="navbar navbar-expand-lg navbar-light bg-light">
  <div class="container">
    <a class="navbar-brand" href="/">TastyTop</a>
    <form class="d-flex" action="/search" method="get">
      <input class="form-control me-2" name="q" placeholder="Search recipes, ingredients...">
      <button class="btn btn-outline-success" type="submit">Search</button>
    </form>
    <div>
      {% if current_user.is_authenticated %}
        <a class="btn btn-outline-secondary btn-sm" href="/admin">Admin</a>
        <a class="btn btn-outline-danger btn-sm" href="/admin/logout">Logout</a>
      {% else %}
        <a class="btn btn-outline-primary btn-sm" href="/admin/login">Admin</a>
      {% endif %}
    </div>
  </div>
</nav>
<div class="container mt-3">
  <div class="row">
    <div class="col-md-3">
      <div class="ad-slot">AD: Sidebar 300x250 — replace with AdSense or direct-sell creative</div>
      <div class="card mb-3">
        <div class="card-body">
          <h5>Filters</h5>
          <form id="filters" action="/" method="get">
            <div class="mb-2">
              <label class="form-label">Category</label>
              <select name="category" class="form-select">
                <option value="">All</option>
                <option value="dessert">Dessert</option>
                <option value="dinner">Dinner</option>
                <option value="breakfast">Breakfast</option>
                <option value="vegan">Vegan</option>
                <option value="vegetarian">Vegetarian</option>
              </select>
            </div>
            <div class="form-check">
              <input class="form-check-input" type="checkbox" name="vegan" id="vegan" value="1">
              <label class="form-check-label" for="vegan">Vegan</label>
            </div>
            <div class="form-check">
              <input class="form-check-input" type="checkbox" name="healthy" id="healthy" value="1">
              <label class="form-check-label" for="healthy">Healthy</label>
            </div>
            <div class="mt-2 d-grid">
              <button class="btn btn-primary">Apply</button>
            </div>
          </form>
        </div>
      </div>

      <div class="card mb-3">
        <div class="card-body">
          <h5>Newsletter</h5>
          <p>Get the week's top 10 recipes and exclusive sponsor deals.</p>
          <form action="/subscribe" method="post">
            <input class="form-control mb-2" name="email" placeholder="Your email">
            <button class="btn btn-success w-100">Subscribe</button>
          </form>
        </div>
      </div>

    </div>
    <div class="col-md-9">
      {% block content %}{% endblock %}
    </div>
  </div>
</div>
<footer class="bg-light mt-4 py-3 text-center">
  <div class="container">© {{ year }} TastyTop — Delicious recipes, every day. Sponsor inquiries: sponsor@example.com</div>
</footer>
</body>
</html>
"""

# --- Routes: Index / Listings with caching and filters ---
@app.route('/')
@cache.cached(timeout=120, key_prefix=cache_key_for_listing)
def index():
    page = int(request.args.get('page',1))
    per_page = int(request.args.get('per_page',24))
    category = request.args.get('category','')
    vegan = request.args.get('vegan')
    healthy = request.args.get('healthy')
    cuisine = request.args.get('cuisine','')
    q = request.args.get('q','')

    query = Recipe.query
    if category:
        query = query.filter(Recipe.category==category)
    if vegan:
        query = query.filter(Recipe.vegan==True)
    if healthy:
        query = query.filter((Recipe.calories!=None) & (Recipe.calories<500) | Recipe.diet_tags.like('%low_carb%'))
    if cuisine:
        query = query.filter(Recipe.cuisine==cuisine)
    if q:
        qlike = f"%{q}%"
        query = query.filter(Recipe.title.ilike(qlike) | Recipe.short_description.ilike(qlike) | Recipe.ingredients.ilike(qlike))

    sort = request.args.get('sort','popular')
    if sort=='newest':
        query = query.order_by(Recipe.created_at.desc())
    else:
        query = query.order_by(Recipe.views.desc(), Recipe.created_at.desc())

    pag = query.paginate(page=page, per_page=per_page, error_out=False)
    recipes = pag.items

    return render_template_string("""
    {% extends base %}
    {% block content %}
    <div class="row mb-3">
      <div class="col"><h2>Top Recipes</h2></div>
      <div class="col text-end">Show {{ pag.total }} recipes — Page {{ pag.page }} / {{ pag.pages }}</div>
    </div>
    <div class="row">
      {% for r in recipes %}
      <div class="col-md-4 mb-3">
        <div class="card recipe-card h-100">
          {% if r.image_url %}
            <img loading="lazy" src="{{ r.image_url }}" class="card-img-top" alt="{{ r.title }}">
          {% else %}
            <svg class="bd-placeholder-img card-img-top" width="100%" height="160" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Placeholder"><rect width="100%" height="100%" fill="#eee"></rect><text x="50%" y="50%" fill="#aaa" dy=".3em">No image</text></svg>
          {% endif %}
          <div class="card-body d-flex flex-column">
            {% if r.sponsored %}
              <span class="badge bg-warning text-dark">Sponsored</span>
            {% endif %}
            <h5 class="card-title">{{ r.title }}</h5>
            <p class="card-text">{{ r.short_description }}</p>
            <div class="mt-auto">
              <a href="/recipe/{{ r.id }}" class="btn btn-primary">View recipe</a>
            </div>
          </div>
        </div>
      </div>
      {% endfor %}
    </div>

    <!-- Pagination -->
    <nav>
      <ul class="pagination">
        {% if pag.has_prev %}
        <li class="page-item"><a class="page-link" href="?page={{ pag.prev_num }}">Previous</a></li>
        {% endif %}
        <li class="page-item disabled"><a class="page-link">Page {{ pag.page }} of {{ pag.pages }}</a></li>
        {% if pag.has_next %}
        <li class="page-item"><a class="page-link" href="?page={{ pag.next_num }}">Next</a></li>
        {% endif %}
      </ul>
    </nav>

    {% endblock %}
    """, recipes=recipes, pag=pag, base=BASE_HTML, adsense_client=app.config['ADSENSE_CLIENT_ID'], year=datetime.utcnow().year)

# --- Recipe detail with A/B testing, caching, sponsorship label, JSON-LD ---
@app.route('/recipe/<int:recipe_id>')
def recipe_detail(recipe_id):
    cache_key = f'recipe:{recipe_id}'
    r = cache.get(cache_key)
    if not r:
        r = Recipe.query.get_or_404(recipe_id)
        cache.set(cache_key, r, timeout=60*10)
    # increment view counter (non-blocking in production with background worker)
    try:
        Recipe.query.filter_by(id=recipe_id).update({'views': Recipe.views + 1})
        db.session.commit()
    except Exception:
        db.session.rollback()

    # A/B variant
    variant = choose_ab_variant(r)
    title = r.title if variant=='A' else (r.alt_title or r.title)

    # Record click if coming from variant click param
    if request.args.get('ab_click') == '1':
        evt = ABTestEvent(recipe_id=recipe_id, variant=variant, event='click', ip=request.remote_addr, user_agent=request.headers.get('User-Agent'))
        db.session.add(evt)
        db.session.commit()

    ingredients = json.loads(r.ingredients)
    steps = json.loads(r.steps)

    jsonld = {
        "@context": "https://schema.org/",
        "@type": "Recipe",
        "name": title,
        "image": [r.image_url] if r.image_url else [],
        "recipeIngredient": ingredients,
        "recipeInstructions": [{'@type':'HowToStep','text':s} for s in steps],
        "recipeCategory": r.category,
        "recipeCuisine": r.cuisine,
        "totalTime": f"PT{(r.prep_time or 0) + (r.cook_time or 0)}M",
        "recipeYield": f"{r.servings} servings"
    }

    resp = make_response(render_template_string("""
    {% extends base %}
    {% block content %}
    <div class="row">
      <div class="col-md-8">
        {% if r.sponsored %}
          <div class="p-2 mb-2 bg-light border"><small class="text-muted">Sponsored content — {{ r.sponsor_label or 'Brand partnership' }}</small></div>
        {% endif %}
        <h1>{{ title }}</h1>
        <p class="text-muted">{{ r.short_description }}</p>
        {% if r.image_url %}<img src="{{ r.image_url }}" class="img-fluid mb-3" alt="{{ title }}">{% endif %}

        <div class="ad-slot mb-3">AD: In-article 728x90 — replace with responsive ad unit</div>

        <h4>Ingredients</h4>
        <ul>
          {% for ing in ingredients %}
          <li>{{ ing }}</li>
          {% endfor %}
        </ul>

        <h4>Instructions</h4>
        <ol>
          {% for s in steps %}
          <li>{{ s }}</li>
          {% endfor %}
        </ol>

        {% if r.affiliate_url %}
        <div class="my-3 p-3 border rounded bg-light">
          <strong>Buy ingredients & tools:</strong>
          <p><a href="{{ r.affiliate_url }}?utm_source=site&utm_medium=affiliate" target="_blank" class="btn btn-outline-primary">Shop now</a> (affiliate)</p>
        </div>
        {% endif %}

        <p>Share: <a href="https://twitter.com/intent/tweet?text={{ title }}">Twitter</a> · <a href="https://www.facebook.com/sharer/sharer.php?u={{ request.url }}">Facebook</a></p>

      </div>
      <div class="col-md-4">
        <div class="ad-slot">AD: Sticky sidebar 300x600</div>
        <div class="card">
          <div class="card-body">
            <h5>Recipe details</h5>
            <p>Prep: {{ r.prep_time }} min<br>Cook: {{ r.cook_time }} min<br>Serves: {{ r.servings }}</p>
            <p>Diet: {% if r.vegan %}Vegan{% elif r.vegetarian %}Vegetarian{% else %}—{% endif %}</p>
          </div>
        </div>
      </div>
    </div>
    <script type="application/ld+json">{{ jsonld|tojson }}</script>
    {% endblock %}
    """, r=r, title=title, ingredients=ingredients, steps=steps, base=BASE_HTML, jsonld=jsonld, adsense_client=app.config['ADSENSE_CLIENT_ID'], year=datetime.utcnow().year))

    # set A/B cookie if not present
    cookie_name = f'ab_recipe_{r.id}'
    if not request.cookies.get(cookie_name):
        resp.set_cookie(cookie_name, variant, max_age=60*60*24*30)

    return resp

# --- Search redirect ---
@app.route('/search')
def search():
    q = request.args.get('q','')
    if not q:
        return redirect(url_for('index'))
    return redirect(url_for('index', q=q))

# --- Newsletter subscribe with SendGrid example ---
@app.route('/subscribe', methods=['POST'])
def subscribe():
    email = request.form.get('email')
    if not email:
        abort(400)
    existing = Subscriber.query.filter_by(email=email).first()
    if existing:
        return 'Already subscribed', 200
    s = Subscriber(email=email)
    db.session.add(s)
    db.session.commit()
    # send welcome email via SendGrid (if configured)
    if app.config.get('SENDGRID_API_KEY'):
        try:
            from sendgrid import SendGridAPIClient
            from sendgrid.helpers.mail import Mail
            message = Mail(from_email='hello@tastytop.example', to_emails=email, subject='Welcome to TastyTop', html_content='<strong>Thanks for subscribing — enjoy our top recipes!</strong>')
            sg = SendGridAPIClient(app.config.get('SENDGRID_API_KEY'))
            sg.send(message)
        except Exception as e:
            app.logger.exception('SendGrid send failed')
    return 'Subscribed. Check your email for confirmation.'

# --- Admin routes: login, logout, dashboard, add recipe, CSV import ---
@app.route('/admin/login', methods=['GET','POST'])
def admin_login():
    form = LoginForm()
    if form.validate_on_submit():
        user = User.query.filter_by(email=form.email.data).first()
        if user and check_password_hash(user.password_hash, form.password.data):
            login_user(user, remember=form.remember.data)
            return redirect(url_for('admin_dashboard'))
        flash('Invalid email or password')
    return render_template_string("""
    {% extends base %}
    {% block content %}
    <div class="row"><div class="col-md-6 offset-md-3">
      <h3>Admin login</h3>
      <form method="post">
        {{ form.hidden_tag() }}
        <div class="mb-2">{{ form.email.label }}{{ form.email(class_='form-control') }}</div>
        <div class="mb-2">{{ form.password.label }}{{ form.password(class_='form-control') }}</div>
        <div class="mb-2">{{ form.remember() }} {{ form.remember.label }}</div>
        <div class="mb-2">{{ form.submit(class_='btn btn-primary') }}</div>
      </form>
    </div></div>
    {% endblock %}
    """, form=form, base=BASE_HTML, adsense_client=app.config['ADSENSE_CLIENT_ID'], year=datetime.utcnow().year)

@app.route('/admin/logout')
@login_required
def admin_logout():
    logout_user()
    return redirect(url_for('index'))

@app.route('/admin')
@login_required
@admin_required
def admin_dashboard():
    total = Recipe.query.count()
    subs = Subscriber.query.count()
    return render_template_string("""
    {% extends base %}
    {% block content %}
    <h2>Admin dashboard</h2>
    <p>Recipes: {{ total }} · Subscribers: {{ subs }}</p>
    <a class="btn btn-success" href="/admin/new">Add recipe</a>
    <a class="btn btn-secondary" href="/admin/import">Import CSV</a>
    <a class="btn btn-info" href="/admin/export">Export CSV</a>
    {% endblock %}
    """, total=total, subs=subs, base=BASE_HTML, adsense_client=app.config['ADSENSE_CLIENT_ID'], year=datetime.utcnow().year)

# Simple add recipe form + endpoint (for brevity it's a raw form)
@app.route('/admin/new', methods=['GET','POST'])
@login_required
@admin_required
def admin_new():
    if request.method=='POST':
        payload = request.form.to_dict()
        ingredients = request.form.get('ingredients','').split('
')
        steps = request.form.get('steps','').split('
')
        image = request.files.get('image')
        image_url = None
        if image and app.config.get('S3_BUCKET') and boto3:
            filename = f"images/{datetime.utcnow().strftime('%Y%m%d%H%M%S')}_{image.filename}"
            image_url = save_image_to_s3(image.stream, filename)
        elif image:
            # fallback to local save (dev only)
            path = os.path.join('uploads', image.filename)
            os.makedirs('uploads', exist_ok=True)
            image.save(path)
            image_url = url_for('static', filename=f'uploads/{image.filename}', _external=True)
        r = Recipe(
            title=payload.get('title'),
            alt_title=payload.get('alt_title'),
            category=payload.get('category','dinner'),
            cuisine=payload.get('cuisine'),
            short_description=payload.get('short_description') or generate_appetizing_description(payload.get('title'), payload.get('cuisine'), payload.get('category')),
            description=payload.get('description'),
            ingredients=json.dumps([i for i in ingredients if i.strip()]),
            steps=json.dumps([s for s in steps if s.strip()]),
            prep_time=int(payload.get('prep_time') or 0),
            cook_time=int(payload.get('cook_time') or 0),
            servings=int(payload.get('servings') or 1),
            vegan=bool(payload.get('vegan')),
            vegetarian=bool(payload.get('vegetarian')),
            gluten_free=bool(payload.get('gluten_free')),
            dairy_free=bool(payload.get('dairy_free')),
            diet_tags=payload.get('diet_tags'),
            calories=int(payload.get('calories') or 0) if payload.get('calories') else None,
            image_url=image_url,
            sponsored=bool(payload.get('sponsored')),
            sponsor_label=payload.get('sponsor_label'),
            affiliate_url=payload.get('affiliate_url')
        )
        db.session.add(r)
        db.session.commit()
        flash('Recipe added')
        return redirect(url_for('admin_dashboard'))

    return render_template_string("""
    {% extends base %}
    {% block content %}
    <h3>Add new recipe</h3>
    <form method="post" enctype="multipart/form-data">
      <div class="mb-2"><input class="form-control" name="title" placeholder="Title"></div>
      <div class="mb-2"><input class="form-control" name="alt_title" placeholder="Alt title (A/B)"></div>
      <div class="mb-2"><input class="form-control" name="category" placeholder="Category"></div>
      <div class="mb-2"><input class="form-control" name="cuisine" placeholder="Cuisine"></div>
      <div class="mb-2"><input class="form-control" name="short_description" placeholder="Short description"></div>
      <div class="mb-2"><textarea class="form-control" name="ingredients" placeholder="Ingredients, one per line"></textarea></div>
      <div class="mb-2"><textarea class="form-control" name="steps" placeholder="Steps, one per line"></textarea></div>
      <div class="mb-2"><input class="form-control" name="image" type="file"></div>
      <div class="mb-2"><button class="btn btn-primary">Add</button></div>
    </form>
    {% endblock %}
    """, base=BASE_HTML, adsense_client=app.config['ADSENSE_CLIENT_ID'], year=datetime.utcnow().year)

# CSV import for bulk upload (expects columns matching our fields)
@app.route('/admin/import', methods=['GET','POST'])
@login_required
@admin_required
def admin_import():
    if request.method=='POST':
        f = request.files.get('file')
        if not f:
            flash('No file uploaded')
            return redirect(url_for('admin_import'))
        stream = io.StringIO(f.stream.read().decode('utf-8'))
        reader = csv.DictReader(stream)
        count = 0
        for row in reader:
            # minimal mapping, expect ingredients and steps to be pipe-separated
            ingredients = row.get('ingredients','').split('|')
            steps = row.get('steps','').split('|')
            r = Recipe(
                title=row.get('title') or f"Untitled {random.randint(1,9999)}",
                alt_title=row.get('alt_title'),
                category=row.get('category','dinner'),
                cuisine=row.get('cuisine'),
                short_description=row.get('short_description'),
                description=row.get('description'),
                ingredients=json.dumps([i.strip() for i in ingredients if i.strip()]),
                steps=json.dumps([s.strip() for s in steps if s.strip()]),
                prep_time=int(row.get('prep_time') or 0),
                cook_time=int(row.get('cook_time') or 0),
                servings=int(row.get('servings') or 1),
                vegan=row.get('vegan','').lower() in ['1','true','yes'],
                vegetarian=row.get('vegetarian','').lower() in ['1','true','yes'],
                gluten_free=row.get('gluten_free','').lower() in ['1','true','yes'],
                dairy_free=row.get('dairy_free','').lower() in ['1','true','yes'],
                diet_tags=row.get('diet_tags'),
                calories=int(row.get('calories') or 0) if row.get('calories') else None,
                image_url=row.get('image_url'),
                sponsored=row.get('sponsored','').lower() in ['1','true','yes'],
                sponsor_label=row.get('sponsor_label'),
                affiliate_url=row.get('affiliate_url')
            )
            db.session.add(r)
            count += 1
            if count % 100 == 0:
                db.session.commit()
        db.session.commit()
        flash(f'Imported {count} recipes')
        return redirect(url_for('admin_dashboard'))
    return render_template_string("""
    {% extends base %}
    {% block content %}
    <h3>Import CSV</h3>
    <p>CSV columns: title,alt_title,category,cuisine,short_description,description,ingredients (pipe |),steps (pipe |),prep_time,cook_time,servings,vegan,vegetarian,gluten_free,dairy_free,diet_tags,calories,image_url,sponsored,sponsor_label,affiliate_url</p>
    <form method="post" enctype="multipart/form-data">
      <input type="file" name="file">
      <button class="btn btn-primary">Upload CSV</button>
    </form>
    {% endblock %}
    """, base=BASE_HTML, adsense_client=app.config['ADSENSE_CLIENT_ID'], year=datetime.utcnow().year)

@app.route('/admin/export')
@login_required
@admin_required
def admin_export():
    recipes = Recipe.query.all()
    si = io.StringIO()
    writer = csv.writer(si)
    writer.writerow(['id','title','category','cuisine','short_description','ingredients','steps','image_url','sponsored'])
    for r in recipes:
        writer.writerow([r.id, r.title, r.category, r.cuisine, r.short_description, r.ingredients, r.steps, r.image_url, r.sponsored])
    output = make_response(si.getvalue())
    output.headers["Content-Disposition"] = "attachment; filename=recipes_export.csv"
    output.headers["Content-type"] = "text/csv"
    return output

# --- Sitemap and RSS (same as before) ---
@app.route('/sitemap.xml')
def sitemap():
    recipes = Recipe.query.order_by(Recipe.created_at.desc()).limit(5000).all()
    urls = [url_for('recipe_detail', recipe_id=r.id, _external=True) for r in recipes]
    sitemap_xml = ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for u in urls:
        sitemap_xml.append('<url><loc>{}</loc></url>'.format(u))
    sitemap_xml.append('</urlset>')
    return app.response_class('
'.join(sitemap_xml), mimetype='application/xml')

@app.route('/feed.xml')
def feed():
    recipes = Recipe.query.order_by(Recipe.views.desc()).limit(10).all()
    items = []
    for r in recipes:
        items.append(f"<item><title>{r.title}</title><link>{url_for('recipe_detail', recipe_id=r.id, _external=True)}</link><description>{r.short_description}</description></item>")
    rss = f"""<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel><title>TastyTop - Top 10</title>{''.join(items)}</channel></rss>"""
    return app.response_class(rss, mimetype='application/xml')

# --- Headless JSON API endpoints for React front-end or partners ---
@app.route('/api/recipes')
def api_recipes():
    page = int(request.args.get('page',1))
    per_page = int(request.args.get('per_page',24))
    pag = Recipe.query.order_by(Recipe.views.desc()).paginate(page=page, per_page=per_page, error_out=False)
    data = []
    for r in pag.items:
        data.append({'id':r.id,'title':r.title,'short_description':r.short_description,'image_url':r.image_url,'sponsored':r.sponsored})
    return jsonify({'total':pag.total,'page':pag.page,'pages':pag.pages,'data':data})

@app.route('/api/recipe/<int:recipe_id>')
def api_recipe(recipe_id):
    r = Recipe.query.get_or_404(recipe_id)
    return jsonify({'id':r.id,'title':r.title,'description':r.description,'ingredients':json.loads(r.ingredients),'steps':json.loads(r.steps),'image_url':r.image_url,'sponsored':r.sponsored})

# --- Utilities: create initial admin user and seed sample data ---
@app.cli.command('initdb')
def initdb():
    db.create_all()
    print('DB created')

@app.cli.command('seed')
def seed_command():
    # create admin user
    if not User.query.filter_by(email='admin@example.com').first():
        u = User(email='admin@example.com', password_hash=generate_password_hash('password'), is_admin=True)
        db.session.add(u)
    # seed recipes if empty
    if Recipe.query.count() == 0:
        sample_ing = [['2 cups flour','1 cup sugar','1/2 cup butter','2 eggs'],['1 lb chicken','2 tbsp olive oil','salt','pepper','1 lemon'],['2 bananas','1 cup oats','1/2 cup milk','1 tbsp honey']]
        sample_steps = [['Preheat oven to 180C.','Mix ingredients.','Bake for 25 minutes.'],['Season the meat.','Sear on medium heat for 5 min per side.','Finish in oven until cooked.']]
        for i in range(300):
            cat = random.choice(['dessert','dinner','breakfast','snack','vegan','vegetarian'])
            cuisine = random.choice(['Italian','Mexican','Indian','French','Japanese','Mediterranean','Middle Eastern'])
            title = f"{random.choice(ADJECTIVES).title()} {cuisine} {cat.title()} #{i+1}"
            r = Recipe(title=title, alt_title=title + ' — twist', category=cat, cuisine=cuisine, short_description=generate_appetizing_description(title, cuisine, cat), description='Full recipe', ingredients=json.dumps(random.choice(sample_ing)), steps=json.dumps(random.choice(sample_steps)), prep_time=random.randint(5,30), cook_time=random.randint(5,90), servings=random.randint(1,8), vegan=(cat=='vegan'), vegetarian=(cat in ['vegetarian','vegan']), gluten_free=random.choice([True,False]), dairy_free=random.choice([True,False]), diet_tags='keto' if random.random()<0.2 else '', calories=random.randint(150,800))
            db.session.add(r)
        db.session.commit()
        print('Seeded DB with sample recipes and admin user (admin@example.com / password)')
    else:
        print('DB already has recipes')

# --- Deployment notes (also printed) ---
DEPLOY_NOTES = """
Deployment checklist:
- Use a managed database (Postgres) and set DATABASE_URL environment variable.
- Configure REDIS_URL for caching and set up Flask-Caching to use Redis for performance.
- Configure S3 credentials and S3_BUCKET for image hosting; serve images through CloudFront or another CDN.
- Set ADSENSE_CLIENT_ID to your AdSense publisher ID and replace ad-slot placeholders with real responsive ad units.
- Replace SendGrid API key and update sender address.
- Serve the app behind NGINX with gunicorn and enable HTTPS (Let's Encrypt).
- Use a background worker (Celery/RQ) to handle heavy tasks (incrementing views, sending emails, image processing).
- Add rate limiting and WAF to protect form endpoints and admin routes.
- Ensure GDPR/CCPA compliance: privacy policy, cookie consent, and opt-out links for tracking/ads.
"""

@app.route('/deploy_notes')
def deploy_notes():
    return '<pre>' + DEPLOY_NOTES + '</pre>'

# --- Run ---
if __name__ == '__main__':
    if not os.path.exists('recipes.db') and 'sqlite' in app.config['SQLALCHEMY_DATABASE_URI']:
        db.create_all()
        # auto-seed a small sample
        from click import echo
        echo('Creating DB and seeding sample data...')
        ctx = app.test_request_context()
        ctx.push()
        try:
            seed_command()
        finally:
            ctx.pop()
    print('Ready — run with environment variables set for production')
    app.run(debug=True)

# --- Final monetization & marketing suggestions (keep as code comments) ---
# 1) Ads: use a mix of header leaderboard, in-article responsive ads, and sticky sidebar units. Use lazy loading for ads.
# 2) Affiliates: provide "Shop the pantry" affiliate bundles and track conversions with UTM tags. Rotate affiliate partners.
# 3) Sponsors: offer sponsored recipe slots with "Sponsored" label and a premium placement on the homepage.
# 4) Email & Push: build segmented email lists (vegans, desserts, quick meals) and offer sponsored placements in newsletters.
# 5) SEO: create hundreds of long-tail landing pages ("Best Italian Desserts — top 100") and use JSON-LD for rich results.
# 6) Growth loops: add printable recipe cards, one-click shopping lists, and partner with grocery/delivery services for referral revenue.

# Environment example (bash):
# export DATABASE_URL=postgresql://user:pass@host:5432/dbname
# export SECRET_KEY='replace-with-strong-secret'
# export ADSENSE_CLIENT_ID='ca-pub-XXXXXXXXXXXXX'
# export SENDGRID_API_KEY='SG.xxxxxx'
# export S3_BUCKET='mybucket'
# export S3_REGION='eu-west-1'
# export S3_ACCESS_KEY='AKIA...'
# export S3_SECRET_KEY='...'

