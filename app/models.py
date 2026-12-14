from datetime import datetime
import re
import unicodedata
from flask_sqlalchemy import SQLAlchemy

def _normalize_team_key(name):
    if not name:
        return ''
    key = re.sub(r'\s+', ' ', name.strip().lower())
    key = key.replace('.', '')
    key = re.sub(r'\s+(national team|nazionale)$', '', key)
    return key.strip()

NATIONAL_TEAM_PAIRS = [
    ('Italy', 'Italia'),
    ('England', 'Inghilterra'),
    ('France', 'Francia'),
    ('Germany', 'Germania'),
    ('Spain', 'Spagna'),
    ('Portugal', 'Portogallo'),
    ('Brazil', 'Brasile'),
    ('Argentina', 'Argentina'),
    ('Netherlands', 'Paesi Bassi'),
    ('Belgium', 'Belgio'),
    ('United States', 'Stati Uniti'),
    ('United States of America', 'Stati Uniti'),
    ('USA', 'Stati Uniti'),
    ('U.S.A.', 'Stati Uniti'),
    ('Mexico', 'Messico'),
    ('Uruguay', 'Uruguay'),
    ('Colombia', 'Colombia'),
    ('Chile', 'Cile'),
    ('Croatia', 'Croazia'),
    ('Serbia', 'Serbia'),
    ('Switzerland', 'Svizzera'),
    ('Austria', 'Austria'),
    ('Denmark', 'Danimarca'),
    ('Sweden', 'Svezia'),
    ('Norway', 'Norvegia'),
    ('Poland', 'Polonia'),
    ('Czech Republic', 'Repubblica Ceca'),
    ('Turkey', 'Turchia'),
    ('Greece', 'Grecia'),
    ('Russia', 'Russia'),
    ('Ukraine', 'Ucraina'),
    ('Japan', 'Giappone'),
    ('South Korea', 'Corea del Sud'),
    ('China', 'Cina'),
    ('Australia', 'Australia'),
    ('Morocco', 'Marocco'),
    ('Algeria', 'Algeria'),
    ('Tunisia', 'Tunisia'),
    ('Egypt', 'Egitto'),
    ('Nigeria', 'Nigeria'),
    ('Ghana', 'Ghana'),
    ('Cameroon', 'Camerun'),
    ("Cote d'Ivoire", "Costa d'Avorio"),
    ('Ivory Coast', "Costa d'Avorio"),
    ('Senegal', 'Senegal'),
]

NATIONAL_TEAM_MAP = {}
for en_name, it_name in NATIONAL_TEAM_PAIRS:
    NATIONAL_TEAM_MAP[_normalize_team_key(en_name)] = it_name
    NATIONAL_TEAM_MAP[_normalize_team_key(it_name)] = it_name

NATIONAL_TEAMS = [it_name for _, it_name in NATIONAL_TEAM_PAIRS]

def map_national_team(name):
    if not name:
        return name
    return NATIONAL_TEAM_MAP.get(_normalize_team_key(name), name)

db = SQLAlchemy()

class Shirt(db.Model):
    __tablename__ = 'shirts'
    
    id = db.Column(db.Integer, primary_key=True)
    product_code = db.Column(db.Integer, unique=True, nullable=False, index=True)
    player_name = db.Column(db.String(100), nullable=True)
    brand = db.Column(db.String(100), nullable=False)
    squadra = db.Column(db.String(100), nullable=False)
    campionato = db.Column(db.String(100), nullable=False)
    taglia = db.Column(db.String(10), nullable=False)
    colore = db.Column(db.String(50), nullable=False)
    stagione = db.Column(db.String(20), nullable=False)
    tipologia = db.Column(db.String(50), nullable=True)
    type = db.Column(db.String(50), nullable=True)
    maniche = db.Column(db.String(50), nullable=True)
    player_issued = db.Column(db.Boolean, default=False)
    nazionale = db.Column(db.Boolean, default=False)
    prezzo_pagato = db.Column(db.Float, nullable=True)
    internal_price = db.Column(db.Numeric(10, 2), nullable=True)
    public_price = db.Column(db.Numeric(10, 2), nullable=True)
    price_currency = db.Column(db.String(3), nullable=False, default='GBP', server_default='GBP')
    condition_rating = db.Column(db.Integer, nullable=True)
    condition_notes = db.Column(db.Text, nullable=True)
    condition_notes_ita = db.Column(db.Text, nullable=True)
    shipping_weight_grams = db.Column(db.Integer, nullable=True)
    dimensions = db.Column(db.Text, nullable=True)
    __table_args__ = (db.CheckConstraint('condition_rating BETWEEN 1 AND 10', name='ck_shirts_condition_rating'),)
    sold = db.Column(db.Boolean, nullable=False, default=False)
    descrizione = db.Column(db.Text, nullable=True)
    descrizione_ita = db.Column(db.Text, nullable=True)
    vinted_uk_url = db.Column(db.String(2048), nullable=True)
    vinted_eu_url = db.Column(db.String(2048), nullable=True)
    status = db.Column(db.String(20), default='active')
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    
    images = db.relationship('ShirtImage', backref='shirt', cascade='all, delete-orphan', lazy=True)

    @property
    def display_name(self):
        """Generate display name with player name first if present"""
        parts = []
        if self.player_name:
            parts.append(self.player_name)
        if self.maniche:
            parts.append(self.maniche)
        parts.append(self.squadra)
        if self.tipologia:
            parts.append(self.tipologia)
        parts.append(self.type or 'Shirt')
        parts.append(self.stagione + '*' if self.player_issued else self.stagione)
        return ' '.join([p for p in parts if p])

    @property
    def team_display_name(self):
        return self.squadra

    @property
    def cover_image(self):
        cover = next((image for image in self.images if image.is_cover), None)
        if not cover and self.images:
            return self.images[0]
        return cover

    @property
    def slug(self):
        base = self.display_name or ""
        normalized = unicodedata.normalize("NFKD", base)
        ascii_text = normalized.encode("ascii", "ignore").decode("ascii")
        slug = re.sub(r"[^a-zA-Z0-9]+", "-", ascii_text.lower()).strip("-")
        return slug or str(self.id)

    @property
    def is_sold(self):
        return bool(self.sold)

    @is_sold.setter
    def is_sold(self, value):
        self.sold = bool(value)

    def to_dict(self):
        return {
            'id': self.id,
            'product_code': self.product_code,
            'player_name': self.player_name,
            'brand': self.brand,
            'squadra': self.squadra,
            'campionato': self.campionato,
            'taglia': self.taglia,
            'colore': self.colore,
            'stagione': self.stagione,
            'tipologia': self.tipologia,
            'type': self.type,
            'maniche': self.maniche,
            'player_issued': self.player_issued,
            'nazionale': self.nazionale,
            'prezzo_pagato': self.prezzo_pagato,
            'public_price': str(self.public_price) if self.public_price is not None else None,
            'price_currency': self.price_currency,
            'condition_rating': self.condition_rating,
            'condition_notes': self.condition_notes,
            'dimensions': self.dimensions,
            'sold': self.sold,
            'is_sold': self.is_sold,
            'descrizione': self.descrizione,
            'descrizione_ita': self.descrizione_ita,
            'vinted_uk_url': self.vinted_uk_url,
            'vinted_eu_url': self.vinted_eu_url,
            'status': self.status,
            'created_at': self.created_at.isoformat() if self.created_at else None,
        }

class ShirtImage(db.Model):
    __tablename__ = 'shirt_images'
    
    id = db.Column(db.Integer, primary_key=True)
    shirt_id = db.Column(db.Integer, db.ForeignKey('shirts.id'), nullable=False)
    file_path = db.Column(db.String(255), nullable=False)
    is_cover = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class StorePage(db.Model):
    __tablename__ = 'store_pages'

    id = db.Column(db.Integer, primary_key=True)
    slug = db.Column(db.String(100), nullable=False, unique=True)
    title_en = db.Column(db.String(160), nullable=False)
    title_it = db.Column(db.String(160), nullable=False, default='')
    body_en = db.Column(db.Text, nullable=False, default='')
    body_it = db.Column(db.Text, nullable=False, default='')
    published = db.Column(db.Boolean, nullable=False, default=False)
    position = db.Column(db.Integer, nullable=False, default=0)


class PaymentOrder(db.Model):
    __tablename__ = 'payment_orders'

    id = db.Column(db.String(32), primary_key=True)
    shirt_id = db.Column(db.Integer, db.ForeignKey('shirts.id'), nullable=False, index=True)
    # Unique, nullable reservation: released only after Stripe confirms expiration.
    # Paid orders retain the reservation to prevent accidental resale.
    active_shirt_id = db.Column(db.Integer, unique=True, nullable=True)
    product_name = db.Column(db.String(500), nullable=False)
    product_code = db.Column(db.Integer, nullable=False)
    amount_subtotal = db.Column(db.Integer, nullable=False)
    shipping_amount = db.Column(db.Integer, nullable=False)
    currency = db.Column(db.String(3), nullable=False)
    status = db.Column(db.String(20), nullable=False, default='creating')
    checkout_session_id = db.Column(db.String(255), unique=True, nullable=True)
    checkout_params = db.Column(db.JSON, nullable=False)
    payment_intent_id = db.Column(db.String(255), nullable=True)
    customer_email = db.Column(db.String(800), nullable=True)
    customer_name = db.Column(db.String(255), nullable=True)
    shipping_details = db.Column(db.JSON, nullable=True)
    amount_total = db.Column(db.Integer, nullable=True)
    livemode = db.Column(db.Boolean, nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    paid_at = db.Column(db.DateTime, nullable=True)
    shipping_carrier = db.Column(db.String(100), nullable=True)
    tracking_url = db.Column(db.String(2048), nullable=True)
    dispatched_at = db.Column(db.DateTime, nullable=True)
    tracking_email_state = db.Column(db.String(20), nullable=False, default='draft')
    tracking_email_sent_at = db.Column(db.DateTime, nullable=True)
    tracking_email_started_at = db.Column(db.DateTime, nullable=True)
    tracking_email_fingerprint = db.Column(db.String(64), nullable=True)
    tracking_email_error = db.Column(db.String(255), nullable=True)
    confirmation_email_state = db.Column(db.String(20), nullable=False, default='pending')
    confirmation_email_sent_at = db.Column(db.DateTime, nullable=True)
    confirmation_email_error = db.Column(db.String(255), nullable=True)
    items = db.relationship('PaymentOrderItem', backref='order', lazy='select',
                            order_by='PaymentOrderItem.shirt_id', cascade='all, delete-orphan')

    @property
    def tracking_send_stale(self):
        return self.tracking_email_state == 'sending' and (
            self.tracking_email_started_at is None
            or (datetime.utcnow() - self.tracking_email_started_at).total_seconds() > 300)


class PaymentOrderItem(db.Model):
    __tablename__ = 'payment_order_items'

    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.String(32), db.ForeignKey('payment_orders.id'), nullable=False, index=True)
    shirt_id = db.Column(db.Integer, db.ForeignKey('shirts.id'), nullable=False)
    active_shirt_id = db.Column(db.Integer, nullable=True, unique=True)
    product_name = db.Column(db.String(500), nullable=False)
    product_code = db.Column(db.Integer, nullable=False)
    amount = db.Column(db.Integer, nullable=False)
    __table_args__ = (db.UniqueConstraint('order_id', 'shirt_id', name='uq_order_item_shirt'),)
