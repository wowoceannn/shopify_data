import requests
import random
import time
import os
from datetime import datetime, timedelta
from faker import Faker

# ==========================================
# 1. 基础配置（从 GitHub Secrets 读取）
# ==========================================
STORE_PREFIX = os.environ.get("STORE_PREFIX")
CLIENT_ID = os.environ.get("CLIENT_ID")
CLIENT_SECRET = os.environ.get("CLIENT_SECRET")
API_VERSION = "2026-01"
BASE_URL = f"https://{STORE_PREFIX}.myshopify.com/admin/api/{API_VERSION}"
HEADERS = {"Content-Type": "application/json"}
fake = Faker('en_US')

def get_access_token():
    auth_url = f"https://{STORE_PREFIX}.myshopify.com/admin/oauth/access_token"
    payload = {"grant_type": "client_credentials", "client_id": CLIENT_ID, "client_secret": CLIENT_SECRET}
    response = requests.post(auth_url, data=payload)
    if response.status_code == 200:
        return response.json().get("access_token")
    else:
        raise Exception(f"❌ 换取 Token 失败: {response.text}")

def get_all_variants():
    url = f"{BASE_URL}/variants.json?limit=250"
    response = requests.get(url, headers=HEADERS)
    if response.status_code == 200:
        return [{"variant_id": v['id'], "price": v['price'], "title": v['title']} for v in response.json().get('variants', [])]
    else:
        raise Exception(f"❌ 获取商品失败: {response.text}")

def generate_b2b_customer():
    company = fake.company()
    first_name = fake.first_name()
    last_name = fake.last_name()
    email_domain = company.split(',')[0].split(' ')[0].lower().replace("'", "") + ".com"
    return {
        "first_name": first_name,
        "last_name": last_name,
        "email": f"{first_name.lower()}.{last_name.lower()}@{email_domain}",
        "company": company,
        "phone": f"+1{random.randint(2000000000, 9999999999)}"
    }

def random_past_date(months_back=18):
    end_date = datetime.now()
    start_date = end_date - timedelta(days=30 * months_back)
    random_days = random.randrange((end_date - start_date).days)
    random_seconds = random.randrange(24 * 60 * 60)
    return (start_date + timedelta(days=random_days, seconds=random_seconds)).isoformat() + "-04:00"

def create_mock_order(variants_pool):
    customer = generate_b2b_customer()
    line_items = [{"variant_id": v["variant_id"], "quantity": random.randint(1, 2)} for v in random.sample(variants_pool, random.randint(1, 3))]
    f_status = "fulfilled" if random.random() < 0.95 else None

    order_payload = {
        "order": {
            "email": customer["email"],
            "financial_status": "paid",
            "fulfillment_status": f_status,
            "processed_at": random_past_date(18),
            "customer": customer,
            "line_items": line_items,
            "tags": "B2B_Wholesale, Auto_Generated"
        }
    }
    response = requests.post(f"{BASE_URL}/orders.json", headers=HEADERS, json=order_payload)
    return response.status_code, response.text, response.json() if response.status_code == 201 else None

# ==========================================
# 主程序（适合 GitHub Actions）
# ==========================================
if __name__ == "__main__":
    print("=== Shopify 订单自动注入器启动 ===")
    HEADERS["X-Shopify-Access-Token"] = get_access_token()
    available_variants = get_all_variants()

    TOTAL_ORDERS_TO_GENERATE = int(os.environ.get("TOTAL_ORDERS", 200))   # 默认 200 单，可通过 Actions 改
    success_count = 0
    
    while success_count < TOTAL_ORDERS_TO_GENERATE:
        status_code, text, json_data = create_mock_order(available_variants)
        
        if status_code == 201:
            success_count += 1
            print(f"[{success_count}/{TOTAL_ORDERS_TO_GENERATE}] ✅ 成功创建订单 ID: {json_data['order']['id']}")
            time.sleep(15)          # 开发商店保险间隔，防止频繁 429
            
        elif "rate limit" in text.lower() or status_code == 429:
            print(f"[{success_count}/{TOTAL_ORDERS_TO_GENERATE}] ⏳ 触发限流，休眠 60 秒...")
            time.sleep(60)
            
        elif status_code == 401:
            print("❌ Token 过期！正在重新获取...")
            HEADERS["X-Shopify-Access-Token"] = get_access_token()
            
        else:
            print(f"❌ 未知错误，跳过: {text[:200]}")
            time.sleep(5)

    print(f"=== 本次注入完成！共成功 {success_count} 单 ===")
