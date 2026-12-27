import requests
import random
import time
import os
from datetime import datetime, timedelta, timezone
from faker import Faker

# ==========================================
# 1. 基础配置（凭证从 GitHub Secrets 读取）
# ==========================================
STORE_PREFIX = os.environ.get("STORE_PREFIX")
CLIENT_ID = os.environ.get("CLIENT_ID")
CLIENT_SECRET = os.environ.get("CLIENT_SECRET")
API_VERSION = "2026-01"
BASE_URL = f"https://{STORE_PREFIX}.myshopify.com/admin/api/{API_VERSION}"
HEADERS = {"Content-Type": "application/json"}
fake = Faker('en_US')

# 13-week 现金流项目参数（配合 60 分钟 timeout，夜里跑 5 次约 250 单）
WEEKS_BACK = 16
TOTAL_ORDERS_TO_GENERATE = 2
SLEEP_SECONDS = 25
FREE_SHIPPING_THRESHOLD = 500.0  # 满 $500 包邮

# 流量来源池：用于后续与 Google Ads / GA4 做关联对账
TRAFFIC_SOURCES = [
    ("google_cpc", "US_Search_ErgoChair_Brand", 0.35),
    ("google_cpc", "US_Shopping_AllProducts", 0.20),
    ("organic", "seo_search", 0.30),
    ("direct", "none", 0.15),
]

# 10 个美国核心州池：(州缩写, 州全称, 典型城市, 邮编前缀, 综合销售税率, 权重)
US_STATES = [
    ("CA", "California", "San Francisco", "941", 0.0825, 0.20),
    ("NY", "New York", "New York", "100", 0.08875, 0.16),
    ("TX", "Texas", "Austin", "787", 0.0825, 0.15),
    ("FL", "Florida", "Miami", "331", 0.0600, 0.11),
    ("WA", "Washington", "Seattle", "981", 0.0650, 0.09),
    ("IL", "Illinois", "Chicago", "606", 0.0625, 0.08),
    ("MA", "Massachusetts", "Boston", "021", 0.0625, 0.06),
    ("NJ", "New Jersey", "Newark", "071", 0.06625, 0.05),
    ("OR", "Oregon", "Portland", "972", 0.0000, 0.05),     # 免税州
    ("DE", "Delaware", "Wilmington", "198", 0.0000, 0.05), # 免税州
]

def get_access_token():
    auth_url = f"https://{STORE_PREFIX}.myshopify.com/admin/oauth/access_token"
    payload = {
        "grant_type": "client_credentials",
        "client_id": CLIENT_ID,
        "client_secret": CLIENT_SECRET
    }
    response = requests.post(auth_url, data=payload, timeout=30)
    if response.status_code == 200:
        return response.json().get("access_token")
    else:
        raise Exception(f"❌ 换取 Token 失败: {response.text}")

def get_all_variants():
    url = f"{BASE_URL}/variants.json?limit=250"
    response = requests.get(url, headers=HEADERS, timeout=30)
    if response.status_code == 200:
        variants = response.json().get('variants', [])
        if not variants:
            raise Exception("❌ 店铺里没有可用商品变体 (variants)")
        return [
            {
                "variant_id": v['id'],
                "price": float(v['price']),
                "title": v['title']
            }
            for v in variants
        ]
    else:
        raise Exception(f"❌ 获取商品失败: {response.text}")

def pick_state():
    weights = [s[5] for s in US_STATES]
    return random.choices(US_STATES, weights=weights, k=1)[0]

def generate_customer_and_address():
    company = fake.company()
    first_name = fake.first_name()
    last_name = fake.last_name()
    clean_domain = ''.join(c for c in company.split(',')[0].split(' ')[0].lower() if c.isalnum()) or "example"
    phone = f"+1{random.randint(2000000000, 9999999999)}"

    state_code, state_name, city, zip_prefix, tax_rate, _ = pick_state()
    zip_code = f"{zip_prefix}{random.randint(10, 99)}"

    customer = {
        "first_name": first_name,
        "last_name": last_name,
        "email": f"{first_name.lower()}.{last_name.lower()}@{clean_domain}.com",
        "phone": phone
    }

    address = {
        "first_name": first_name,
        "last_name": last_name,
        "company": company,
        "address1": fake.street_address(),
        "city": city,
        "province": state_name,
        "province_code": state_code,
        "country": "United States",
        "country_code": "US",
        "zip": zip_code,
        "phone": phone
    }

    return customer, address, state_code, tax_rate

def pick_traffic_source():
    sources = [(s[0], s[1]) for s in TRAFFIC_SOURCES]
    weights = [s[2] for s in TRAFFIC_SOURCES]
    return random.choices(sources, weights=weights, k=1)[0]

def build_discount(subtotal):
    """30% 订单触发折扣，且折扣类型呈非均匀真实分布"""
    if random.random() >= 0.30:
        return [], 0.0

    promo_type = random.choices(
        ["WELCOME10", "SAVE25", "BULK_TIER", "VIP20"],
        weights=[0.45, 0.25, 0.20, 0.10],
        k=1
    )[0]

    if promo_type == "SAVE25" and subtotal >= 150.0:
        code, amt = "SAVE25", 25.00
    elif promo_type == "BULK_TIER":
        if subtotal >= 400.0:
            code, amt = "BULK15", round(subtotal * 0.15, 2)
        else:
            code, amt = "OFFICE12", round(subtotal * 0.12, 2)
    elif promo_type == "VIP20":
        code, amt = "VIP20", round(subtotal * 0.20, 2)
    else:
        code, amt = "WELCOME10", round(subtotal * 0.10, 2)

    amt = min(amt, subtotal)
    return [{"code": code, "amount": f"{amt:.2f}", "type": "fixed_amount"}], amt

def build_shipping(discounted_subtotal):
    """满 $500 包邮；未满按权重收标准 ($19.99) 或加急 ($34.99) 运费"""
    if discounted_subtotal >= FREE_SHIPPING_THRESHOLD:
        return [{"title": "Free Shipping", "price": "0.00", "code": "FREE_SHIP"}], 0.0
    elif random.random() < 0.25:
        return [{"title": "Expedited Shipping", "price": "34.99", "code": "EXPEDITED"}], 34.99
    else:
        return [{"title": "Standard Shipping", "price": "19.99", "code": "STANDARD"}], 19.99

def build_tax(discounted_subtotal, state_code, tax_rate):
    """按客户所在州计算买家承担的代收销售税（免税州返回空列表）"""
    if tax_rate <= 0:
        return [], 0.0
    tax_amount = round(discounted_subtotal * tax_rate, 2)
    return [{
        "title": f"{state_code} State Tax",
        "price": f"{tax_amount:.2f}",
        "rate": tax_rate
    }], tax_amount

def weighted_recent_date(weeks_back=16):
    """生成最近 weeks_back 周内的日期，周五-周日权重略高，模拟自然电商波动"""
    end_date = datetime.now(timezone(timedelta(hours=-5)))  # 对齐美东时间 EST (-05:00)
    total_days = weeks_back * 7
    start_date = end_date - timedelta(days=total_days)

    candidate_days = [start_date + timedelta(days=i) for i in range(total_days)]
    day_weights = [1.4 if d.weekday() >= 4 else 1.0 for d in candidate_days]
    chosen_day = random.choices(candidate_days, weights=day_weights, k=1)[0]

    random_hour = random.randint(8, 22)
    random_minute = random.randint(0, 59)
    random_second = random.randint(0, 59)
    order_dt = chosen_day.replace(hour=random_hour, minute=random_minute, second=random_second, microsecond=0)
    return order_dt.isoformat()

def create_mock_order(variants_pool):
    customer, address, state_code, tax_rate = generate_customer_and_address()

    max_items = min(3, len(variants_pool))
    selected_variants = random.sample(variants_pool, random.randint(1, max_items))

    line_items = []
    subtotal = 0.0
    for v in selected_variants:
        qty = random.randint(1, 2)
        subtotal += v["price"] * qty
        line_items.append({
            "variant_id": v["variant_id"],
            "quantity": qty
        })
    subtotal = round(subtotal, 2)

    discount_codes, discount_amt = build_discount(subtotal)
    discounted_subtotal = round(max(subtotal - discount_amt, 0.0), 2)
    shipping_lines, shipping_amt = build_shipping(discounted_subtotal)
    tax_lines, tax_amt = build_tax(discounted_subtotal, state_code, tax_rate)

    f_status = "fulfilled" if random.random() < 0.92 else None
    source, campaign = pick_traffic_source()

    tags = f"B2B_Wholesale, src_{source}, state_{state_code}"
    if campaign != "none":
        tags += f", cmp_{campaign}"

    order_payload = {
        "order": {
            "email": customer["email"],
            "currency": "USD",
            "financial_status": "paid",
            "fulfillment_status": f_status,
            "processed_at": weighted_recent_date(WEEKS_BACK),
            "taxes_included": False,
            "send_receipt": False,
            "send_fulfillment_receipt": False,
            "customer": customer,
            "shipping_address": address,
            "billing_address": address,
            "line_items": line_items,
            "discount_codes": discount_codes,
            "shipping_lines": shipping_lines,
            "tax_lines": tax_lines,
            "tags": tags,
            "note_attributes": [
                {"name": "utm_source", "value": source},
                {"name": "utm_campaign", "value": campaign},
                {"name": "shipping_state", "value": state_code}
            ]
        }
    }

    response = requests.post(f"{BASE_URL}/orders.json", headers=HEADERS, json=order_payload, timeout=30)
    return response.status_code, response.text, response.json() if response.status_code == 201 else None

# ==========================================
# 主程序（适合 GitHub Actions）
# ==========================================
if __name__ == "__main__":
    print(f"=== Shopify 订单自动注入器启动 | 目标: {TOTAL_ORDERS_TO_GENERATE} 单 | 跨度: 最近 {WEEKS_BACK} 周 ===")
    HEADERS["X-Shopify-Access-Token"] = get_access_token()
    available_variants = get_all_variants()

    success_count = 0

    while success_count < TOTAL_ORDERS_TO_GENERATE:
        try:
            status_code, text, json_data = create_mock_order(available_variants)
        except requests.RequestException as e:
            print(f"⚠️ 网络请求异常，休眠 15 秒重试: {e}")
            time.sleep(15)
            continue

        if status_code == 201:
            success_count += 1
            order_info = json_data['order']
            print(
                f"[{success_count}/{TOTAL_ORDERS_TO_GENERATE}] ✅ ID: {order_info['id']} "
                f"| 日期: {order_info['processed_at'][:10]} "
                f"| 总额: ${order_info['total_price']} "
                f"| 折扣: ${order_info['total_discounts']} "
                f"| 税: ${order_info['total_tax']}"
            )
            time.sleep(SLEEP_SECONDS)

        elif "rate limit" in text.lower() or status_code == 429:
            print(f"[{success_count}/{TOTAL_ORDERS_TO_GENERATE}] ⏳ 触发限流，休眠 60 秒...")
            time.sleep(60)

        elif status_code == 401:
            print("❌ Token 过期！正在重新获取...")
            HEADERS["X-Shopify-Access-Token"] = get_access_token()

        else:
            print(f"❌ 未知错误 ({status_code})，跳过: {text[:250]}")
            time.sleep(5)

    print(f"=== 本次注入完成！共成功 {success_count} 单 ===")
