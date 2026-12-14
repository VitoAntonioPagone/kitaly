"""Kitaly's UK tracked delivery tariff. Amounts are in GBP minor units."""
from dataclasses import dataclass


UK_COUNTRY = 'GB'
UK_FREE_SUBTOTAL = 7500
UK_RATE = 450


@dataclass(frozen=True)
class DeliveryRate:
    amount: int
    days: tuple
    service: str


def delivery_rate(country, subtotal, weight_grams=None):
    if country != UK_COUNTRY:
        return None
    return DeliveryRate(0 if subtotal >= UK_FREE_SUBTOTAL else UK_RATE, (2, 3), 'Royal Mail Tracked 48')
