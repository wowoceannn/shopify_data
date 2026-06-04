import os
import requests

# ------ 配置区域 ------
# 填入你抓到的完美 URL
CHECK_URL = "https://kyfw.12306.cn/otn/leftTicket/queryG?leftTicketDTO.train_date=2026-06-18&leftTicketDTO.from_station=VNP&leftTicketDTO.to_station=MBK&purpose_codes=ADULT"

# 你要监控的目标车次列表
TARGET_TRAINS = ["G893", "G1089"]

# 从 GitHub Actions 的秘密变量中读取 ntfy 地址
NTFY_URL = os.environ.get("NTFY_URL") 
# --------------------

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Referer": "https://kyfw.12306.cn/otn/leftTicket/init",
    "X-Requested-With": "XMLHttpRequest"
}

def send_ntfy(train_no, status_msg):
    if not NTFY_URL:
        print("【错误】未配置 NTFY_URL 环境变量，无法发送通知")
        return
    try:
        message = f"🚄 12306放票提醒：您监控的车次 {train_no} 已解除暂停发售状态！当前状态：【{status_msg}】。快去APP抢票！"
        requests.post(
            NTFY_URL,
            data=message.encode('utf-8'),
            headers={
                "Title": f"车次 {train_no} 状态变更！",
                "Priority": "high",
                "Tags": "train,star2,fire"
            }
        )
        print(f"【通知】ntfy 消息已成功发送至您的手机！")
    except Exception as e:
        print(f"【错误】ntfy 发送失败: {e}")

def check_ticket():
    try:
        response = requests.get(CHECK_URL, headers=HEADERS, timeout=15)
        data = response.json()
        results = data.get('data', {}).get('result', [])
        
        if not results:
            print("❌ 未能获取到车次数据，可能是12306接口临时变动或被风控。")
            return

        for item in results:
            fields = item.split('|')
            train_no = fields[3]  # 车次号，如 G893
            
            # 如果这趟车在我们监控的列表中
            if train_no in TARGET_TRAINS:
                status_desc = fields[1]  # 状态描述，现在是 "列车运行图调整,暂停发售"
                can_buy = fields[11]     # 是否可购标志，现在是 "IS_TIME_NOT_BUY"
                
                print(f"检查车次 [{train_no}] -> 当前状态: {status_desc if status_desc else '正常'}, 购票标志: {can_buy}")
                
                # 判断是否放票：
                # 1. 购票标志变成 'Y'
                # 2. 或者状态描述里不再包含 '暂停发售' 或 '调整'
                if can_buy == 'Y' or ("暂停发售" not in status_desc and "调整" not in status_desc):
                    current_status = status_desc if status_desc else "可以预订/有余票"
                    print(f"🔥 发现车次 {train_no} 状态异常（可能已放票）！触发通知。")
                    send_ntfy(train_no, current_status)
                else:
                    print(f"⏰ 车次 {train_no} 仍处于暂停发售状态，继续监控。")
                    
    except Exception as e:
        print(f"❌ 请求或解析出错: {e}")

if __name__ == "__main__":
    check_ticket()
