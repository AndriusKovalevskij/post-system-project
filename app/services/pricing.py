BASE_PRICE = {"S": 3.00, "M": 5.00, "L": 8.00}  # EUR
MAX_WEIGHT = {"S": 2, "M": 10, "L": 30}  # kg
PER_KG = 0.40
PER_100_KM = 1.00


def calculate_price(size: str, weight_kg: float, total_km: float) -> float:
    price = BASE_PRICE[size] + PER_KG * weight_kg + PER_100_KM * total_km / 100
    return round(price, 2)