import requests
import random
import time
import os
from datetime import datetime, timedelta, timezone
from faker import Faker

# ==========================================
# 1. 基础配置（从 GitHub Secrets / Env 读取）
# ==========================================
STORE_PREFIX = os.environ.get("STORE_PREFIX")
CLIENT_ID = os.environ.get("CLIENT_ID")
CLIENT_SECRET = os.environ.get("CLIENT_SECRET")
API_VERSION = "2026-01"
BASE_URL = f"https://{STORE_PREFIX}.myshopify.com/admin/api/{API_VERSION}"
HEADERS = {"Content-Type": "application/json"}
fake = Faker('en_US')


# 13-week 现金流项目参数（可通过环境变量覆盖）
WEEKS_BACK = 16
TOTAL_ORDERS_TO_GENERATE = 60
SLEEP_SECONDS = 15

# 流量来源池：用于后续与 Google Ads / GA4 做关联对账
TRAFFIC_SOURCES = [
    ("google_cpc", "US_Search_ErgoChair_Brand", 0.35),
    ("google_cpc", "US_Shopping_AllProducts", 0.20),
    ("organic", "seo_search", 0.30),
    ("direct", "none", 0.15),
]

def get_access_token():
    auth_url = f"https://{STORE_PREFIX}.myshopify.com/admin/oauth/access_token"
    payload = {
        "grant_type": "client_credentials",
        "client_id": CLIENT_ID,
        "client_secret": CLIENT_SECRET
    }
    response = requests.post(auth_url, data=payload)
    if response.status_code == 200:
        return response.json().get("access_token")
    else:
        raise Exception(f"❌ 换取 Token 失败: {response.text}")

def get_all_variants():
    url = f"{BASE_URL}/variants.json?limit=250"
    response = requests.get(url, headers=HEADERS)
    if response.status_code == 200:
        variants = response.json().get('variants', [])
        if not variants:
            raise Exception("❌ 店铺里没有可用商品变体 (variants)")
        return [{"variant_id": v['id'], "price": v['price'], "title": v['title']} for v in variants]
    else:
        raise Exception(f"❌ 获取商品失败: {response.text}")

def generate_b2b_customer():
    company = fake.company()
    first_name = fake.first_name()
    last_name = fake.last_name()
    clean_domain = ''.join(c for c in company.split(',')[0].split(' ')[0].lower() if c.isalnum()) or "example"
    return {
        "first_name": first_name,
        "last_name": last_name,
        "email": f"{first_name.lower()}.{last_name.lower()}@{clean_domain}.com",
        "company": company,
        "phone": f"+1{random.randint(2000000000, 9999999999)}"
    }

def pick_traffic_source():
    sources = [(s[0], s[1]) for s in TRAFFIC_SOURCES]
    weights = [s[2] for s in TRAFFIC_SOURCES]
    return random.choices(sources, weights=weights, k=1)[0]

def weighted_recent_date(weeks_back=16):
    """生成最近 weeks_back 周内的日期，周五-周日权重略高，模拟自然电商波动"""
    end_date = datetime.now(timezone(timedelta(hours=-4)))  # 统一对齐美东 EDT (-04:00)
    total_days = weeks_back * 7
    start_date = end_date - timedelta(days=total_days)

    candidate_days = [start_date + timedelta(days=i) for i in range(total_days)]
    # 工作日权重 1.0，周五-周日权重 1.4
    day_weights = [1.4 if d.weekday() >= 4 else 1.0 for d in candidate_days]
    chosen_day = random.choices(candidate_days, weights=day_weights, k=1)[0]

    # 模拟白天/晚间下单高峰（08:00 - 22:00）
    random_hour = random.randint(8, 22)
    random_minute = random.randint(0, 59)
    random_second = random.randint(0, 59)
    order_dt = chosen_day.replace(hour=random_hour, minute=random_minute, second=random_second, microsecond=0)
    return order_dt.isoformat()

def create_mock_order(variants_pool):
    customer = generate_b2b_customer()
    # 防止商品池数量少于抽样数导致 ValueError
    max_items = min(3, len(variants_pool))
    selected_variants = random.sample(variants_pool, random.randint(1, max_items))
    line_items = [{"variant_id": v["variant_id"], "quantity": random.randint(1, 2)} for v in selected_variants]

    f_status = "fulfilled" if random.random() < 0.92 else None
    source, campaign = pick_traffic_source()

    tags = f"B2B_Wholesale, Auto_Generated, src_{source}"
    if campaign != "none":
        tags += f", cmp_{campaign}"

    order_payload = {
        "order": {
            "email": customer["email"],
            "financial_status": "paid",
            "fulfillment_status": f_status,
            "processed_at": weighted_recent_date(WEEKS_BACK),
            "customer": customer,
            "line_items": line_items,
            "tags": tags,
            "note_attributes": [
                {"name": "utm_source", "value": source},
                {"name": "utm_campaign", "value": campaign}
            ]
        }
    }
    response = requests.post(f"{BASE_URL}/orders.json", headers=HEADERS, json=order_payload)
    return response.status_code, response.text, response.json() if response.status_code == 201 else None

# ==========================================
# 主程序（适合 GitHub Actions）
# ==========================================
if __name__ == "__main__":
    print(f"=== Shopify 订单自动注入器启动 | 目标: {TOTAL_ORDERS_TO_GENERATE} 单 | 时间跨度: 最近 {WEEKS_BACK} 周 ===")
    HEADERS["X-Shopify-Access-Token"] = get_access_token()
    available_variants = get_all_variants()

    success_count = 0

    while success_count < TOTAL_ORDERS_TO_GENERATE:
        status_code, text, json_data = create_mock_order(available_variants)

        if status_code == 201:
            success_count += 1
            order_info = json_data['order']
            print(f"[{success_count}/{TOTAL_ORDERS_TO_GENERATE}] ✅ 成功 | ID: {order_info['id']} | 日期: {order_info['processed_at'][:10]}")
            time.sleep(SLEEP_SECONDS)

        elif "rate limit" in text.lower() or status_code == 429:
            print(f"[{success_count}/{TOTAL_ORDERS_TO_GENERATE}] ⏳ 触发限流，休眠 60 秒...")
            time.sleep(60)

        elif status_code == 401:
            print("❌ Token 过期！正在重新获取...")
            HEADERS["X-Shopify-Access-Token"] = get_access_token()

        else:
            print(f"❌ 未知错误 ({status_code})，跳过: {text[:200]}")
            time.sleep(5)

    print(f"=== 本次注入完成！共成功 {success_count} 单 ===")
